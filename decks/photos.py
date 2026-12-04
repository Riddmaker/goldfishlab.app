"""A deck from photos (B-14): read the card titles on a few photos.

The way a photo goes, and the only way:

1. **Upload, in memory only.** `MemoryOnlyUploadHandler` keeps the files in
   RAM and stops the request past `MAX_TOTAL_BYTES`; Django's own handlers
   would write anything over 2.5 MB to a temporary file. The page shrinks the
   photos in the browser first, so this is the ceiling for a page without
   scripting, not the usual size.
2. **Checked and redrawn.** Pillow, not the file name, decides the type
   (`FORMATS`); a picture with more than `MAX_PIXELS` is refused before it is
   decoded (a decompression bomb). It is turned upright, shrunk to `EDGE`
   pixels, cut into `GRID` x `GRID` overlapping tiles (`tile_boxes`) and each
   written anew as a JPEG: no EXIF, no GPS, nothing of the original file but
   its pixels.
3. **Read by Mistral**, one call per tile, all side by side, on the EU
   endpoint (`simulations.mistral`). Measured on the owner's 100 cards
   (2026-12-03): a whole photo of thirty cards at 1600 pixels left the titles
   too small, and the model made up cards (Black Lotus, the Moxen) for what it
   could not read; four tiles of the same photo found 99 of 100 with two wrong
   cards. The model names the cards; it is never believed:
   every name goes through the import's own ladder (`decks.resolve`), so a name
   that is not a card stays an open row with suggestions.
4. **Dropped.** Nothing keeps a photo: not the database, not a cache, not a
   log. An error names the photo by its number, never its content.
5. **Checked by the person** (PR 2): what was read waits as a
   `PendingImport` of kind "photos" - card names and ids, no picture - until
   the person has corrected it, then goes through the ordinary import as a
   text list (`deck_text`), so a deck from photos is made like any other.

A Commander deck has one of each card but basic lands (and the few cards that
say a deck may have any number), so a card seen twice - in a fan, on two
photos or on two tiles - is counted once. Basic lands cannot be counted that
way (the same Swamp is on several tiles), so they are filled up to
`DECK_SIZE` (`fill_basics`): the person sees the estimate and checks it.
"""

import base64
import io
import json
import logging
import math
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import NamedTuple

from django.conf import settings
from django.core.cache import cache
from django.core.files.uploadhandler import MemoryFileUploadHandler, StopUpload
from django.db.models import Q
from django.utils.translation import gettext_lazy as _
from PIL import Image, ImageOps, UnidentifiedImageError

from cards import scryfall
from cards.models import OracleCard, _images
from decks import printing_art, resolve
from decks.analysis import unlimited
from decks.importers.base import ParsedRow
from decks.models import PendingImport
from simulations import mistral

logger = logging.getLogger(__name__)

#: Photos per run, and what a run may upload in all.
MAX_PHOTOS = 10
MAX_PHOTO_BYTES = 10 * 1024 * 1024
MAX_TOTAL_BYTES = 30 * 1024 * 1024
#: Pillow's own bomb warning starts at about 89 million; a phone takes 12 to
#: 50 million. More than this is not a photo of cards.
MAX_PIXELS = 60_000_000
#: A PNG or WebP is decoded at full size (only a JPEG shrinks while it
#: decodes), at four bytes a pixel: 16 million is 64 MB at the peak, which a
#: web worker can carry; 60 million would not be.
MAX_PIXELS_DECODED_WHOLE = 16_000_000
FORMATS = frozenset({"JPEG", "PNG", "WEBP"})
#: The long edge of one tile sent to the model. On synthetic photos
#: (2026-11-25) Small read every title of nine cards in a grid at this size.
TILE_EDGE = 1600
#: Tiles a side, and how much of a photo two neighbouring tiles share: a
#: card cut by one tile's edge is whole in the next one if it is narrower
#: than the overlap (a fifth of the photo, five cards across).
GRID = 2
OVERLAP = 0.2
#: The long edge a photo is redrawn at, so that each tile is `TILE_EDGE`.
EDGE = math.floor(TILE_EDGE * GRID / (1 + OVERLAP))
JPEG_QUALITY = 85
#: One tile's call may take this long. Most take 3 to 8 seconds, but one in
#: eight took more than 20, on Small and Medium alike, also with fewer calls at
#: a time (measured 2026-12-03); gunicorn runs threads (start.sh), so a
#: request this long holds one thread, not a worker.
TIMEOUT_SECONDS = 45
#: Calls at a time: every tile of a full run. No 429 in 40 side by side.
PARALLEL_CALLS = 40
#: Seconds between two calls starting. The account may start 16.67 calls a
#: second on Medium and use 500,000 tokens a minute (admin.mistral.ai, Limits,
#: 2026-12-03); a run is about 2,700 tokens a tile, so the tokens allow five
#: or six runs a minute, and this keeps the start of forty tiles under the
#: calls a second (2.4 s for all of them).
START_GAP = 0.06
#: What a full run usually takes, for the bar on the upload page: the slowest
#: of forty tiles, measured at about twenty seconds.
EXPECTED_SECONDS = 25
#: A Commander deck, the commander included: what basic lands fill up to.
DECK_SIZE = 100

#: What one answer may carry: no photo shows more cards than this, and no card
#: name is longer.
CARDS_MAX = 120
NAME_MAX = 100
COUNT_MAX = 99
#: Cards a tile shows, on average over a photo, from which the photo counts as
#: taken from too far: the titles are too small to read, and the model fills
#: them in with famous cards it never saw. Trial 2026-12-03: two overview
#: photos 62 and 63, the densest close photo 42.
CROWDED = 50

PROMPT = (
    "The photo shows Magic: The Gathering cards. Count every card you can see in the photo, "
    "whole or in part, readable or not, and give that number as \"visible\". Then list every "
    "card whose title you can read. "
    "For a card printed in another language, give its English Oracle name. Count copies of the "
    "same card. Leave out any card whose title you cannot read; never guess. Answer only JSON: "
    '{"visible": 12, "cards": '
    '[{"name": "English name", "printed": "title as printed", "count": 1}]}'
)


class PhotoRefused(ValueError):
    """A photo this page does not take; the message is said to the person."""


class MemoryOnlyUploadHandler(MemoryFileUploadHandler):
    """Django's in-memory handler without its size threshold, and with a ceiling.

    Django's in-memory handler takes a file only below
    `FILE_UPLOAD_MAX_MEMORY_SIZE` and leaves the rest to the temporary-file
    handler; installed alone, this one takes every file and stops the whole
    request once `MAX_TOTAL_BYTES` have come in, saying so in `stopped`: Django
    then hands over only the files that were complete, and the view must not
    read those as if they were all.

    A declared length past the ceiling is the view's to refuse (`too_large`),
    before the body is touched: raised from `handle_raw_input`, the stop is
    not caught by Django's parser, and the person would see a 500.
    """

    stopped = False

    def handle_raw_input(self, input_data, META, content_length, boundary, encoding=None):
        self.received = 0
        self.activated = True

    def receive_data_chunk(self, raw_data, start):
        self.received += len(raw_data)
        if self.received > MAX_TOTAL_BYTES:
            self.stopped = True
            raise StopUpload(connection_reset=True)
        return super().receive_data_chunk(raw_data, start)


def too_large(request) -> bool:
    """Does the request declare more than an upload may carry?"""
    try:
        declared = int(request.META.get("CONTENT_LENGTH") or 0)
    except ValueError:
        return False
    return declared > MAX_TOTAL_BYTES + 64 * 1024


def tile_boxes(width: int, height: int) -> list[tuple[int, int, int, int]]:
    """`GRID` x `GRID` boxes over a picture, neighbours sharing `OVERLAP` of it;
    one box, the whole picture, when it is no larger than a tile already."""
    if max(width, height) <= TILE_EDGE:
        return [(0, 0, width, height)]

    def spans(length: int) -> list[tuple[int, int]]:
        size = min(length, math.ceil(length * (1 + OVERLAP) / GRID))
        step = (length - size) / (GRID - 1)
        return [(round(i * step), round(i * step) + size) for i in range(GRID)]

    return [(left, top, right, bottom)
            for top, bottom in spans(height) for left, right in spans(width)]


def prepare(upload) -> list[bytes]:
    """One upload, checked and redrawn: its tiles, small JPEGs with nothing
    but pixels.

    Raises:
        PhotoRefused: too large, not a picture, or not one of `FORMATS`.
    """
    if upload.size > MAX_PHOTO_BYTES:
        raise PhotoRefused(_("A photo may be at most 10 MB."))
    try:
        upload.seek(0)
        with Image.open(upload) as image:
            if image.format not in FORMATS:
                raise PhotoRefused(_("Only JPEG, PNG and WebP photos can be read."))
            width, height = image.size
            ceiling = MAX_PIXELS if image.format == "JPEG" else MAX_PIXELS_DECODED_WHOLE
            if width * height > ceiling:
                raise PhotoRefused(_("This photo has too many pixels to be a photo of cards."))
            # A JPEG decodes straight at a fraction of its size: a 12
            # megapixel photo never takes its full 36 MB in memory. Shrunk
            # in place before it is turned or converted, so no full-size copy
            # is ever made; the box is square, so turning after is the same.
            image.draft("RGB", (EDGE, EDGE))
            image.thumbnail((EDGE, EDGE))
            picture = ImageOps.exif_transpose(image).convert("RGB")
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError):
        raise PhotoRefused(_("This file is not a photo that can be read.")) from None
    tiles = []
    for box in tile_boxes(*picture.size):
        out = io.BytesIO()
        picture.crop(box).save(out, "JPEG", quality=JPEG_QUALITY)
        tiles.append(out.getvalue())
    return tiles


def _one_line(text: str) -> str:
    return " ".join("".join(ch if ch.isprintable() else " " for ch in text).split())


def messages(jpeg: bytes) -> list[dict]:
    """The chat for one photo: the instruction and the picture, nothing else."""
    data_url = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii")
    return [{"role": "user", "content": [
        {"type": "text", "text": PROMPT},
        {"type": "image_url", "image_url": data_url},
    ]}]


@dataclass(frozen=True)
class Seen:
    """One card the model named on one photo."""

    name: str
    printed: str
    count: int
    #: Where: `"photo:tile"`. The tiles overlap, so a card read right is often
    #: named on two of them (`Row.confidence`).
    at: str = ""


def parse(content: str) -> list[Seen]:
    """The model's answer as cards; anything not shaped as asked is left out."""
    try:
        cards = json.loads(content).get("cards")
    except (ValueError, AttributeError):
        return []
    if not isinstance(cards, list):
        return []
    seen = []
    for item in cards[:CARDS_MAX]:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            continue
        # One line, no control characters: the name ends up as a line of
        # the deck list, and a newline in it would add cards nobody saw.
        name = _one_line(item["name"])[:NAME_MAX]
        if not name:
            continue
        printed = item.get("printed")
        printed = _one_line(printed)[:NAME_MAX] if isinstance(printed, str) else ""
        count = item.get("count")
        count = min(max(count, 1), COUNT_MAX) if isinstance(count, int) else 1
        seen.append(Seen(name, printed, count))
    return seen


def model() -> str:
    return getattr(settings, "MISTRAL_PHOTO_MODEL", "") or "mistral-medium-latest"


class Answer(NamedTuple):
    """One tile as the model read it: the cards named, and how many it saw."""

    cards: list[Seen]
    visible: int | None


def visible(content: str) -> int | None:
    """How many cards the model saw on the tile, if it said so sanely."""
    try:
        number = json.loads(content).get("visible")
    except (ValueError, AttributeError):
        return None
    if isinstance(number, bool) or not isinstance(number, int) or number < 0:
        return None
    return number


def ask(jpeg: bytes) -> Answer:
    """One tile read by the model.

    Raises:
        mistral.MistralError: not reached, or no answer in time.
    """
    completion = mistral.complete(messages(jpeg), max_tokens=3000, temperature=0,
                                  model_name=model(), effort="",
                                  timeout=TIMEOUT_SECONDS, retry=False)
    return Answer(parse(completion.content), visible(completion.content))


@dataclass
class Reading:
    """What the photos gave: the cards as the import resolves them, the
    photos not read in full, the photos left out as showing too many cards,
    and whether the basic lands were filled up."""

    report: resolve.ResolutionReport
    photos: int
    failed: list[int]
    basics_filled: bool = False
    crowded: list[int] = field(default_factory=list)

    @property
    def found_any(self) -> bool:
        return bool(self.report.resolutions)


def read(pictures: list[list[bytes]]) -> Reading:
    """Every tile of every photo read side by side, then resolved and merged
    into one list.

    A photo with a tile that could not be read is named by its number in
    `failed`; only when no tile could be read does this raise, so a run with
    one bad tile still gives the cards of the others. A photo whose tiles show
    `CROWDED` cards or more on average gives none of its cards, and is named
    in `crowded`.

    Raises:
        mistral.MistralError: no tile could be read.
    """
    jobs = [(number, tile) for number, tiles in enumerate(pictures, start=1) for tile in tiles]
    answers: dict[int, list[tuple[int, Answer]]] = {number: [] for number, _ in jobs}
    failed: set[int] = set()
    lost = 0
    # One thread per tile, so the slowest tile, not their sum, is the wait.
    with ThreadPoolExecutor(max_workers=max(1, min(PARALLEL_CALLS, len(jobs)))) as pool:
        futures = []
        for index, (number, tile) in enumerate(jobs):
            if index:
                time.sleep(START_GAP)
            futures.append((number, index, pool.submit(ask, tile)))
        for number, index, future in futures:
            try:
                answers[number].append((index, future.result()))
            except mistral.MistralError as exc:
                logger.warning("photo %d of %d not read in full: %s", number, len(pictures), exc)
                failed.add(number)
                lost += 1
    if jobs and lost == len(jobs):
        raise mistral.MistralError("no photo could be read")
    crowded = sorted(number for number, said in answers.items()
                     if _crowded([answer for _, answer in said]))
    seen = [Seen(item.name, item.printed, item.count, f"{number}:{index}")
            for number, said in answers.items() if number not in crowded
            for index, answer in said for item in answer.cards]
    report, filled = fill_basics(_resolve(seen))
    return Reading(report=report, photos=len(pictures),
                   failed=sorted(failed.difference(crowded)), basics_filled=filled,
                   crowded=crowded)


def _crowded(answers: list[Answer]) -> bool:
    counts = [answer.visible for answer in answers if answer.visible is not None]
    return bool(counts) and sum(counts) / len(counts) >= CROWDED


def _resolve(seen: list[Seen]) -> resolve.ResolutionReport:
    """The names through the import's ladder, the printed title as a second
    try, then one row per card."""
    rows = [ParsedRow(line_number=i, name=item.name, quantity=item.count,
                      extra={"printed": item.printed, "at": {item.at} - {""}})
            for i, item in enumerate(seen, start=1)]
    report = resolve.resolve(rows)
    retry = [r for r in report.unresolved if r.row.extra.get("printed")
             and r.row.extra["printed"].casefold() != r.row.name.casefold()]
    if retry:
        second = resolve.resolve([ParsedRow(line_number=r.row.line_number,
                                            name=r.row.extra["printed"],
                                            quantity=r.row.quantity)
                                  for r in retry])
        by_line = {r.row.line_number: r for r in second.resolved}
        report = resolve.ResolutionReport([
            _keep_name(by_line.get(r.row.line_number), r) for r in report.resolutions])
    return _merge(_drop_noise(report))


#: An open row that is a type line read as a title ("Basic Land - Swamp",
#: "Legendary Creature - Human Knight", "Land"), not a card.
TYPE_LINE = re.compile(
    r"^(?:(?:basic|legendary|snow|world|token|tribal|kindred)\s+)*"
    r"(?:land|creature|artifact|enchantment|instant|sorcery|planeswalker|battle)"
    r"(?:\s+(?:land|creature|artifact|enchantment))*(?:\s*[-\u2013\u2014].*)?$",
    re.IGNORECASE)


def _drop_noise(report: resolve.ResolutionReport) -> resolve.ResolutionReport:
    """Without the open rows that are not cards: a type line read as a title,
    and a piece of a card already found (its first suggestion is that card,
    which a Commander deck holds once)."""
    found = {r.card.name for r in report.resolved}
    kept = [r for r in report.resolutions
            if r.card or not (TYPE_LINE.match(r.row.name)
                              or (r.suggestions and r.suggestions[0] in found))]
    return resolve.ResolutionReport(kept)


def _keep_name(found: resolve.Resolution | None, original: resolve.Resolution):
    if found is None:
        return original
    found.row = original.row
    return found


def _merge(report: resolve.ResolutionReport) -> resolve.ResolutionReport:
    """One row per card (or per unknown name), counted as a deck counts it."""
    merged: dict[str, resolve.Resolution] = {}
    for resolution in report.resolutions:
        key = (str(resolution.card.pk) if resolution.card
               else "?" + resolution.row.name.casefold())
        if key in merged:
            merged[key].row.quantity += resolution.row.quantity
            merged[key].row.extra["at"] = (merged[key].row.extra.get("at", set())
                                           | resolution.row.extra.get("at", set()))
        else:
            merged[key] = resolution
    # A card seen on two photos is one card; so is a name nobody could
    # resolve, which is far likelier a singleton than a basic land.
    for resolution in merged.values():
        if resolution.card is None or not unlimited(resolution.card):
            resolution.row.quantity = 1
    return resolve.ResolutionReport(list(merged.values()))


def is_basic(card: OracleCard | None) -> bool:
    return card is not None and card.type_line.startswith("Basic Land")


def fill_basics(report: resolve.ResolutionReport) -> tuple[resolve.ResolutionReport, bool]:
    """The basic lands as many as the deck lacks to `DECK_SIZE`, shared by how
    often each kind was seen (largest remainder). Unchanged when no basic land
    was seen, or the other cards make a deck already; then False.

    Open rows do not count: on the owner's photos (2026-12-03) a dozen of
    them were pieces of type lines ("Zombie", "Swarm"), and counting them
    left the Swamps at 13 of 31."""
    basics = [r for r in report.resolutions if is_basic(r.card)]
    others = sum(r.row.quantity for r in report.resolved if not is_basic(r.card))
    room = DECK_SIZE - others
    if not basics or room < len(basics):
        return report, False
    seen = sum(r.row.quantity for r in basics)
    shares = [room * r.row.quantity / seen for r in basics]
    counts = [math.floor(share) for share in shares]
    by_remainder = sorted(range(len(basics)), key=lambda i: shares[i] - counts[i], reverse=True)
    for i in by_remainder[:room - sum(counts)]:
        counts[i] += 1
    for resolution, count in zip(basics, counts, strict=True):
        resolution.row.quantity = max(1, count)
    return report, True


# --- PR 2: what was read, waiting to be checked -------------------------------

#: How many other cards "Not this card" offers for one row.
NEIGHBOURS = 6
#: A row's choice that keeps the name as read: the import lists it as not
#: found, with its suggestions, rather than drop it.
KEEP_AS_READ = "?"


def hold(owner, reading: Reading) -> PendingImport:
    """What the photos showed, parked for the person to check; one per person,
    a second run replaces the first (`decks.services.hold`)."""
    rows = [{
        "name": r.row.name,
        "printed": r.row.extra.get("printed", ""),
        "quantity": r.row.quantity,
        "card": str(r.card.pk) if r.card else None,
        "suggestions": r.suggestions,
        "sightings": len(r.row.extra.get("at", ())),
    } for r in reading.report.resolutions]
    PendingImport.objects.filter(owner=owner, kind=PendingImport.Kind.PHOTOS).delete()
    return PendingImport.objects.create(
        owner=owner, kind=PendingImport.Kind.PHOTOS, parser="photos",
        text=json.dumps({"photos": reading.photos, "failed": reading.failed,
                         "crowded": reading.crowded,
                         "basics_filled": reading.basics_filled, "rows": rows}))


#: The printings offered for one card, newest first: enough to find one's
#: own, few enough for a phone (a basic land has hundreds).
PRINTS_SHOWN = 60
#: How long a card's printings are kept after Scryfall gave them.
PRINTS_SECONDS = 24 * 3600


@dataclass(frozen=True)
class Printing:
    """One printing of a card, as the check page offers it (B-24)."""

    id: str
    set: str
    number: str
    set_name: str
    image: str
    #: The year it came out, "" if Scryfall gave none.
    year: str = ""

    @property
    def code(self) -> str:
        return f"{self.set.upper()} {self.number}"


def printings(card: OracleCard) -> tuple[list[Printing], int] | None:
    """Every printing of `card`, newest first, and how many it has, or None
    while Scryfall cannot be reached. Kept a day per card, so a person going
    back and forth asks Scryfall once: a basic land is six pages.

    The model cannot read a printing off a photo: on the owner's photos
    (2026-12-03) it named the right set and number for 0 of 295 cards, at
    full resolution 4 of 292, and made the rest up. So the person picks it.
    """
    key = f"photos:prints:v2:{card.pk}"
    kept = cache.get(key)
    if kept is None:
        try:
            found, total = scryfall.prints(card.pk)
        except (scryfall.ScryfallError, OSError, ValueError) as exc:
            logger.warning("printings of a card not reachable: %s", exc)
            return None
        shown = [p for p in map(_printing, found) if p and p["oracle"] == str(card.pk)]
        kept = ([{k: v for k, v in p.items() if k != "oracle"} for p in shown],
                max(total, len(shown)))
        cache.set(key, kept, PRINTS_SECONDS)
    return [Printing(**p) for p in kept[0]], kept[1]


def _printing(card: dict) -> dict | None:
    """One Scryfall card as a printing to offer, every value checked against
    its shape before it reaches a page or an import line; else None."""
    shape = printing_art._shape({"set": card.get("set"), "number": card.get("collector_number")})
    printing_id = str(card.get("id") or "").lower()
    image = str(_images(card).get("small") or "")
    if (not shape or shape[0] != "number" or not printing_art._UUID.fullmatch(printing_id)
            or not image.startswith(printing_art.ART_HOST)):
        return None
    released = str(card.get("released_at") or "")
    return {"id": printing_id, "set": shape[1], "number": shape[2],
            "set_name": str(card.get("set_name") or "")[:NAME_MAX], "image": image,
            "year": released[:4] if _RELEASED.fullmatch(released) else "",
            "oracle": printing_art._oracle_id(card)}


_RELEASED = re.compile(r"\d{4}-\d{2}-\d{2}")


#: How sure the reading of a row is (`Row.confidence`), surest first.
SURE, LIKELY, CHECK = "sure", "likely", "check"
_RANK = {SURE: 0, LIKELY: 1, CHECK: 2}


@dataclass
class Row:
    """One line of the check list: what was read, and what the person chose."""

    index: int
    name: str
    printed: str
    card: OracleCard | None
    suggestions: list[OracleCard]
    #: A card's id, `KEEP_AS_READ`, or "" to leave the row out.
    chosen: str = ""
    quantity: int = 1
    #: "Not this card" was pressed: other cards are offered.
    opened: bool = False
    neighbours: list[OracleCard] | None = None
    #: On how many tiles the card was named.
    sightings: int = 1
    #: The printing chosen: a Scryfall id from `prints`, or "".
    printing: str = ""
    #: "Choose printing" was pressed: the printings are offered.
    choosing: bool = False
    #: The card's printings, fetched when offered or chosen; None while
    #: Scryfall cannot be reached.
    prints: list[Printing] | None = None
    prints_total: int = 0
    #: The set whose printings are offered, one of `sets`; "" for the newest.
    set_filter: str = ""

    @property
    def found(self) -> bool:
        return self.card is not None

    @property
    def confidence(self) -> str:
        """`SURE`: named as the card is called, on two tiles or more - the
        tiles overlap, and on the owner's photos (2026-12-03) every card named
        twice was right, all eight wrong ones were named once. `LIKELY`: named
        as it is called, once. `CHECK`: not found, or found under another name.
        The model's own word on how sure it is told nothing: it was sure of
        all eight wrong cards."""
        if not self.found or self.read_differently:
            return CHECK
        return SURE if self.sightings >= 2 else LIKELY

    @property
    def options(self) -> list[tuple[str, OracleCard, bool]]:
        """`(value, card, chosen)` for each card this row may be: the card
        found, the suggestions, and after "Not this card" its neighbours."""
        cards = [self.card] if self.card else []
        seen, out = set(), []
        for card in [*cards, *self.suggestions, *(self.neighbours or [])]:
            if card.pk not in seen:
                seen.add(card.pk)
                out.append((str(card.pk), card, self.chosen == str(card.pk)))
        return out

    @property
    def chosen_printing(self) -> Printing | None:
        """The printing chosen, if it is one of the card's; anything else
        posted is not a printing."""
        return next((p for p in self.prints or [] if p.id == self.printing), None)

    @property
    def sets(self) -> list[Printing]:
        """One printing per set the card came out in, newest set first: what
        the set picker names (its name, year and code)."""
        seen: dict[str, Printing] = {}
        for printing in self.prints or []:
            seen.setdefault(printing.set, printing)
        return list(seen.values())

    @property
    def shown_prints(self) -> list[Printing]:
        """The printings offered: those of `set_filter`, else the newest
        `PRINTS_SHOWN`; the one chosen always among them, so it stays chosen."""
        prints = self.prints or []
        shown = ([p for p in prints if p.set == self.set_filter] if self.set_filter
                 else prints)[:PRINTS_SHOWN]
        chosen = self.chosen_printing
        return [chosen, *shown] if chosen and chosen not in shown else shown

    @property
    def keeps_card(self) -> bool:
        return bool(self.card) and self.chosen == str(self.card.pk)

    @property
    def kept_as_read(self) -> bool:
        return self.chosen == KEEP_AS_READ

    @property
    def read_differently(self) -> bool:
        """The card found is not the name as read: the person should see what was read."""
        return bool(self.card and self.card.name.casefold() != self.name.casefold()
                    and self.card.front_name.casefold() != self.name.casefold())


@dataclass
class Held:
    photos: int
    failed: list[int]
    rows: list[Row]
    basics_filled: bool = False
    crowded: list[int] = field(default_factory=list)


def load(pending: PendingImport) -> Held:
    """The parked reading, its cards fetched in one query."""
    data = json.loads(pending.text)
    names = {name for row in data["rows"] for name in row["suggestions"]}
    ids = {row["card"] for row in data["rows"] if row["card"]}
    cards = OracleCard.objects.filter(Q(pk__in=ids) | Q(name__in=names))
    by_id = {str(card.pk): card for card in cards}
    by_name = {card.name: card for card in cards}
    rows = []
    for index, row in enumerate(data["rows"]):
        card = by_id.get(row["card"] or "")
        rows.append(Row(
            index=index, name=row["name"], printed=row["printed"], card=card,
            suggestions=[by_name[name] for name in row["suggestions"] if name in by_name],
            chosen=str(card.pk) if card else KEEP_AS_READ, quantity=row["quantity"],
            sightings=row.get("sightings", 1)))
    # The surest first, so the list earns trust; what needs a look last
    # (owner 2026-12-03), and the page links down to it.
    rows.sort(key=lambda row: (_RANK[row.confidence],
                               (row.card.name if row.card else row.name).casefold()))
    return Held(photos=data["photos"], failed=data["failed"], rows=rows,
                basics_filled=data.get("basics_filled", False),
                crowded=data.get("crowded", []))


def neighbours(row: Row) -> list[OracleCard]:
    """Other cards a row may have meant: near the name as read and as
    printed, the card found left out."""
    names = []
    for name in (row.name, row.printed):
        for found in resolve.suggest(name, limit=NEIGHBOURS) if name else []:
            if found not in names:
                names.append(found)
    cards = {card.name: card for card in OracleCard.objects.filter(name__in=names)}
    found = [cards[name] for name in names if name in cards and cards[name] != row.card]
    return found[:NEIGHBOURS]


def deck_text(rows: list[Row], added: list[OracleCard]) -> str:
    """The checked list as the text importer reads it, one card per line."""
    by_id = {str(card.pk): card for row in rows
             for card in [row.card, *row.suggestions, *(row.neighbours or [])] if card}
    lines = []
    for row in rows:
        if row.chosen == KEEP_AS_READ:
            lines.append(f"{row.quantity} {row.name}")
        elif row.chosen:
            card = by_id.get(row.chosen) or OracleCard.objects.filter(pk=row.chosen).first()
            if card is not None:
                printing = row.chosen_printing if card == row.card else None
                tail = f" ({printing.set}) {printing.number}" if printing else ""
                lines.append(f"{row.quantity} {card.name}{tail}")
    lines += [f"1 {card.name}" for card in added]
    return "\n".join(lines)


__all__ = ["Answer", "CHECK", "CROWDED", "DECK_SIZE", "deck_text", "EDGE", "fill_basics", "hold",
           "is_basic", "KEEP_AS_READ", "LIKELY", "load", "MAX_PHOTOS", "MemoryOnlyUploadHandler",
           "messages", "neighbours", "parse", "PhotoRefused", "prepare", "read", "Reading", "Row",
           "Seen", "SURE", "tile_boxes", "visible"]
