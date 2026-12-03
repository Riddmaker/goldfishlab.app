"""The one and only Scryfall client.

Nothing outside this module may talk to Scryfall. One choke point is what makes
the rate limit, the mandatory headers and the retry policy enforceable instead
of aspirational.

Three traps, all of them already paid for during the deck research:

1. **`User-Agent` *and* `Accept` are both mandatory.** Omit either and the
   API answers HTTP 400, not 403 - so it reads like a malformed request, and
   you go looking in the wrong place.
2. **Stay under 10 requests/second.** Scryfall asks for 50-100 ms between
   requests; `MIN_INTERVAL` is 100 ms and is enforced process-wide.
3. **Bulk, never per-card, for the catalogue.** Walking 38,000 cards through
   the per-card endpoints would take an hour and is exactly what the bulk files
   exist to prevent. The one per-request lookup is `collection`: the art of
   the printings one imported file named, a request per 75 of them, on the
   worker (`decks.printing_art`).

Why `urllib` and not `requests`/`httpx`: the production container runs on a
128 MiB cloudlet, and this module needs three verbs. A dependency that has to
be audited, pinned and patched forever should buy more than `.json()`.
"""

import gzip
import json
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.utils.dateparse import parse_datetime

BULK_ENDPOINT = "https://api.scryfall.com/bulk-data"
SETS_ENDPOINT = "https://api.scryfall.com/sets"
COLLECTION_ENDPOINT = "https://api.scryfall.com/cards/collection"
SEARCH_ENDPOINT = "https://api.scryfall.com/cards/search"
#: Pages of a card's printings asked at most: 1400, past the 950 of a basic.
PRINTS_PAGES = 8

# `/cards/collection` takes at most this many identifiers per request, and is
# one of the endpoints Scryfall asks to be called more slowly than the rest.
COLLECTION_BATCH = 75
COLLECTION_INTERVAL = 0.5

# Scryfall's documented ceiling is 10 requests/second; they ask for 50-100 ms
# of delay. We take the slow end of their own advice.
MIN_INTERVAL = 0.1

MAX_RETRIES = 4
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})

# Only these two schemes are ever opened. The guard exists because `--source`
# accepts an operator-supplied string, and urllib would happily open file://
# or ftp:// with it.
ALLOWED_SCHEMES = frozenset({"https"})

_last_request_at = 0.0


class ScryfallError(RuntimeError):
    """Scryfall could not be reached, or answered with something unusable."""


@dataclass(frozen=True)
class BulkMeta:
    """The descriptor for one bulk file."""

    kind: str
    updated_at: datetime
    download_uri: str
    compressed_size: int


def _user_agent() -> str:
    return getattr(settings, "SCRYFALL_USER_AGENT", "GoldfishLab/0.1")


def _throttle() -> None:
    """Sleep just long enough to stay under the rate limit."""
    global _last_request_at
    elapsed = time.monotonic() - _last_request_at
    if elapsed < MIN_INTERVAL:
        time.sleep(MIN_INTERVAL - elapsed)
    _last_request_at = time.monotonic()


def _check_scheme(url: str) -> None:
    scheme = urllib.parse.urlparse(url).scheme
    if scheme not in ALLOWED_SCHEMES:
        raise ScryfallError(f"refusing to open URL with scheme {scheme!r}: {url}")


def _open(url: str, *, accept: str, timeout: int = 60, body: dict | None = None,
          retries: int = MAX_RETRIES):
    """A rate-limited, retrying request. Returns an open response.

    A GET, or a POST of `body` as JSON. Retries only on 429 and 5xx. A 400 or
    404 is a bug in the caller and retrying it just makes the bug slower to
    find.
    """
    _check_scheme(url)
    headers = {"User-Agent": _user_agent(), "Accept": accept}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"

    last_error: Exception | None = None
    for attempt in range(retries):
        _throttle()
        # _check_scheme above restricts this to https, which is what S310 asks for.
        request = urllib.request.Request(url, data=data, headers=headers)  # noqa: S310
        try:
            return urllib.request.urlopen(request, timeout=timeout)  # noqa: S310
        except urllib.error.HTTPError as exc:
            last_error = exc
            if exc.code not in RETRY_STATUSES:
                raise ScryfallError(f"HTTP {exc.code} from {url}: {exc.reason}") from exc
            # Honour Retry-After when Scryfall sends one, else exponential.
            wait = float(exc.headers.get("Retry-After") or 0) or 2**attempt
            time.sleep(wait)
        except urllib.error.URLError as exc:
            last_error = exc
            time.sleep(2**attempt)

    raise ScryfallError(f"giving up on {url} after {retries} attempts: {last_error}")


def bulk_metadata(kind: str) -> BulkMeta:
    """Describe one bulk file, without downloading it.

    `updated_at` is the idempotency key: unchanged means there is nothing to do,
    and the 24 MB never leaves Scryfall's CDN.
    """
    with _open(BULK_ENDPOINT, accept="application/json") as response:
        payload = json.load(response)

    for entry in payload.get("data", []):
        if entry.get("type") != kind:
            continue
        updated = parse_datetime(entry["updated_at"])
        if updated is None:
            raise ScryfallError(f"unparseable updated_at for {kind}: {entry['updated_at']!r}")
        # Scryfall serves JSONL only; there is no plain-JSON download any more.
        return BulkMeta(
            kind=kind,
            updated_at=updated,
            download_uri=entry["jsonl_download_uri"],
            compressed_size=int(entry.get("compressed_size") or 0),
        )

    available = [entry.get("type") for entry in payload.get("data", [])]
    raise ScryfallError(f"no bulk data of type {kind!r}; available: {available}")


def sets_fingerprint() -> str:
    """How many sets and printings Scryfall knows, as "sets:printings".

    The nightly job's cheap pre-check (phase 12 J18). Every bulk file is
    regenerated daily, so its `updated_at` changes even when no card did; one
    request to `/sets` (about 70 KB on the wire) tells whether a set was added
    or a set's `card_count` grew, which is what new cards and previews do.
    Errata and bans change neither number - the weekly full run is for those.
    """
    with _open(SETS_ENDPOINT, accept="application/json") as response:
        payload = json.load(response)

    sets = payload.get("data") or []
    if not sets or payload.get("has_more"):
        # One page has always held every set; a paged answer would make the
        # count wrong in a way nobody notices, so it is an error instead.
        raise ScryfallError(
            f"unexpected /sets answer: {len(sets)} sets, has_more={payload.get('has_more')}"
        )
    printings = sum(int(entry.get("card_count") or 0) for entry in sets)
    return f"{len(sets)}:{printings}"


def collection(identifiers: list[dict], *, timeout: int = 10) -> list[dict]:
    """The printings `identifiers` name, as Scryfall card objects.

    For the art of the printings an imported file named (`decks.printing_art`):
    a handful of requests per import, never the catalogue - that stays bulk.
    Each identifier is `{"id": ...}`, `{"set": ..., "collector_number": ...}`
    or `{"name": ..., "set": ...}`. What Scryfall does not know is left out
    of the answer, not raised. Short timeouts and two attempts: the art is a
    nicety, and the deck page waits for it.
    """
    cards: list[dict] = []
    for start in range(0, len(identifiers), COLLECTION_BATCH):
        if start:
            time.sleep(COLLECTION_INTERVAL)
        batch = identifiers[start:start + COLLECTION_BATCH]
        with _open(COLLECTION_ENDPOINT, accept="application/json", timeout=timeout,
                   body={"identifiers": batch}, retries=2) as response:
            payload = json.load(response)
        cards.extend(card for card in payload.get("data") or [] if isinstance(card, dict))
    return cards


def prints(oracle_id: uuid.UUID, *, timeout: int = 10) -> tuple[list[dict], int]:
    """Every printing of one card, newest first, and how many Scryfall says
    there are: its search, page by page (175 each, at most `PRINTS_PAGES`),
    half a second apart - search allows two requests a second.

    For the photo import's "Choose printing" (B-24): asked when the person
    asks, never the catalogue. The query is built from the card's UUID only,
    so nothing a person typed reaches Scryfall; a next page is followed only
    if it is Scryfall's search again.
    """
    query = urllib.parse.urlencode({"q": f"oracleid:{uuid.UUID(str(oracle_id))}",
                                    "unique": "prints", "order": "released", "dir": "desc"})
    url, cards, total = f"{SEARCH_ENDPOINT}?{query}", [], 0
    for page in range(PRINTS_PAGES):
        if page:
            time.sleep(COLLECTION_INTERVAL)
        with _open(url, accept="application/json", timeout=timeout, retries=2) as response:
            payload = json.load(response)
        cards += [card for card in payload.get("data") or [] if isinstance(card, dict)]
        total = payload.get("total_cards") if isinstance(payload.get("total_cards"), int) else 0
        url = str(payload.get("next_page") or "")
        if not payload.get("has_more") or not url.startswith(f"{SEARCH_ENDPOINT}?"):
            break
    return cards, max(total, len(cards))


def stream_jsonl(source: str | Path, *, timeout: int = 300) -> Iterator[dict]:
    """Yield one parsed object per line from a gzipped JSONL source.

    `source` is an https URL or a local path - the local form exists so tests
    and repeat development runs work from a committed fixture instead of
    hammering the CDN.

    The whole point of JSONL over the monolithic JSON file: peak memory is one
    line, not one file. Never replace this with `json.load()`.
    """
    path = Path(source) if not str(source).startswith("http") else None

    if path is not None:
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            yield from _parse_lines(handle)
        return

    with _open(str(source), accept="*/*", timeout=timeout) as response:
        # Content-Type is application/gzip with no Content-Encoding header, so
        # urllib does not decompress it for us and GzipFile must.
        with gzip.GzipFile(fileobj=response) as raw:
            yield from _parse_lines(line.decode("utf-8") for line in raw)


def download(uri: str, dest: Path, *, timeout: int = 300) -> int:
    """Copy a bulk file to disk, in 1 MB chunks. Returns bytes written.

    Used when a file has to be read more than once: three passes over a local
    6 MB copy beat three trips to the CDN, and beat holding it in memory.
    """
    written = 0
    with _open(uri, accept="*/*", timeout=timeout) as response, open(dest, "wb") as handle:
        while chunk := response.read(1 << 20):
            handle.write(chunk)
            written += len(chunk)
    return written


def _parse_lines(lines) -> Iterator[dict]:
    for line in lines:
        line = line.strip()
        if line:
            yield json.loads(line)
