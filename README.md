# Goldfish Lab

**Know your deck like you played it since childhood.**

It actually plays your deck: most Magic deck tools look at your list and guess. Goldfish Lab shuffles it, keeps or mulligans a
real opening hand, plays land drops, casts spells in a sensible order and does it again thousands
of times — then reports what actually happened.

The simulation engine is validated against the exact hypergeometric distribution, so its numbers
agree with closed-form mathematics wherever closed-form mathematics applies. It is also checked
against Frank Karsten's coloured-source table for 99-card decks: counted his way with his mulligan
rule it gives his numbers, and since engine v38, which takes the free mulligan as he does, the
engine's own rule needs his number for 17 of his 19 costs and is within sampling error of the
other two (`python manage.py engine_karsten`, `tests/test_karsten.py`, the methodology page's
"Checked against Karsten").

> Unofficial Fan Content permitted under the Wizards of the Coast Fan Content Policy.
> Not approved or endorsed by Wizards. Portions of the materials used are property of
> Wizards of the Coast. ©Wizards of the Coast LLC.

---

## Status

**Phases 0 (Foundations), 0b (Design system), 1 (Card database & deck import), 2 (engine generalization), 3 (background simulation & reports), 4 (the honesty layer), 5 (interactive playtest) and 5b (the effect catalogue) are complete, and 6 (billing) are complete, and Phase 7 §1 (combo lookup) and §2
(turns-to-assemble) both landed on 2026-09-21:** a deck stored in Postgres simulates identically to the hand-written reference deck, the engine makes, spends and now reports all five colours separately, a deck can be simulated in the background — thousands of games spread across workers — with a progress bar that needs no hand-written JavaScript and a report whose opening-hand distribution visibly matches the exact hypergeometric, and every value the engine reads off a card can be inspected, traced to its source and corrected by hand. A deck can also be **played by hand**, one game at a time, with undo, redo and fork. Seven **test decks** cover shapes the reference deck does not have — five colours, no commander, twenty lands, forty-five, and one made entirely of cards the engine cannot read.

Paid plans go through hosted Stripe Checkout, so no card number reaches this application and the signed webhook is the only thing that may change what somebody is entitled to.

Combos come from Commander Spellbook's curated list, and then the simulator does the thing only a
simulator can: it says **how long each one takes to come together**. Not "your deck contains this"
but "it is together by turn six in four percent of games" — and, for a combo you are one card
short of, "add Phyrexian Altar and it would be". A card counts only when it is in the zone the
combo needs it in, the added card is named on the page because the simulated deck was one card
larger than the real one, and a combo that needs *any creature with persist* gets the requirement
in words and no percentage at all.

**The bracket check (P8)**: Wizards describes each Commander Bracket by how long a game should
last (at least 9, 8, 6 and 4 turns; cEDH any turn). Every run report times the combos the deck
holds that end the game on their own — `Combo.ends_the_game` reads Spellbook's feature names, so an
infinite-mana loop does not count — counts each game once at the first such combo
(`result["wins"]`), and says which brackets that speed fits: one fits while fewer than half the
games have such a combo together before its turn (`simulations/report.py`, `BRACKETS`). A run too
short for a bracket says so, and the page says speed is one rule among several.

**The changelog (C7)**: `/changelog/` lists what changed, newest first, in every language, with an
RSS feed per language (`/changelog/feed/`, `/de/changelog/feed/`, ...). The entries are code
(`changelog/entries.py`), each title and text a catalogue string: **a change a person would notice
brings its entry, and its translations, in the same pull request.** An entry dated in the future
waits for its day. Below the feed the page offers one mail a month - off for every account until
it is asked for there or on "Your plan", and stopped with one click in the mail, on the page or on
"Your plan" (see "The changelog mail" below).

**The weekly news (PR 22)**: `/news/` has the week's Commander news, a headline and two or three
sentences per story in every language, each with a link to the article it comes from, and an RSS
feed per language (`/news/feed/`). A Claude routine on the owner's account writes it, following
[`news/ROUTINE.md`](news/ROUTINE.md): it opens a pull request into `dev` with one file,
`news/issues/<YYYY>-W<ww>.json`, and nothing goes live until the owner has read and merged it. The
page says so in a label, and the legal notice names who is editorially responsible.
`python -m news.check` (plain Python, no Django) checks every week against `news/rules.py`:
- only the listed sources over https, never Wizards, Scryfall or Reddit (the routine finds topics
  with its web search too, but writes only from the sources)
- every language present, no markup
- the facts in the English text
- no link twice

With `--week` and `--sources` it also checks the week against the texts it was written from: each
fact has to stand in them, and no eight words may be copied. The mail is the changelog's (see
below), once a week.

Every result says **how much of the deck the engine could read** - this application's limit to fix, with every gap listed. It used to be two numbers, the second being how much of the deck somebody had given a casting order; three quarters of every gap turned out to be that question, and since Phase 9 C nobody is asked it any more: the engine casts the cheapest affordable spell first (plus a built-in order for a few dozen well-known cards), because the product is statistics about a deck, not steering a game.
See [docs/phases/](docs/phases/README.md) for how it was built, phase by phase.

**Phase 8's local half landed on 2026-09-22**: a Content-Security-Policy on every response, rate limits that are counted somewhere shared rather than per worker, an upload row ceiling, `pip-audit` in CI, env-gated Sentry, JSON logging in production, terms and a privacy policy, a data export and an account deletion that both actually work, and an [`/about/methodology`](https://goldfishlab.app/about/methodology/) page saying plainly what is simulated and what is not.

**Live at [goldfishlab.app](https://goldfishlab.app) since 2026-09-28** (Phase 8). **Phase 9 (2026-09-28 to 30)** made it
decks only, with fewer words and more pictures: an import page with a drop zone, a deck page of
card pictures with filters, charts of what was drawn by category and mana value, a playtest board
laid out like a card game, a guest trial that needs no account ("Try it now") and a red marker on
every deck the engine could not fully read. The collection and the casting-order screen are gone.
**Phase 10 (2026-10-02)** followed the first user test: honest numbers (what a tutor fetches,
draws only, coverage over every copy), a calmer report with an "Advanced" fold, line charts that
explain themselves, a smoothed progress bar, a living logo, and a written deck summary
(Mistral). **Phase 11 (2026-10-03)** followed the second: a chart per strategy, a ticker of what
others are doing on the home page, and a summary that names the deck's strategies and suggests
cards for each from the catalogue. **Phase 12 (2026-10-04)** translated the site: German,
French, Italian, Spanish, Portuguese (Brazil) and Japanese, the mails, allauth's pages, the
methodology and the legal pages (English stays binding), and the deck summary is written in the
reader's language. Each language is switched on per deployment (`LANGUAGES_ON`).
**Load protection (2026-10-06)** came before the launch: a guest gets one free summary however
often it uploads, at most `SUMMARIES_PER_DAY` summaries a day (guests at most
`GUEST_SUMMARIES_PER_DAY` of them; at the ceiling they pause until midnight and nobody is charged),
a summary whose worker died is closed and refunded, and a waiting run says how many are ahead.
**Search basics (P3)** followed: `robots.txt`, `sitemap.xml` with the public pages, a canonical
address on each of them (`SITE_URL`) and `noindex` on every other page, Open Graph and Twitter
card tags with a shared preview image, and a public pricing page at `/pricing/`. In production a
GET on any other host (www., the hoster's domain) is a 301 to the same path on `SITE_URL`
(`core/hosts.py`, `SITE_URL_REDIRECT`), and the changelog feed says `X-Robots-Tag: noindex`.
**Shareable reports (P4)**: the owner of a finished run can share it as `/r/<token>/`, a page
anybody can read without an account (indexable, but not in the sitemap). It freezes the deck's
name, commander and card list as they were run, and the written summary only if it was written
about exactly that deck. The owner sees how often others opened it, can copy it as text, and can
stop sharing, which kills the link. A guest is asked to save the deck first.
**Language in the URL (P10)**: the public pages (home, `/try/`, pricing, methodology, the legal
pages and shared reports) have an address per language - `/pricing/` in English, `/de/pricing/`
in German - with hreflang links between them (`x-default` is the English one) and every version
in the sitemap. The English address sends a person whose account, cookie or browser asks for
another language on to that one; a search engine stays. The app keeps one address per page, and
a share link names no language (`accounts/middleware.py`, `core/seo.py`).
**Measurement (P2)**: daily counts that name nobody (`metrics/`): guests started and saved,
accounts opened, simulations by guests and by accounts, shared reports opened, and each person
once per week they simulate - the launch plan's lead metric. `/admin/stats/` (staff only, linked
from the admin's home) and `python manage.py stats` show the last 12 weeks, the last full week
against the next target (250 a week by 31 Dec 2026, 400 by 31 Mar 2027, 800 by 30 Sep 2027), and
how many accounts simulated again within 7 and 30 days of their first simulation. The privacy
policy describes the counts.
**Fake door (P9)**: every finished report offers "Compare two versions" with its price (small
comparisons free, large series with a plan at CHF 9 a month). The feature is not built; a click
is counted once per session and answered honestly (`metrics/doors.py`). The stats page holds the
clicks against reports viewed: gate G3 passes at 5 % of 200 or more.
**Summaries on Large 4 (2026-10-21)**: the deck summary is written by `mistral-large-4-0` with
`reasoning_effort: "none"` (`MISTRAL_MODEL`, `MISTRAL_REASONING_EFFORT`), chosen by comparing it
with `mistral-medium-2604` on 21 decks in all seven languages. Summaries have their own queue,
`summaries`, consumed by a thread pool beside worker-short's worker (`CELERY_SUMMARY_WORKER=1`,
`start.sh`; `worker_summaries` in compose), so a summary never holds up a small run. The run page
waits for the summary started with it in the progress bar and shows once, whole. Under a written
summary, "Was this summary helpful?" keeps the answer, an optional comment and a copy of the whole
case (`SummaryFeedback`); `python manage.py summary_feedback` writes the cases to
`.data/summary_feedback.jsonl`, unhelpful first, with nobody named.

**Deck versions (Workshop, 2026-11-25)**: "New version" on the deck page takes cards out and
puts cards in - ticked from the page's own cuts and strategy picks, or found with a card search -
and keeps the list before as it was (`decks/versions.py`, `DeckVersion`). The deck's own rows
always hold the version it is in, so the engine, runs and hand need no change; a run belongs to a
version by its `list_print`. The timeline on the deck page shows each version's changes by card
and by group, its runs, and lets the owner choose or remove one; a removed version's runs stay as
"runs of an old list". Version 1 is made from the list on the first new version; a re-import of
a versioned deck becomes a version of its own.

**Data pages (P11)**: every Commander precon since 2025, simulated the same way (10,000 games, 6
turns, the multiplayer draw rule) and public in every language: a sortable table at
`/data/commander-precons/` and one page per precon with its full report, both in the sitemap.
The lists come from MTGJSON, matched to the catalogue by oracle id; see "The data pages" below.
The article `/data/how-many-lands-in-commander/` rebuilds the best-read precons with 33 to 40
lands and shows what one land more or less changes, every number worked out from the runs.

**Community links and the privacy change (C1, M3, D2)**: the footer links the Discord server and
the Ko-fi page once `DISCORD_URL` and `KOFI_URL` are set (plain links, no widget). The privacy
policy allows one labelled sponsor and labelled shop links, names Discord and Ko-fi while they
are linked, and names the EU representative once `LEGAL_EU_REP_*` is set. An account that agreed
to an older version is shown the change once and asked for an OK (`accounts/consent.py`; bump
`CONSENT_VERSION` only for a change people must see).
Product decisions live in the sibling `magic-project` repository's `instructions.md`, section
"Teil 2".

## Requirements

- **Python 3.13** (`py -3.13` on Windows; the bare `python` may resolve to an older version)
- Docker + Docker Compose
- No Node.js — Tailwind runs from a pinned standalone binary

## Local development

```bash
py -3.13 -m venv .venv
.venv/Scripts/python -m pip install -r requirements-dev.txt   # Linux/macOS: .venv/bin/python
.venv/Scripts/python scripts/bootstrap_env.py                 # writes .env with generated secrets

# Build the CSS once (or add --watch while working on templates).
# Adding a template is a CSS change: Tailwind emits only the classes it finds
# by scanning source files, so a new template without a rebuild renders
# unstyled while still answering HTTP 200. tests/test_css_build.py catches it.
.venv/Scripts/python scripts/get_tailwind.py
.bin/tailwindcss -i assets/css/input.css -o static/css/main.css --watch

# htmx is committed, so this is only needed when upgrading it.
.venv/Scripts/python scripts/get_htmx.py

docker compose up
```

**Editing a template needs `docker compose restart web`.** Django 5.2 caches compiled templates
even with `DEBUG=True`, and gunicorn's `--reload` only watches `.py` files — so a template fix
sits on disk, correct, while the browser keeps showing the old page.

**Changing the engine needs `docker compose restart web worker worker_short worker_summaries`.** The workers are
what run `simulation/`, and they do not reload. A report once came back missing a whole table
because the run had been computed by a worker still holding the previous version in memory.

Then open <http://localhost:8000>. Host port 8000 maps to container port **8080**.

## Loading the card catalogue

```bash
# Both Scryfall bulk files. Skips the download entirely when nothing changed
# upstream, so it is safe to run on boot or from a nightly task.
.venv/Scripts/python manage.py ingest_scryfall

.venv/Scripts/python manage.py ingest_scryfall --kind oracle_tags --force --measure
```

Roughly 35,500 cards and 4,500 Oracle tags, rolled up to ~430,000 card-tag links. The
whole run streams: peak memory stays around 16 MB regardless of file size, which is
checked by a test because the production cloudlet has 128 MiB in total.

**The same command derives the card profiles the engine reads**, whenever cards or tags
changed or any card has none. After a change to `cards/profiles.py` with no new bulk file,
re-derive them on their own:

```bash
.venv/Scripts/python manage.py ingest_scryfall --profiles
```

Both also translate [Forge](https://github.com/Card-Forge/forge)'s card scripts into blocks
(`cards/forge_import.py`), from the copy of one pinned commit in `cards/data/` - only when the
pin, the translation or the catalogue changed. The pin moves only by pull request, so a deck's
numbers never change between two deploys of the same code. New blocks derive the profiles
again: where the reader left something open, `cards/forge_merge.py` takes it from the blocks,
family by family (mana, entering tapped, land searches, Treasure, draws), only from an
ability read whole, never over a reading, and marked `forge` in the profile's source map. What
neither gives the engine gets a review reason. A change to the translation bumps
`forge_import.TRANSLATION`, or the next run skips it:

```bash
# Once: git clone --filter=blob:none --sparse https://github.com/Card-Forge/forge .data/forge
#       git -C .data/forge sparse-checkout set forge-gui/res/cardsfolder
# Then check out the commit to pin there, and:
.venv/Scripts/python manage.py forge_pack            # writes cards/data/, commit both files
.venv/Scripts/python manage.py forge_disagreements   # where Forge and our reader differ
.venv/Scripts/python manage.py forge_check --old OLD.jsonl.gz   # what a new pin changes, no database
.venv/Scripts/python manage.py forge_gaps --top 20   # what the reader leaves open, by decks touched
```

Normally the pin moves by itself: `.github/workflows/forge-sync.yml` runs on Mondays, packs
Forge's newest commit, checks it with `forge_check` (more than 1 % of scripts failing to
translate fails the run and opens an issue "Forge sync failed"), keeps the two pin files as the
run's artifact `forge-pin` for seven days and opens or updates one issue "Forge pin ready" with
the report - the cards that read less than before, grouped by cause - and the two commands that take the files
over. A session runs them, then the suite, and commits the pin to `dev`: no workflow writes this
repository. After the deploy the nightly catalogue job takes the new pin over without a Scryfall
fetch.

The weekly operator jobs - this one and the Search Console review
(`.github/workflows/seo-review.yml`, `scripts/search_console.py`: last week against the week
before, one issue per ISO week) - are called workflows. The private repository
`Riddmaker/goldfishlab-ops` calls them on a schedule, so their issues, logs, artifacts and the
Search Console key stay private; its variables `FORGE_SYNC` and `SEO_REVIEW` switch them on.
`python scripts/search_console.py --fixture tests/fixtures/search_console --out OUT` builds the
report from recorded answers, without a key (`pip install -r requirements-seo.txt` for the real
one).

Then, for a deck to look at locally:

```bash
.venv/Scripts/python manage.py seed_demo_deck    # development only; refuses if DEBUG is off
```

## Playing a deck by hand

Open a deck and press **Draw a hand**. There is no management command for this on purpose: a
playtest is a session somebody is sitting in front of, not a batch job.

The simulation answers "what usually happens". The playtest is for the turn you want to look at
yourself. It is **server-authoritative and event-sourced**: a session stores the shuffle's seed
and the list of actions taken, and the board is that list replayed. Undo marks actions undone,
redo un-marks them, and **fork** copies the first *n* into a new session — so "what if I had
kept the land instead" costs one INSERT per action rather than a second engine.

Every action is a real `<form method="post">`. htmx swaps the board in place when it is
available, and the identical POST redirects and re-renders when it is not; every action is
tested both ways. Legality is **advisory** — the board highlights what the floating mana can pay
for and forbids nothing, because full manual control is what a paper playtest gives you.

The board is laid out like a card game on a screen: a bar with the turn, the phases and the
floating mana as coloured pips; the table with the command zone, the library, the battlefield
rows and the graveyard and exile; the hand as a fan of card pictures. Resting the pointer on a
card straightens and enlarges it until its rules text reads, and clicking it plays it - each card
is its own form. A fresh hand offers **Mulligan** and **Keep** and nothing else (the engine has no
"kept" flag, so the view reads it off the actions). On a phone the fan is a row that scrolls
sideways. Mana is counted once, when the main phase opens, exactly as in the simulation, so the
draw step says to play the land first.

The agent and the player drive the same code. `simulation/actions.py` is the only implementation
of what casting a spell means, and `agent.take_turn` chooses from the same `legal_actions` a
person clicks.

## Paid plans

**Payments are off unless `STRIPE_SECRET_KEY` is set**, which is every environment but
production. The plans page then says so and offers nothing to buy; the limits are still
enforced and everyone is on Free. That is also how the whole integration is tested: no keys, no
mocking, no network.

**The plans (P5)**: Goldfish (free, 9 turns), Koi (CHF 4 a month or 36 a year, 12 turns) and
Kraken (CHF 9 a month or 84 a year, 15 turns); guests stay at 6 turns. A plan is bought by the
month on `stripe_price_id` and by the year on `stripe_annual_price_id`; both buy the same limits,
and a plan without the annual id offers no year. Both ids are set in the admin once the prices
exist in Stripe.

With keys set, upgrading goes through **hosted Stripe Checkout** and everything afterwards —
card, invoices, cancelling — through the **hosted Customer Portal**. No card number reaches this
application, and the signed webhook at `/billing/webhook/` is the only thing that may change
what somebody is entitled to. Never the success redirect: anybody can reach that by typing the
URL.

```bash
# Point Stripe's CLI at the local endpoint. It prints its OWN webhook secret,
# which is not the dashboard's - mixing them up fails every signature check
# with a message that looks like an attack.
stripe listen --forward-to localhost:8000/billing/webhook/
```

Before taking the first real payment, check the setup against Stripe, read-only:

```bash
# One line per finding (OK / WARN / FAIL): the key's mode (never the key), each paid
# plan's prices (amount, interval, currency options, tax code on the product) and the
# webhook endpoint for SITE_URL with the six events billing/services.py handles.
# Exits non-zero when anything would make a payment go wrong.
python manage.py stripe_check
```

## The account mails

```bash
# Every mail allauth can send (confirm, reset, notifications), as HTML and text files.
.venv/Scripts/python manage.py preview_mails          # -> screenshots/mails/index.html
```

The mails are templates in `templates/account/email/`, one text and one HTML version each; the
sample contexts live in `accounts/mail_samples.py`. A browser shows the layout and the words -
a real phone mail app is still the test that counts.

### Landing in the inbox

Production sends through `core.mail.EmailBackend`, Django's SMTP backend plus three headers,
each only where the caller set none: a `Message-ID` on the From domain (not the node's host
name), `Reply-To: DJANGO_EMAIL_REPLY_TO` (the From address, `noreply@`, is no mailbox; the
default is `hello@`) and `Auto-Submitted: auto-generated` (RFC 3834). Every link in a mail
points at the host the request came in on. `tests/test_mail_backend.py` holds all of it.

The domain's side is DNS, not code: an SPF record that allows the SMTP provider, DKIM signing
switched on at the provider with its key published, and a DMARC record whose reports someone
reads. To check one mail end to end, send it to a [mail-tester.com](https://www.mail-tester.com)
address, or to a Hotmail address and read the headers: `Authentication-Results` should say
`spf=pass`, `dkim=pass` (`header.d=` the From domain), `dmarc=pass` and `compauth=pass`;
`X-MS-Exchange-Organization-SCL` is Microsoft's spam score (5 and up goes to Junk). With all
four passing, a young domain on a shared sending IP can still land in Junk until it has a
history; that is reputation, which only time, volume and "Not junk" clicks build.

### The changelog mail

`changelog.digest` runs from beat on the first of each month at 09:00 and mails the month before's
entries - nothing, when the month had none - to every account that switched the mail on and has a
confirmed address, in its own language, in batches of 50 (`changelog.send`). `User.changelog_mailed`
makes a retried batch skip who already has it; `changelog_mail_since` is the record of consent.
Every mail carries `List-Unsubscribe` and `List-Unsubscribe-Post` (RFC 8058) to a signed link that
can only switch the mail off; opening it shows a button and changes nothing, because mail services
open every link to scan it. Without a visitor account the click on "Subscribe by email" is kept in
the session for a day and applied when the account is made or signs in (`changelog.services`).

It is off without `CHANGELOG_FROM_EMAIL` (the page then offers the feed alone). The sender may
have its own SMTP login, `CHANGELOG_EMAIL_HOST_USER`/`_PASSWORD`; blank uses the site's
(`.env.example`). `preview_mails` writes a sample as `changelog_digest.html`.

### The news mail

`news.digest` runs from beat every morning at 09:30. A week goes live with its deploy, which is no
fixed day. It mails the newest published week, once, to every account that switched the news on
and has a confirmed address, in its own language (`news.send`, batches of 50). It stops sending a
week once it is more than seven days old. `User.news_mailed` holds the day of the week last sent,
and `news_mail_since` is the record of consent.

The rules are the changelog's and live in `core/mailing.py`: off until asked for, the wish kept
for a day before there is an account, a one-click signed link in every mail. Each list has its
own salt, so a news link cannot stop the changelog. Both mails link "All your mail settings" on
"Your plan", where both switches are. The news goes out from the changelog's sender and login, so
it is off without `CHANGELOG_FROM_EMAIL` too.

### Cards the engine could not read (P19a)

The player answers an unreadable card on their own deck, as before. The operator learns about it
too: after every upload (`decks.services.import_deck`, not the site's own precons) the worker
reads the deck once more with the built-in annotations only, and counts each card the engine alone
could not read on an `UnreadCard` row - card, reasons, how often, engine version; no deck, no
account. Admin → *Unread cards* lists them by how often they came up, with the card text and what
players answered for them, in aggregate. Beat closes the ones the engine reads now every night at
03:30 (`simulations.recheck_unread`) and mails the new ones to `ALERT_EMAIL` on Mondays at 08:00
(`simulations.mail_unread`); no new cards, no mail. A card set to *Won't fix* (it needs an
opponent) is still counted and no longer mailed. The plan behind it is issue #36.

Language-model drafts of a card's building blocks start as a comparison (card model phase 5):
`python manage.py draft_compare --models mistral-medium-2604 <a larger model>` sends cards the
reader reads, with a few others as examples, to each model and scores the answers against the
reading - per card, and per building block right, missed or added - with the tokens they cost. It
needs `MISTRAL_API_KEY`, checks the model ids against Mistral's model list, stores nothing and
writes the answers to `.data/draft_compare.json`. A review queue follows only if more than half of
the cards come back exactly right.

### Teaching the engine more cards (P19)

Each round of issue #36 teaches the engine a class of cards it could not read, and
`tests/test_engine_coverage.py` makes sure nothing else reads worse on the way. It loads a fixed
slice of the catalogue (`tests/fixtures/coverage_cards.json.gz`: the 2,000 most-played Commander
cards and every card of the development decks), reads each card with the reader and the engine
alone, and simulates four real three-colour precons with a fixed seed. Both must equal the
committed snapshots (`coverage_snapshot.json`, `coverage_numbers.json`); a failure names every
card and number that changed. A card under LOST is a bug. Anything else, once looked at, is
written with `COVERAGE_WRITE=1 pytest tests/test_engine_coverage.py` and committed with the change.

```bash
python manage.py engine_coverage                  # coverage of today's catalogue and decks
python manage.py engine_coverage --check          # today's catalogue against the snapshot
python manage.py engine_coverage --export-fixture # rebuild the slice (full catalogue + precons)
# Between engine versions, on the whole catalogue (frozen file in .data/, never committed):
python manage.py engine_coverage --freeze         # freeze today's reading of every card
python manage.py engine_coverage --diff --explain # every card that moved since, with its cause
# One turn of the loop, against the local server only: a deck of the most-played cards the
# engine cannot read, uploaded through /decks/import/ as a local test account, the review
# walk followed to the end and checked against the engine (report in /tmp). Each turn empties
# that account's decks and monthly counters first, so the free plan's caps never refuse it.
python scripts/coverage_loop.py --colours URG [--skip 60]
```

### Keeping games the same (card model, phase 4)

Phase 4 moves the engine onto blocks one family at a time, and until PR 17 no game may change.
`simulation/trace.py` writes a game as one record per turn; two engines that play the same game
write the same records. In CI, the module of `tests/test_engine_coverage.py` also plays every deck
of the development database (`tests/fixtures/trace_decks.json`, plus one deck with two
commanders) against the committed digests in `game_traces.json`, and plays each again saving and
restoring the game before every turn. A change meant to move games rewrites them with
`TRACE_WRITE=1 pytest tests/test_engine_coverage.py`.

```bash
# On the development database; files in .data/, never committed. Make the frozen files again
# from a worktree of the last merged main whenever the database changes.
python manage.py engine_games --build     # draw the gate corpus once (database decks + drawn)
python manage.py engine_games --freeze    # 1,000 games of 8 turns per deck, turn digests
python manage.py engine_games --diff      # the decks whose games moved, and the first turn
python manage.py engine_numbers --save    # the database decks' numbers, 10,000 games each
python manage.py engine_numbers --diff    # every number that moved since
python scripts/bench_engine.py --baseline <worktree of main>   # speed ratio, gate 0.90
```

The engine plays blocks family by family. Since PR 13 the mana family - mana abilities, rituals,
cost reduction, altars, tapping others, Moxen, mills, stores, flips - lives in `Card.abilities`,
built from the atoms in `simulation/rules/` (selector, amount, condition, cost), and the engine
reads only their compiled view (`card.mana`). Since PR 14 lands, costs and spells follow the same
way - entering tapped and its condition, land searches, Landers, tutors, additional costs, exile on
cast, what a spell draws, discards, puts back or costs in life - with their view `card.play`; since
PR 15 triggers, turns and combat (upkeep, end step, +1/+1 counters, combat triggers, equip, Germs,
Treasures) with `card.turn`. What `Card` keeps as fields is printed on the card or a play hint, beside its blocks. A
card's rules are written as the fields of `simulation.build.MadeWith` - what the adapter compiles,
what a test spells out - which `simulation.build.card` turns into blocks with the encoders of
`simulation/rules/mana.py`, `play.py` and `turns.py`. Nothing turns blocks back into fields (the
decoder retired in phase 5): the engine, the wording, the editor and the reports read the compiled
views (`card.mana`, `card.play`, `card.turn`), and a card is stored as its blocks
(`simulation/serial.py`, which still loads a card stored the old way). `engine_coverage --diff`
against the latest frozen reading compares every card;
`tests/test_rules.py`, `tests/test_play_family.py` and `tests/test_turns_family.py` hold that the
engine never reads the old fields. Since PR 17 (engine v30) each permanent keeps its own state
(`simulation/permanent.py`), the engine's four roles - sacrifice outlet, recursive creature, drain,
draw engine - are read off the card's categories (`adapter.engine_roles`), and games are seeded per
block of 250 (`analysis.SEED_BLOCK`), so how a run is cut into chunks decides no game. Since PR 19
(engine v31) a trigger on casting the card itself happens once (no draw engine), and a creature
that connives as it enters draws, discards and grows on a nonland discard (`forge_merge.connives`).
Since engine v32 so does one that connives as it attacks or deals combat damage
(`forge_merge.combat_connives`), and a combat that draws a card has a second main phase.
Engine v33 plays Eldrazi Spawn and Scion made as a card enters, resolves or is cast
(`forge_merge.treasures`, a Treasure that adds {C}), mana from a trigger as a creature enters or at
the main phase, Priest of Forgotten Gods (an altar for two creatures that draws), and more mana
abilities a card gives: to your lands, to creatures of one type, to the enchanted creature, and two
of one colour on the enchanted land (`profiles._grant`).
Engine v34 searches onto the battlefield for more kinds of card (not legendary, any permanent, a
creature type, Neoform's mana value one more than what was sacrificed), as a creature enters and
as a {T} ability once a turn (`profiles._onto_battlefield`); a planeswalker's "+N: Add ..." each
turn from the turn after it arrives, and several creatures tapped at once for mana (Heritage
Druid); land searches on a Saga's second chapter, as a spell is cast, as a door unlocks and with
four lands or fewer; and cards drawn by a count, with as much life lost (`profiles._counted_draw`).
Engine v35 casts the commander as soon as it can be paid: before every spell without a priority
of its own, after only fast mana and a few staples (`agent.COMMANDER_PRIORITY`). It changes no
card's reading, only the order the agent casts in, so no profiles need deriving for it.
Engine v36 adds the stress test: the commander destroyed once right after it first comes down
(`Game.remove_commander`) and every creature destroyed before turn 5 (`Game.board_wipe`), each
played on a copy of the game (`analysis._copy`) in a run's first 2,000 games (`STRESS_BLOCKS`).
Every other number is as in v35; the frozen v36 files are v35's, checked equal by `--diff`.
Engine v37 reads the Star Trek cards it could not: a trigger's "add {R} or {G}" (Dal R'El), mana
by your commander's mana value (Command Chair, `mv:commander`) and by the creature types among
your creatures (Starfleet Academy, `creature_types`), a basic land to hand as a creature enters
and attacks (Captain Kirk, `COMBAT_SEARCH_TO_HAND`), and Quark's Treasure in every upkeep with
its "You can't sacrifice Treasure tokens" (`Game.locked_treasures`). A search onto the
battlefield at a cost the engine does not pay now says so. The v36 files were frozen again on
the catalogue of 22 October, which holds the Star Trek cards, before v37 was compared with them.
Engine v38 takes the free mulligan as Frank Karsten's mana tables do: the first seven is kept only
with 3 to 5 lands, or 2 lands and two accelerants (`Game.keeps_free_seven`); every later hand by
`Game.keepable` as before. It changes no card's reading. A typical precon now keeps its first
seven in about half of its games, where it kept it in four of five, and has a little more land
and mana in the early turns. `tests/test_engine_parity.py` puts the old rule back to hold the
rest of the engine to the original snapshot.

A round that changes `cards/profiles.py` needs the profiles derived again after its deploy
(`python manage.py ingest_scryfall --profiles`), and every round changes the engine's numbers, so
the precon pages are simulated again (`python manage.py precons --rerun --sweep`), both on the
worker node.

## Adding translations

```bash
# New strings and their six translations from one JSON file, checked like
# tests/test_i18n.py checks the catalogues, then compiled. The file format is
# in the script's docstring.
.venv/Scripts/python scripts/add_translations.py strings.json --dry-run
.venv/Scripts/python scripts/add_translations.py strings.json
```

Not `makemessages`: a local GNU xgettext rewraps thousands of catalogue lines. Render each new
string in every language before calling it done.

## The reference deck, and the odd ones

```bash
# Write the hand-annotated reference deck into the database.
.venv/Scripts/python manage.py seed_reference_deck

# And seven decks with shapes it deliberately does not have (development only).
.venv/Scripts/python manage.py seed_test_decks
```

The reference deck is the fixed point: real, hand-annotated card by card, and the thing
`adapter.deck_definition(deck) == chainer.DECK` is asserted against. It is also **one shape**,
and a tidy one — one colour, a commander, a sane land count, a human judgement on every card
that needs one. A whole class of bug cannot be seen from it.

The test decks in `decks/fixtures.py` are the missing shapes, and each one records in prose
which class of bug it exists to catch. Within an hour of the first one existing they had found
three: four of the engine's five basic land types unreachable from any stored deck, a coverage
score that could go negative, and — not a bug, but a property worth knowing — that a
forty-five land deck mulligans too, because the keep rule throws back a flooded hand just as
readily as an empty one. (Until engine v38 it mulliganed *more* than a twenty land deck; since
the free seven needs three lands, the twenty land deck takes that free mulligan more often.)

The engine lives in `simulation/` and **never imports Django**; the only module that sees
both worlds is `simulations/engine/adapter.py`. That separation is what lets the four
vendored engine test files stay byte-identical to their originals, which in turn is what
makes "all the old tests still pass" mean anything.

## Verification

```bash
.venv/Scripts/python -m pytest -m "not slow"    # fast loop
.venv/Scripts/python -m pytest                  # includes the statistical validation
.venv/Scripts/python -m pytest -n auto          # the same, one worker per core (14 at most)
.venv/Scripts/python -m ruff check .
.venv/Scripts/python -m djlint templates/ --lint
.venv/Scripts/python -m pip_audit -r requirements.txt   # production pins only
# pytest runs on goldfishlab.settings.test: development's settings plus a fast
# password hasher (PBKDF2 cost every create_user 0.7 s and the suite twice as long).
# In parallel each worker gets its own test database and its own Redis cache
# database, which caps a run at 14 workers. The fixture write modes
# (COVERAGE_WRITE, TRACE_WRITE, PARITY_WRITE) run serially, on their own file.

# Visual check against the running stack. Screenshots go to a scratch
# directory, never into the repository. Add --email/--password to include the
# deck screens, which need a session.
.venv/Scripts/python scripts/screenshots.py --out /tmp/shots
.venv/Scripts/python scripts/screenshots.py --out /tmp/shots \
    --email demo@goldfishlab.test --password "$GOLDFISH_DEMO_PASSWORD" 

# The two pictures on the home page are real pages of a guest trial. This one
# writes INTO static/img/ (720 x 540 WebP each); look at both before committing.
.venv/Scripts/python scripts/home_pictures.py path/to/a-deck.csv

# The link preview every page shares (1200 x 630 PNG), drawn from the logo and
# EB Garamond, and the home-screen icon (180 x 180 PNG). Writes INTO
# static/img/og-default.png and apple-touch-icon.png; look at both before committing.
.venv/Scripts/python scripts/og_image.py
```

Before a launch or a post that could bring a crowd, play one against the local stack (gunicorn
with two workers of four threads each, a short worker at concurrency 1, a long one at 2): it
counts the runs that finished, the guests turned away and how long both took. Never against
production.

```bash
.venv/Scripts/python scripts/loadtest.py --guests 40 --spread 10
```

After a change to `simulation/`, compare the engine's speed before and after with
`.venv/Scripts/python scripts/bench_engine.py` (best of five, microseconds per game), or against
a worktree of main with `--baseline` (medians of five interleaved runs; on a busy machine the
same engine varies by about 10 % from run to run).

`scripts/screenshots.py` fails on any non-200 response **or any browser console error**. That is
deliberate: during Phase 0 it caught two bugs that HTTP 200 checks and a green test suite both
missed — static files not being served at all, and the account pages not inheriting the site
layout.

### Design system

```bash
.venv/Scripts/python scripts/build_styleguide.py   # regenerate docs/STYLEGUIDE.html
```

`docs/STYLEGUIDE.html` is **generated** from `assets/css/input.css` and from the role pairings in
`tests/test_design_tokens.py`, so it cannot misreport a hex value or a contrast ratio. A test
fails if it goes stale. Rules live in `docs/DESIGN.html`, and decisions flow one way:
`docs/DESIGN.html` → `docs/STYLEGUIDE.html` → `input.css` → contrast test.

A PDF is produced on demand and **never committed**:

```bash
msedge --headless --print-to-pdf=styleguide.pdf docs/STYLEGUIDE.html
```

## Architecture

| Path | Responsibility |
|---|---|
| `simulation/` | **The engine. Pure Python; never imports Django.** |
| `goldfishlab/` | Settings (split base/dev/prod), URLs, Celery app |
| `core/` | Landing page and its ticker of what others are doing (`core/ticker.py`, cached a minute, never the viewer's own), `/styleguide/`, `/healthz/`, `/about/methodology/`, terms, privacy, design-token reader, the rate-limit address rule and the production log formatter |
| `accounts/` | Custom user identified by email, plus the data export and account deletion (`privacy.py`) and the one-time "privacy policy changed" page (`consent.py`) |
| `cards/` | The Scryfall catalogue, role tags, Forge's card scripts as blocks and the derived card profiles |
| `decks/` | Decks, the importer and the per-deck analysis screens |
| `simulations/` | Runs: the engine boundary, Celery tasks, reports, annotations |
| `combos/` | Commander Spellbook lookups, cached per deck. **No bulk mirror** — see `combos/spellbook.py` |
| `billing/` | Plans, subscriptions, usage records, quota enforcement |
| `sharing/` | Shared reports at `/r/<token>/`: the frozen deck snapshot, the owner's share and stop buttons, the reader count and the copy-as-text version |
| `guests/` | Trying it without an account: a temporary guest user per browser, its limits and fence, saving (claiming) and hourly expiry |
| `datapages/` | The data pages: Commander precons from MTGJSON, simulated by the site's own (system) account, the table and a page per precon, `manage.py precons` and the weekly refresh |
| `metrics/` | Daily usage counts with no user attached, the staff stats page at `/admin/stats/` and `manage.py stats`, and the "Compare two versions" fake door |
| `docs/DESIGN.html` | **Normative design rules** |
| `docs/STYLEGUIDE.html` | Binding rendered reference, standalone, print CSS included |
| `assets/css/input.css` | **Design-token source of truth** |
| `tests/` | Engine tests (vendored, byte-identical) + Django tests |

**The one architectural rule:** `simulation/` never imports Django, and the Django apps never
import `simulation` except through `simulations/engine/`. `adapter.py` there is the only module
in the codebase that imports both worlds; `runner.py` beside it imports the engine and no
Django, which is what lets the Celery tasks drive a simulation without widening the rule. That
boundary is what keeps the engine's vendored tests meaningful — they are byte-identical to their
originals. If one of them needs editing, the boundary has leaked: fix the boundary, not the test.

## Running a simulation

A run is a chord of chunks. Each chunk plays a few thousand games and returns a few kilobytes
of histograms, and one callback merges them — so memory is flat in the number of games, a lost
worker costs one chunk, and progress is real rather than estimated.

Two things are worth knowing before changing any of it:

- **Progress is written to the database, not read from the Celery result backend.** It survives
  worker restarts, shows up in the admin, and gives the run page something cheap to poll.
- **Cancellation is cooperative: a flag, and nothing else.** Revoking a chord's chunks makes
  the chord raise instead of calling its callback, which leaves the run at RUNNING for ever
  with the user's quota spent. The documented cost of doing it properly is one chunk of wasted
  work.

There are two queues and two workers. `sim_short` (runs up to 10,000 games) has a worker of its
own that never touches long work, because one 100,000-game run would otherwise sit in front of
every small one — and no quota system fixes that.

The progress bar is htmx polling an HTML fragment that carries its own trigger; when the run
finishes, the fragment comes back without it. The charts are server-rendered: divs with widths,
and inline SVG for the line charts (`simulations/charts.py` does the geometry), switched with
CSS-only chips. Every run also counts what the player had drawn by each turn - by category,
strategy, card type and mana value (`analysis.seen_groups`, Phase 9 E; strategies since phase
11); a run from before that says "run again" instead of drawing an empty chart, and one from
before the strategies simply has no "By strategy" chart.
The little hand-written JavaScript there is (`static/js/`: the import drop zone and the
self-submitting email confirmation) only improves pages that already work without it.

## The data pages

The precons belong to a system account (`User.is_system`): it cannot sign in, it is left out of
the counts on `/admin/stats/`, and its runs go on the long queue with no quota or summary
(`simulations.services.start_lab_run`). Each precon's report is frozen as a shared report is, so
its page shows exactly the list that was played; its `/r/` link sends to that page.

```bash
python manage.py precons                 # new precons and changed lists from MTGJSON
python manage.py precons --dry-run       # what would happen; changes nothing
python manage.py precons --rerun         # simulate every precon again (after an engine change)
python manage.py precons --source DIR    # MTGJSON's files from a directory instead of the web
python manage.py precons --sweep         # and the land sweep behind the article
python manage.py precons --from-text deck.txt --name "Deck Name" --set ABC --released 2026-11-13
```

The beat runs the first form on Tuesdays at 02:30, and then the land sweep for whatever is missing
or changed: the three precons the engine reads best, each at 33 to 40 lands, rebuilt by the rules
in `datapages/sweep.py` and stated on the article. A list with a card the catalogue does not know
yet (a set days old) is held and tried again; the admin shows what is held, and its "unpublish"
action takes a page down. `MTGJSON_URL` changes the source.

## Checking the numbers

The part of this application that is hardest to copy is not the simulation. It is that the
simulation says what it could not model, and lets you fix it.

Every card in a deck's grid opens **its own page**, showing it as the engine will actually play
it, with the source of every value: a Scryfall field, the community tagger, a regular
expression over English prose, a built-in default, something you said — or **nobody**, where the
engine simply applied its own rule. That last one is the point. "Enters tapped: no" looks like a
fact until it says a regular expression read it off the card text.

Three rules hold the layer together, and all three are about not inventing a judgement:

- **Blank means "no opinion", and removes the override.** Every boolean is a three-state choice,
  never a checkbox: a checkbox cannot say "nobody has said" and would quietly save "no" for
  every card it was never asked about.
- **The form is never pre-filled from the derived reading.** The derived reading sits *beside*
  it. Otherwise saving a page once would freeze a community tag into a human judgement, and the
  provenance panel would credit somebody with an opinion they never had.
- **A stored run is never re-read.** It is a record of what the engine saw at the time. When the
  annotations move on, the report says so and offers a re-run.
- **A deck says when it needs you.** Every deck carries a marker: red "3 cards need you" while
  the engine could not read a card its owner has not answered, green "Ready" once each has an
  answer - a corrected value, or "Looks right". The marker opens a review one card at a time
  (picture and card text beside the questions that card raises; Save and next, Looks right,
  Skip, Back). It never blocks a simulation. The count is stored on the deck and forgotten by
  anything that could change it: an import, a new commander, an answer saved or forgotten, a
  profile rebuild.
- **The deck page shows the deck, it does not describe it.** Simulate and Draw a hand come first
  (games and turns in a folded "Options"), then four tiles - lands, average mana value, bracket,
  legality - with the reasons behind a "Why?". The bars count every card type and the eight
  categories, with a faint band for a common template (never a verdict). The cards are a grid of
  pictures with filter chips and a search over name and text; the filters are a plain GET form,
  and htmx only swaps the grid (`simulations/deck_cards.py`). Types and categories are the ones
  the simulation's "What you drew" counts, so the page and the report cannot disagree.

Alongside it, the **"what this simulation does not model"** panel names the limitations that
more games will never fix — cards that need an opponent, mana sources nobody has pinned down,
community roles worth a second look — and links each one to the field that answers it. Those
detectors report; they never decide. One that quietly set a field because the card text
mentioned an opponent would be making your judgement for you and hiding it inside a number.

## Deployment

Production runs on Infomaniak's Jelastic Cloud in Switzerland: a web node, two Celery worker
nodes (long and short runs), PostgreSQL and Redis, with a Cloudflare Tunnel as the only way in -
no node is reachable from the internet directly. Every node runs a supported base system
(Debian 12 or Alpine 3); Jelastic refuses others as custom containers.

Work happens on `dev`; `checks.yml` runs lint, the dependency audit and the full test suite on
every push there and on every pull request into `main`, which only merges green and approved.
A merge to `main` runs the same checks again, builds the image, pushes it to GHCR tagged with the
commit, signs it, and redeploys through the Jelastic API - a deploy is always an immutable commit
tag, and a rollback is the same path pointed at an older one.

The operator's runbook, the production manifest and the restore procedure are kept outside this
repository on purpose.

## Feedback and security

Problems and ideas: the issue forms ("Report a problem" in the site's footer). A simulation that
looks wrong is the most useful report there is - the form asks for the engine version and seed
printed under the results, which reproduce the run exactly. Security problems never go in an
issue: see [SECURITY.md](SECURITY.md).

## Licence

Goldfish Lab is free software under the **GNU Affero General Public License v3.0** - see
[LICENSE](LICENSE). You may run, study, change and share it; if you run a changed copy as a
website, you must offer its users your source (`SOURCE_CODE_URL` points the footer at it). The
licence does not cover the name "Goldfish Lab".

Bundled third-party parts keep their own licences: EB Garamond (SIL Open Font License 1.1,
[static/fonts/OFL.txt](static/fonts/OFL.txt)), htmx (Zero-Clause BSD), Tailwind CSS (MIT, build
time only). Card data and images come from Scryfall and remain Wizards of the Coast's; Goldfish
Lab is unofficial Fan Content permitted under the Fan Content Policy. Combo data comes from
Commander Spellbook. The card scripts in `cards/data/` come from the
[Forge](https://github.com/Card-Forge/forge) project under the GNU General Public License v3.0
([licenses/GPL-3.0.txt](licenses/GPL-3.0.txt)); see [NOTICE](NOTICE).
