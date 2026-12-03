"""B-24: the person picks the printing of a card read from photos.

The model cannot read a printing off a photo (0 of 295 on the owner's
photos), so the check page offers the card's printings from Scryfall:

1. **What is asked**: one search per card, built from its UUID only, kept a
   day; what Scryfall answers is checked before it is shown or imported.
2. **The page**: "Choose printing" offers them with their pictures; the
   choice is posted with the form, no script.
3. **Saving**: the printing goes into the import line, so the deck shows it
   the way a file naming it would; a printing posted that is not one of the
   card's is dropped.

Scryfall is never called: `scryfall.prints` and `scryfall.collection` are
replaced by stand-ins.
"""

import uuid

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone

from cards import scryfall
from cards.models import OracleCard
from decks import photos
from decks.models import Deck

IMAGE = "https://cards.scryfall.io/small/front/a/b/{}.jpg"


@pytest.fixture
def owner(catalogue):
    return get_user_model().objects.create_user(
        email="prints@example.com", password="pw-for-test-only",
        photos_consent_since=timezone.now())


@pytest.fixture
def signed_in(client, owner, settings):
    settings.MISTRAL_API_KEY = "test-only"
    client.force_login(owner)
    return client


def _print(card, set_code, number, **extra):
    return {"id": str(uuid.uuid4()), "oracle_id": str(card.pk), "set": set_code,
            "collector_number": number, "set_name": f"Set {set_code}",
            "image_uris": {"small": IMAGE.format(f"{set_code}{number}")}, **extra}


@pytest.fixture
def scryfall_prints(monkeypatch):
    """Scryfall's printings per oracle id, set by the test; records each ask.
    `fail` set to True makes it unreachable."""
    state = {"by_card": {}, "asked": [], "fail": False, "total": None}

    def prints(oracle_id, **_):
        state["asked"].append(str(oracle_id))
        if state["fail"]:
            raise scryfall.ScryfallError("down")
        cards = state["by_card"].get(str(oracle_id), [])
        return cards, state["total"] or len(cards)
    monkeypatch.setattr(scryfall, "prints", prints)
    monkeypatch.setattr(scryfall, "collection", lambda identifiers, **_: [])
    return state


@pytest.fixture
def held(owner):
    seen = [photos.Seen("Sol Ring", "Sol Ring", 1, "1:0"),
            photos.Seen("Sol Ring", "Sol Ring", 1, "1:1")]
    return photos.hold(owner, photos.Reading(report=photos._resolve(seen), photos=1, failed=[]))


def _sol_ring():
    return OracleCard.objects.get(name="Sol Ring")


# --- 1. what is asked ---------------------------------------------------------


def test_the_search_is_built_from_the_cards_id_only(monkeypatch):
    asked = []

    class Answer:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self, *_):
            return b'{"data": [{"id": "x"}], "total_cards": 412}'

    def fake_open(url, **_):
        asked.append(url)
        return Answer()
    monkeypatch.setattr(scryfall, "_open", fake_open)
    oracle = uuid.uuid4()

    cards, total = scryfall.prints(oracle)

    assert asked == [f"{scryfall.SEARCH_ENDPOINT}?q=oracleid%3A{oracle}&unique=prints"
                     "&order=released&dir=desc"]
    assert cards == [{"id": "x"}] and total == 412
    with pytest.raises(ValueError):
        scryfall.prints("sol ring OR set:lea")


@pytest.mark.django_db
def test_the_printings_are_asked_once_a_day_and_checked(catalogue, scryfall_prints):
    sol = _sol_ring()
    other = OracleCard.objects.get(name="Lightning Bolt")
    scryfall_prints["by_card"][str(sol.pk)] = [
        _print(sol, "c21", "263"),
        _print(sol, "od", "1"),                        # a set code Scryfall refuses
        _print(sol, "cmr", "1 OR 1=1"),                # not a collector number
        _print(other, "lea", "161"),                   # another card's printing
        _print(sol, "lea", "270", image_uris={"small": "https://evil.example/x.jpg"}),
        _print(sol, "2xm", "274"),
    ]

    shown, total = photos.printings(sol)
    photos.printings(sol)

    assert [p.code for p in shown] == ["C21 263", "2XM 274"]
    assert total == 6 and scryfall_prints["asked"] == [str(sol.pk)]


@pytest.mark.django_db
def test_no_more_printings_are_offered_than_fit(catalogue, scryfall_prints):
    sol = _sol_ring()
    scryfall_prints["by_card"][str(sol.pk)] = [
        _print(sol, "sld", str(n)) for n in range(photos.PRINTS_SHOWN + 5)]
    scryfall_prints["total"] = 300

    shown, total = photos.printings(sol)

    assert len(shown) == photos.PRINTS_SHOWN and total == 300


@pytest.mark.django_db
def test_scryfall_down_is_none_and_asked_again_next_time(catalogue, scryfall_prints):
    scryfall_prints["fail"] = True

    assert photos.printings(_sol_ring()) is None
    assert photos.printings(_sol_ring()) is None
    assert len(scryfall_prints["asked"]) == 2


# --- 2. the page ------------------------------------------------------------------


def _row(pending):
    (row,) = photos.load(pending).rows
    return row


def test_every_card_offers_to_choose_its_printing_without_asking_yet(
        signed_in, held, scryfall_prints):
    body = signed_in.get(held.get_absolute_url()).content.decode()

    assert "data-choose-printing" in body and "Choose printing" in body
    assert scryfall_prints["asked"] == []


def test_choose_printing_offers_them_with_their_pictures(signed_in, held, scryfall_prints):
    sol = _sol_ring()
    scryfall_prints["by_card"][str(sol.pk)] = [_print(sol, "c21", "263"),
                                               _print(sol, "2xm", "274")]
    scryfall_prints["total"] = 90
    row = _row(held)

    body = signed_in.post(held.get_absolute_url(), {
        "action": f"prints-{row.index}", f"card-{row.index}": str(sol.pk),
    }).content.decode()

    assert f'data-prints="{row.index}"' in body
    assert "C21 263" in body and IMAGE.format("c21263") in body
    assert "The 2 newest of 90 printings." in body
    assert "No particular printing" in body


def test_scryfall_down_says_so_and_keeps_the_choice(signed_in, held, scryfall_prints):
    scryfall_prints["fail"] = True
    row = _row(held)
    chosen = str(uuid.uuid4())

    body = signed_in.post(held.get_absolute_url(), {
        "action": f"prints-{row.index}", f"card-{row.index}": str(_sol_ring().pk),
        f"print-{row.index}": chosen,
    }).content.decode()

    assert "data-prints-down" in body and f'value="{chosen}"' in body


def test_the_printing_chosen_shows_beside_the_card(signed_in, held, scryfall_prints):
    sol = _sol_ring()
    c21 = _print(sol, "c21", "263")
    scryfall_prints["by_card"][str(sol.pk)] = [c21]
    row = _row(held)

    body = signed_in.post(held.get_absolute_url(), {
        "action": "update", f"card-{row.index}": str(sol.pk), f"print-{row.index}": c21["id"],
    }).content.decode()

    assert f'data-printing="{row.index}"' in body and "C21 263" in body
    assert "Other printing" in body


# --- 3. saving ----------------------------------------------------------------------


def test_the_printing_chosen_goes_into_the_deck(signed_in, owner, held, scryfall_prints):
    sol = _sol_ring()
    c21 = _print(sol, "c21", "263")
    scryfall_prints["by_card"][str(sol.pk)] = [c21]
    row = _row(held)

    signed_in.post(held.get_absolute_url(), {
        "action": "save", f"card-{row.index}": str(sol.pk), f"print-{row.index}": c21["id"],
    })

    (entry,) = Deck.objects.get(owner=owner).entries.all()
    assert [(p.get("set"), p.get("number")) for p in entry.printings] == [("c21", "263")]


def test_a_printing_not_of_the_card_is_dropped(signed_in, owner, held, scryfall_prints):
    sol = _sol_ring()
    scryfall_prints["by_card"][str(sol.pk)] = [_print(sol, "c21", "263")]
    row = _row(held)

    signed_in.post(held.get_absolute_url(), {
        "action": "save", f"card-{row.index}": str(sol.pk),
        f"print-{row.index}": str(uuid.uuid4()),
    })

    (entry,) = Deck.objects.get(owner=owner).entries.all()
    assert entry.oracle_card == sol and not entry.printings


def test_the_import_line_names_set_and_number(catalogue):
    sol = _sol_ring()
    row = photos.Row(index=0, name="Sol Ring", printed="", card=sol, suggestions=[],
                     chosen=str(sol.pk), printing="abc",
                     prints=[photos.Printing("abc", "c21", "263", "Commander 2021", "x")])

    assert photos.deck_text([row], []) == "1 Sol Ring (c21) 263"
