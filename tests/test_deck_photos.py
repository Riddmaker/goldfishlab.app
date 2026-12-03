"""A deck from photos (B-14, PR 1): reading the titles.

What these tests are for, in order of how much they matter:

1. **A photo leaves nothing behind**: what is sent is a new, small JPEG
   without EXIF; uploads stay in memory and stop at a ceiling; nothing about a
   photo's content is logged.
2. **The model is never believed**: every name goes through the import's own
   ladder, a printed title is the second try, and what is not a card stays an
   open row.
3. **A deck counts as a Commander deck does**: one of each card across all
   photos and tiles; basic lands fill the deck up to a hundred (PR 4).
"""

import io
import json
import logging

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.files.uploadhandler import StopFutureHandlers, StopUpload
from PIL import Image

from billing import quotas
from billing.models import Plan, UsageRecord
from decks import photos
from simulations import mistral

# --- 1. what is sent, and what is kept ---------------------------------------


def _jpeg(size=(3200, 2400), color=(120, 30, 30), exif=None) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, "JPEG", **({"exif": exif} if exif else {}))
    return out.getvalue()


def _upload(data: bytes, name="card.jpg") -> SimpleUploadedFile:
    return SimpleUploadedFile(name, data, content_type="image/jpeg")


def _exif_with_gps_turned() -> bytes:
    exif = Image.Exif()
    exif[0x0112] = 6  # Orientation: turned 90 degrees, as a phone held upright
    exif[0x010F] = "PhoneMaker"
    exif.get_ifd(0x8825)[2] = (47.0, 22.0, 0.0)  # GPS latitude
    return exif.tobytes()


def test_a_photo_is_redrawn_upright_in_four_tiles_without_exif():
    tiles = photos.prepare(_upload(_jpeg(exif=_exif_with_gps_turned())))

    assert len(tiles) == photos.GRID ** 2
    for sent in tiles:
        with Image.open(io.BytesIO(sent)) as image:
            assert image.format == "JPEG"
            assert max(image.size) <= photos.TILE_EDGE
            assert image.size[1] > image.size[0], "turned upright, as the phone meant it"
            assert not image.getexif()
        assert b"PhoneMaker" not in sent


def test_a_small_photo_is_one_tile():
    assert len(photos.prepare(_upload(_jpeg(size=(1200, 900))))) == 1


@pytest.mark.parametrize("size", [(2667, 2000), (2000, 2667), (4000, 1000)])
def test_the_tiles_cover_the_photo_and_overlap(size):
    width, height = size
    boxes = photos.tile_boxes(width, height)

    assert len(boxes) == 4
    assert min(b[0] for b in boxes) == 0 and max(b[2] for b in boxes) == width
    assert min(b[1] for b in boxes) == 0 and max(b[3] for b in boxes) == height
    left, right = boxes[0], boxes[1]
    assert left[2] - right[0] >= photos.OVERLAP * width / 2, "a card on the seam is whole once"


@pytest.mark.parametrize(("data", "name"), [
    (b"GIF89a" + b"\x00" * 64, "card.gif"),
    (b"not a picture at all", "card.jpg"),
    (b"%PDF-1.7\n", "card.pdf"),
])
def test_what_is_not_a_photo_is_refused_by_its_content(data, name):
    if name == "card.gif":
        out = io.BytesIO()
        Image.new("RGB", (10, 10)).save(out, "GIF")
        data = out.getvalue()

    with pytest.raises(photos.PhotoRefused):
        photos.prepare(_upload(data, name))


def test_a_decompression_bomb_is_refused_before_it_is_decoded():
    out = io.BytesIO()
    Image.new("1", (10_000, 7_000)).save(out, "PNG")  # 70 million pixels, a few kB

    with pytest.raises(photos.PhotoRefused, match="too many pixels"):
        photos.prepare(_upload(out.getvalue(), "bomb.png"))


def test_a_photo_too_large_is_refused_before_it_is_opened():
    upload = _upload(b"x")
    upload.size = photos.MAX_PHOTO_BYTES + 1

    with pytest.raises(photos.PhotoRefused, match="10 MB"):
        photos.prepare(upload)


def test_uploads_stay_in_memory_past_djangos_spool_size(settings):
    handler = photos.MemoryOnlyUploadHandler()
    chunk = b"x" * (settings.FILE_UPLOAD_MAX_MEMORY_SIZE + 1)
    handler.handle_raw_input(None, {}, len(chunk) + 500, b"--b")
    with pytest.raises(StopFutureHandlers):  # it takes the file; no temp-file handler after it
        handler.new_file("photo", "card.jpg", "image/jpeg", len(chunk))
    handler.receive_data_chunk(chunk, 0)

    kept = handler.file_complete(len(chunk))

    assert kept is not None and not hasattr(kept, "temporary_file_path")


def test_uploads_stop_at_the_ceiling_and_say_so():
    handler = photos.MemoryOnlyUploadHandler()
    handler.handle_raw_input(None, {}, None, b"--b")  # no length given
    with pytest.raises(StopFutureHandlers):
        handler.new_file("photo", "card.jpg", "image/jpeg", None)
    handler.receive_data_chunk(b"x" * photos.MAX_TOTAL_BYTES, 0)
    assert not handler.stopped
    with pytest.raises(StopUpload):
        handler.receive_data_chunk(b"x", photos.MAX_TOTAL_BYTES)
    assert handler.stopped


@pytest.mark.parametrize(("declared", "refused"), [
    (str(photos.MAX_TOTAL_BYTES * 2), True), (str(photos.MAX_TOTAL_BYTES), False),
    ("", False), ("nonsense", False),
])
def test_a_declared_length_past_the_ceiling_is_too_large(rf, declared, refused):
    request = rf.post("/decks/photos/")
    request.META["CONTENT_LENGTH"] = declared

    assert photos.too_large(request) is refused


def test_a_png_is_held_to_fewer_pixels_than_a_jpeg():
    out = io.BytesIO()
    Image.new("1", (5_000, 4_000)).save(out, "PNG")  # 20 million: fine as a JPEG, not here

    with pytest.raises(photos.PhotoRefused, match="too many pixels"):
        photos.prepare(_upload(out.getvalue(), "cards.png"))


def test_a_name_with_a_newline_stays_one_line():
    (seen,) = photos.parse(json.dumps({"cards": [
        {"name": "Gravetrawler\n4 Sol Ring", "printed": "Grave\ttrawler\x00", "count": 1}]}))

    assert seen.name == "Gravetrawler 4 Sol Ring"
    assert seen.printed == "Grave trawler"


def test_the_model_gets_the_instruction_and_the_picture_only():
    (message,) = photos.messages(b"\xff\xd8jpeg")

    text, picture = message["content"]
    assert text == {"type": "text", "text": photos.PROMPT}
    assert picture == {"type": "image_url", "image_url": "data:image/jpeg;base64,/9hqcGVn"}


def test_one_tile_is_one_call_on_the_photo_model(settings, monkeypatch):
    settings.MISTRAL_PHOTO_MODEL = "a-vision-model"
    seen = {}

    def complete(messages, **kwargs):
        seen.update(kwargs)
        return mistral.Completion('{"cards": []}', "a-vision-model", 1, 1)
    monkeypatch.setattr(mistral, "complete", complete)

    assert photos.ask(b"jpeg") == photos.Answer([], None)
    assert seen["model_name"] == "a-vision-model"
    assert seen["retry"] is False and seen["timeout"] == photos.TIMEOUT_SECONDS
    assert seen["temperature"] == 0


# --- 2. what the model may say ------------------------------------------------


@pytest.mark.parametrize("content", ["", "nope", "[]", '{"cards": "x"}',
                                     '{"cards": [1, {"name": 2}, {"name": "  "}]}'])
def test_an_answer_not_shaped_as_asked_gives_nothing(content):
    assert photos.parse(content) == []


@pytest.mark.parametrize(("content", "number"), [
    ('{"visible": 24, "cards": []}', 24), ('{"visible": 0}', 0), ('{"cards": []}', None),
    ('{"visible": "many"}', None), ('{"visible": -3}', None), ('{"visible": true}', None),
    ('{"visible": 2.5}', None), ("[]", None), ("nope", None)])
def test_the_cards_seen_are_a_count_or_nothing(content, number):
    assert photos.visible(content) == number


def test_the_model_is_asked_how_many_cards_it_sees():
    assert '"visible"' in photos.PROMPT and "readable or not" in photos.PROMPT


def test_an_answer_is_capped_and_counted_sanely():
    many = json.dumps({"cards": [{"name": "y" * 500, "count": 10_000}] * 500
                       + [{"name": "Sol Ring", "count": "two"}]})

    seen = photos.parse(many)

    assert len(seen) == photos.CARDS_MAX
    assert {len(item.name) for item in seen} == {photos.NAME_MAX}
    assert {item.count for item in seen} == {photos.COUNT_MAX}
    assert photos.parse('{"cards": [{"name": "Sol Ring", "count": -3}]}')[0].count == 1


@pytest.fixture
def answers(monkeypatch):
    """The model's reading per tile, by the tile's bytes; None fails it, and
    `(cards, visible)` says how many cards the tile showed."""
    given: dict[bytes, list | tuple | None] = {}

    def ask(jpeg):
        if given[jpeg] is None:
            raise mistral.MistralError("down")
        cards, shown = given[jpeg] if isinstance(given[jpeg], tuple) else (given[jpeg], None)
        return photos.Answer([photos.Seen(*item) for item in cards], shown)
    monkeypatch.setattr(photos, "ask", ask)
    return given


@pytest.mark.django_db
def test_photos_become_one_list_through_the_import_ladder(catalogue, answers):
    answers[b"fan"] = [("Blood Artist", "Blood Artist", 2),  # a fan, counted twice
                       ("Swamp", "Swamp", 3)]
    answers[b"pile"] = [("Swamp", "Sumpf", 2),
                        ("Lightnin Strike", "Lightning Bolt", 1),  # wrong English, right print
                        ("Totally Made Up", "", 1)]

    reading = photos.read([[b"fan"], [b"pile"]])

    found = {r.card.name: r.row.quantity for r in reading.report.resolved}
    # The Swamps fill the deck: 100 less the two cards; an open row is a doubt, not a card.
    assert found == {"Blood Artist": 1, "Swamp": 98, "Lightning Bolt": 1}
    (open_row,) = reading.report.unresolved
    assert open_row.row.name == "Totally Made Up"
    assert reading.photos == 2 and reading.failed == [] and reading.basics_filled


def test_a_name_nobody_knows_seen_twice_is_one_card(catalogue, answers):
    answers[b"one"] = [("Totally Made Up", "", 1)]
    answers[b"two"] = [("Totally Made Up", "", 1)]

    (open_row,) = photos.read([[b"one"], [b"two"]]).report.unresolved

    assert open_row.row.quantity == 1


@pytest.mark.django_db
def test_a_photo_not_read_is_named_and_the_others_still_count(catalogue, answers, caplog):
    answers[b"one"] = [("Sol Ring", "Sol Ring", 1)]
    answers[b"two"] = None
    answers[b"three"] = [("Forest", "Forest", 1)]

    with caplog.at_level(logging.WARNING, logger="decks.photos"):
        reading = photos.read([[b"one"], [b"two", b"three"]])

    assert [r.card.name for r in reading.report.resolved] == ["Sol Ring", "Forest"]
    assert reading.failed == [2], "one tile lost is the photo not read in full"
    assert "photo 2 of 2" in caplog.text


def test_no_photo_read_is_an_error_to_refund(answers):
    answers[b"one"] = None

    with pytest.raises(mistral.MistralError):
        photos.read([[b"one"]])


@pytest.mark.django_db
def test_nothing_of_a_photo_reaches_the_log(catalogue, monkeypatch, caplog, settings):
    """Through the real client: its error names the status, not the request."""
    settings.MISTRAL_API_KEY = "test-only"

    def urlopen(request, timeout):
        raise mistral.urllib.error.HTTPError(request.full_url, 500, "x", {}, None)
    monkeypatch.setattr(mistral.urllib.request, "urlopen", urlopen)
    tiles = photos.prepare(_upload(_jpeg(size=(400, 300))))

    with caplog.at_level(logging.DEBUG), pytest.raises(mistral.MistralError):
        photos.read([tiles])

    assert "base64" not in caplog.text and "test-only" not in caplog.text
    assert max((len(record.getMessage()) for record in caplog.records), default=0) < 200


@pytest.mark.django_db
def test_type_lines_and_pieces_of_found_cards_are_not_open_rows(catalogue, answers):
    answers[b"tile"] = [("Blood Artist", "Blood Artist", 1),
                        ("Basic Land — Swamp", "", 1),
                        ("Legendary Land", "", 1),
                        ("Land", "", 1),
                        ("Blood Arti", "", 1),  # the same card, cut by the tile's edge
                        ("Totally Made Up", "", 1)]

    reading = photos.read([[b"tile"]])

    assert [r.row.name for r in reading.report.unresolved] == ["Totally Made Up"]


@pytest.mark.django_db
def test_basic_lands_fill_the_deck_by_how_often_each_was_seen(catalogue, answers):
    answers[b"tile"] = [("Sol Ring", "Sol Ring", 1), ("Blood Artist", "Blood Artist", 1),
                        ("Swamp", "Swamp", 5), ("Island", "Island", 2)]

    reading = photos.read([[b"tile"]])

    found = {r.card.name: r.row.quantity for r in reading.report.resolved}
    assert found == {"Sol Ring": 1, "Blood Artist": 1, "Swamp": 70, "Island": 28}
    assert sum(found.values()) == photos.DECK_SIZE and reading.basics_filled


@pytest.mark.django_db
def test_without_basic_lands_nothing_is_filled(catalogue, answers):
    answers[b"tile"] = [("Sol Ring", "Sol Ring", 1)]

    reading = photos.read([[b"tile"]])

    assert [r.row.quantity for r in reading.report.resolved] == [1]
    assert not reading.basics_filled


@pytest.mark.django_db
def test_a_photo_of_too_many_cards_is_left_out_and_named(catalogue, answers):
    # Photo 1 from too far: the model names famous cards it cannot have read.
    answers[b"far-a"] = ([("Black Lotus", "Black Lotus", 1)], photos.CROWDED + 10)
    answers[b"far-b"] = None
    answers[b"far-c"] = ([("Sol Ring", "Sol Ring", 1)], photos.CROWDED - 2)
    answers[b"near-a"] = ([("Blood Artist", "Blood Artist", 1)], 40)
    answers[b"near-b"] = ([("Swamp", "Swamp", 1)], photos.CROWDED + 5)

    reading = photos.read([[b"far-a", b"far-b", b"far-c"], [b"near-a", b"near-b"]])

    assert {r.card.name for r in reading.report.resolved} == {"Blood Artist", "Swamp"}
    # Left out is not "not read in full": it is named once, as crowded.
    assert reading.crowded == [1] and reading.failed == []


def test_where_each_card_was_named_is_kept_for_how_sure_it_is(catalogue, answers):
    answers[b"left"] = [("Sol Ring", "Sol Ring", 1)]
    answers[b"right"] = [("Sol Ring", "Sol Ring", 1), ("Blood Artist", "Blood Artist", 1)]
    answers[b"other"] = [("Blood Artist", "Blood Artist", 1)]

    reading = photos.read([[b"left", b"right"], [b"other"]])

    at = {r.card.name: r.row.extra["at"] for r in reading.report.resolved}
    assert at == {"Sol Ring": {"1:0", "1:1"}, "Blood Artist": {"1:1", "2:2"}}


def test_a_photo_that_does_not_say_how_many_it_saw_counts(catalogue, answers):
    answers[b"a"] = [("Sol Ring", "Sol Ring", 1)]

    reading = photos.read([[b"a"]])

    assert reading.crowded == [] and len(reading.report.resolved) == 1


def test_tiles_of_all_photos_are_asked_side_by_side(catalogue, answers, monkeypatch):
    for name in (b"a", b"b", b"c", b"d", b"e"):
        answers[name] = [("Sol Ring", "Sol Ring", 1)]

    gaps = []
    monkeypatch.setattr(photos.time, "sleep", gaps.append)

    reading = photos.read([[b"a", b"b", b"c", b"d"], [b"e"]])

    assert [r.row.quantity for r in reading.report.resolved] == [1]
    assert reading.photos == 2 and reading.failed == []
    # Under Mistral's 16.67 calls a second: each start a little after the last.
    assert gaps == [photos.START_GAP] * 4 and 1 / photos.START_GAP < 16.67


# --- 3. the allowance ----------------------------------------------------------


@pytest.mark.django_db
def test_each_plan_reads_its_monthly_number_of_decks():
    allowance = dict(Plan.objects.values_list("slug", "max_photo_imports_per_month"))

    assert allowance == {"guest": 0, "free": 5, "koi": 20, "kraken": 20}


@pytest.mark.django_db
def test_the_free_plan_is_checked_against_its_photo_allowance(django_user_model):
    user = django_user_model.objects.create_user(email="photo@example.com", password="x" * 12)
    metric = UsageRecord.Metric.PHOTO_IMPORTS
    quotas.consume(user, metric, 5)

    decision = quotas.check(user, metric, raise_on_fail=False)

    assert not decision.allowed and decision.limit == 5
