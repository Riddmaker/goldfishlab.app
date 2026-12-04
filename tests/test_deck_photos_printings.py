"""B-24: the person picks the printing of a card read from photos.

The model cannot read a printing off a photo (0 of 295 on the owner's
photos), so the check page offers the card's printings from Scryfall:

1. **What is asked**: one search per card, built from its UUID only, kept a
   day; what Scryfall answers is checked before it is shown or imported.
2. **The page**: "Choose printing" offers them with their pictures; the
   choice is posted with the form, no script.
   Older printings (an old basic land, a Sol Ring from 2022) are found by
   their set: every printing is fetched, page by page, the newest 60 shown.
3. **Saving**: the printing goes into the import line, so the deck shows it
   the way a file naming it would; a printing posted that is not one of the
   card's is dropped.

Scryfall is never called: `scryfall.prints` and `scryfall.collection` are
replaced by stand-ins.
"""

import json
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
            "released_at": "2021-04-23",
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


class _Answer:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self, *_):
        return json.dumps(self.payload).encode()


@pytest.fixture
def pages(monkeypatch):
    """Scryfall's search answering the pages queued, recording each URL."""
    state = {"queue": [], "asked": []}

    def fake_open(url, **_):
        state["asked"].append(url)
        return _Answer(state["queue"].pop(0))
    monkeypatch.setattr(scryfall, "_open", fake_open)
    monkeypatch.setattr(scryfall.time, "sleep", lambda _: None)
    return state


def test_the_search_is_built_from_the_cards_id_only(pages):
    pages["queue"] = [{"data": [{"id": "x"}], "total_cards": 412, "has_more": False}]
    oracle = uuid.uuid4()

    cards, total = scryfall.prints(oracle)

    assert pages["asked"] == [f"{scryfall.SEARCH_ENDPOINT}?q=oracleid%3A{oracle}"
                              "&unique=prints&order=released&dir=desc"]
    assert cards == [{"id": "x"}] and total == 412
    with pytest.raises(ValueError):
        scryfall.prints("sol ring OR set:lea")


def test_every_page_is_asked_but_only_from_scryfalls_search(pages):
    more = f"{scryfall.SEARCH_ENDPOINT}?page=2&q=oracleid%3Ax"
    pages["queue"] = [
        {"data": [{"id": "1"}], "total_cards": 3, "has_more": True, "next_page": more},
        {"data": [{"id": "2"}], "total_cards": 3, "has_more": True,
         "next_page": "https://evil.example/cards/search?page=3"},
    ]

    cards, total = scryfall.prints(uuid.uuid4())

    assert [c["id"] for c in cards] == ["1", "2"] and total == 3
    assert pages["asked"][1] == more and len(pages["asked"]) == 2


def test_no_more_pages_are_asked_than_a_basic_land_needs(pages):
    more = f"{scryfall.SEARCH_ENDPOINT}?page=n"
    pages["queue"] = [{"data": [{"id": str(n)}], "has_more": True, "next_page": more}
                      for n in range(scryfall.PRINTS_PAGES + 3)]

    cards, _ = scryfall.prints(uuid.uuid4())

    assert len(pages["asked"]) == scryfall.PRINTS_PAGES == len(cards)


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
def test_no_more_printings_are_shown_than_fit_but_all_are_kept(catalogue, scryfall_prints):
    sol = _sol_ring()
    scryfall_prints["by_card"][str(sol.pk)] = [
        _print(sol, "sld", str(n)) for n in range(photos.PRINTS_SHOWN + 5)]
    scryfall_prints["total"] = 300

    kept, total = photos.printings(sol)
    row = photos.Row(index=0, name="Sol Ring", printed="", card=sol, suggestions=[], prints=kept)

    assert len(kept) == photos.PRINTS_SHOWN + 5 and total == 300
    assert len(row.shown_prints) == photos.PRINTS_SHOWN


@pytest.mark.django_db
def test_the_year_is_kept_only_when_it_is_a_date(catalogue, scryfall_prints):
    sol = _sol_ring()
    scryfall_prints["by_card"][str(sol.pk)] = [
        _print(sol, "ice", "1", released_at="1995-06-03"),
        _print(sol, "tmp", "2", released_at="<b>soon</b>")]

    kept, _ = photos.printings(sol)

    assert [p.year for p in kept] == ["1995", ""]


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
    assert "The 2 newest of 90 printings. An older one: pick its set above." in body
    assert "No particular printing" in body
    assert "data-prints-set" in body and "Set c21 · 2021 (C21)" in body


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


# --- older printings, by their set --------------------------------------------------


@pytest.fixture
def many(owner, scryfall_prints):
    """Sol Ring with 70 newer printings and the owner's BRC one after them."""
    sol = _sol_ring()
    newer = [_print(sol, "sld", str(n)) for n in range(70)]
    brc = _print(sol, "brc", "160", set_name="The Brothers' War Commander",
                 released_at="2022-11-18")
    scryfall_prints["by_card"][str(sol.pk)] = [*newer, brc]
    return brc


def test_an_older_printing_is_found_by_its_set(signed_in, held, many):
    row = _row(held)
    sol = _sol_ring()

    first = signed_in.post(held.get_absolute_url(), {
        "action": f"prints-{row.index}", f"card-{row.index}": str(sol.pk),
    }).content.decode()
    by_set = signed_in.post(held.get_absolute_url(), {
        "action": f"prints-{row.index}", f"card-{row.index}": str(sol.pk),
        f"set-{row.index}": "brc",
    }).content.decode()

    assert many["id"] not in first and "The Brothers&#x27; War Commander · 2022 (BRC)" in first
    assert many["id"] in by_set and "BRC 160" in by_set and "SLD 1<" not in by_set
    assert "An older one" not in by_set


def test_an_older_printing_chosen_stays_chosen_and_goes_into_the_deck(
        signed_in, owner, held, many):
    row = _row(held)
    sol = _sol_ring()
    chosen = {f"card-{row.index}": str(sol.pk), f"print-{row.index}": many["id"]}

    reopened = signed_in.post(held.get_absolute_url(), {
        "action": f"prints-{row.index}", **chosen}).content.decode()
    signed_in.post(held.get_absolute_url(), {"action": "save", **chosen})

    assert f'value="{many["id"]}" checked' in reopened
    (entry,) = Deck.objects.get(owner=owner).entries.all()
    assert [(p.get("set"), p.get("number")) for p in entry.printings] == [("brc", "160")]


def test_a_set_the_card_was_not_in_shows_the_newest(signed_in, held, many):
    row = _row(held)

    body = signed_in.post(held.get_absolute_url(), {
        "action": f"prints-{row.index}", f"card-{row.index}": str(_sol_ring().pk),
        f"set-{row.index}": "lea<script>",
    }).content.decode()

    assert "SLD 1<" in body and "<script>" not in body.split("data-prints")[1][:4000]
