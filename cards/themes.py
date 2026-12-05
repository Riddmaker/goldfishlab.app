"""What a deck is built around: its themes (Themen-Doc, Paket 1, PR 1).

A theme is a plan many cards serve together - Theft, Aristocrats, Tokens -
not a card type or a category. Each theme here is a short list of **pieces**,
the jobs a card does in that plan (the Aristocrats' fodder, outlets and
payoffs), and each piece is a set of Scryfall Tagger tags, with the
mechanics our own blocks read (`DerivedProfile.mechanics`) and type-line
words beside them where a tag is missing or too narrow.

Rules, not a model (decided 2026-11-03, the Themen-Doc "Entscheidungen"):
every theme found can say which cards made it and why, and the same list
gives the same answer. Nothing here imports the database: `detect` takes
plain `ThemeCard`s, so the worked examples and the fixture decks test it
directly (`decks.themes` builds them from a deck).

How a theme is weighed:

* a card counts once per piece and copy, and twice when it is in the
  command zone - a commander is drawn every game;
* basic lands count for nothing;
* each piece has a **need**, the cards a deck built around the theme runs
  of it. A piece is full at its need; the theme's **fill** is the mean over
  its pieces, the **core** piece weighing double;
* a theme is only found when its core piece holds at least `CORE_MIN`
  cards: three lifegain cards and no payoff are no lifegain deck, and
  every deck gains some life;
* the fill gives the level: `STRONG`, `MEDIUM` or `HINT` (shown as words,
  never as the number; the number is for "Advanced"). A theme with an
  empty piece is a `HINT` at most: payoffs with nothing to pay off are a
  leaning, not a plan;
* an **optional** piece (B-25) only draws lines: it is no part of the fill,
  the level, the parts shown or an engine. Removal that kills feeds a
  reanimator of every graveyard, yet a Reanimator deck with little removal
  is no weaker a plan.

A piece names what a card does and, with `requires`, how: removal that puts
a creature into a graveyard, not removal that exiles it. Its tags roll up,
so a broad tag takes in every narrower one; where a narrower one is another
job (`repeatable-token-generator` takes in Clues and Treasure), the piece
names the narrow tags instead.

The tags are matched by slug. A slug Scryfall renames stops matching
silently, so `tests/test_themes.py` checks every slug of the catalogue
against the committed tag fixture, and `manage.py themes_report` names any
slug a live catalogue no longer has.

Blink is not a theme yet: the tags have `flicker`, but nothing for the
cards that want to be flickered, so a Blink deck could not be told from a
deck with two flicker spells.
"""

import re
from dataclasses import dataclass, field

from django.utils.translation import gettext_noop

from cards.categories import REPEATS

STRONG = "strong"
MEDIUM = "medium"
HINT = "hint"

#: The fill each level starts at. Calibrated on the 41 decks of
#: `tests/fixtures/trace_decks.json`; `tests/test_themes.py` holds five of
#: them to what their precons are built around.
LEVELS = ((STRONG, 0.75), (MEDIUM, 0.5), (HINT, 0.4))

#: Cards a theme's core piece needs before the theme is found at all.
CORE_MIN = 4

#: A creature type the deck must hold this many of to be typal.
TYPAL_MEMBERS_MIN = 10


@dataclass(frozen=True)
class Piece:
    """One job in a theme, and how a card is known to do it.

    ``tags`` match a card's tags with the tag tree rolled up (a card tagged
    `theft-cast` also matches `theft`); ``direct`` match only tags the card
    wears itself - `death-trigger` rolled up would take in every card that
    triggers on its *own* death, which is fodder, not a payoff.
    """

    key: str
    label: str
    need: int
    tags: frozenset[str] = frozenset()
    direct: frozenset[str] = frozenset()
    mechanics: frozenset[str] = frozenset()
    #: Words of the type line, matched whole: "Equipment", "Aura".
    types: frozenset[str] = frozenset()
    #: What a card of this piece does, as a clause with ``%(card)s``: the
    #: sentences of a pair and of an engine are made of these (PR 3).
    does: str = ""
    #: When set, a card must also wear one of these tags (rolled up): how it
    #: does the job, beside what it does it to ("removal-creature" that
    #: destroys, not one that exiles).
    requires: frozenset[str] = frozenset()
    #: Draws lines only (B-25): an optional piece is no part of the theme's
    #: fill, level or engine. Removal feeds a reanimator of every graveyard,
    #: but a Reanimator deck with little removal is no weaker a plan.
    optional: bool = False

    def holds(self, card: "ThemeCard") -> bool:
        if self.requires and not self.requires & card.tags:
            return False
        return bool(self.tags & card.tags or self.direct & card.direct
                    or self.mechanics & card.mechanics or self.types & card.types)


@dataclass(frozen=True)
class Theme:
    key: str
    label: str
    #: What the theme is, in one sentence, for the page (PR 2).
    info: str
    #: The core piece first.
    pieces: tuple[Piece, ...]
    #: Which piece serves which, as (first, second, weight), in the order a
    #: sentence says them: "Viscera Seer sacrifices, Blood Artist pays off".
    #: The pairs of a deck are read from these, and an engine says its
    #: pieces in the order they first appear here (PR 3).
    rules: tuple[tuple[str, str, float], ...] = ()

    @property
    def core(self) -> Piece:
        return self.pieces[0]

    @property
    def counted(self) -> tuple[Piece, ...]:
        """The pieces that make the theme: every one but the optional."""
        return tuple(piece for piece in self.pieces if not piece.optional)

    def piece(self, key: str) -> Piece:
        return next(piece for piece in self.pieces if piece.key == key)

    @property
    def flow(self) -> tuple[Piece, ...]:
        """The pieces in the order the rules say them."""
        keys = dict.fromkeys(key for first, second, _weight in self.rules
                             for key in (first, second))
        return tuple(self.piece(key) for key in keys)


def _p(key, label, need, *, tags=(), direct=(), mechanics=(), types=(), does="", requires=(),
       optional=False) -> Piece:
    return Piece(key, label, need, frozenset(tags), frozenset(direct), frozenset(mechanics),
                 frozenset(types), does, frozenset(requires), optional)


# --- the pieces many themes share -------------------------------------------------

#: Token tags that make creatures. `repeatable-token-generator` rolls up
#: Clues, Treasures and Food too, which no anthem grows and no death
#: trigger counts (B-25); our own `tokens` mechanic is creature tokens only.
_CREATURE_TOKENS = ("repeatable-creature-tokens", "young-pyromancer-ability")

#: Removal that puts an opponent's creature into a graveyard: destroyed,
#: burnt, shrunk, sacrificed or fought, not exiled, bounced or tucked (B-25).
_KILL = _p("kill", gettext_noop("Puts opponents' creatures into the graveyard"), 0,
           tags=("removal-creature", "sweeper"),
           requires=("removal-destroy", "removal-burn", "removal-toughness",
                     "removal-sacrifice", "removal-fight"),
           does=gettext_noop("%(card)s puts their creatures into the graveyard"),
           optional=True)
#: A card that takes back from every graveyard, or an opponent's.
_GRAVE_THIEF = _p("grave_thief", gettext_noop("Brings back creatures from any graveyard"), 0,
                  tags=("reanimate-from-any", "reanimate-from-opponent"),
                  does=gettext_noop("%(card)s brings them back for you"), optional=True)

_SAC_OUTLET = _p("outlet", gettext_noop("Sacrifice outlet"), 3,
                 tags=("repeatable-sacrifice-outlet", "free-sacrifice-outlet"),
                 mechanics=("sac_outlet",), does=gettext_noop("%(card)s sacrifices"))

THEMES: tuple[Theme, ...] = (
    Theme("theft", gettext_noop("Theft"),
          gettext_noop("Takes what opponents own - their creatures, their spells, the top of "
                       "their library - and plays it for you."),
          (_p("thief", gettext_noop("Takes control or casts their cards"), 8,
              tags=("theft", "threaten"), mechanics=("steal",),
              does=gettext_noop("%(card)s takes what an opponent owns")),
           _p("outlet", gettext_noop("Sacrifices what it took"), 2,
              tags=("sacrifice-outlet",), mechanics=("sac_outlet",),
              does=gettext_noop("%(card)s sacrifices what was taken")),
           _KILL, _GRAVE_THIEF),
          rules=(("thief", "outlet", 1.0), ("kill", "grave_thief", 0.7))),
    Theme("aristocrats", gettext_noop("Aristocrats"),
          gettext_noop("Sacrifices its own creatures on purpose, and is paid each time one "
                       "dies."),
          (_p("payoff", gettext_noop("Pays off when a creature dies"), 6,
              direct=("death-trigger", "your-sacrifice-matters", "sacrifice-matters"),
              mechanics=("death_trigger",),
              does=gettext_noop("%(card)s pays off each death")),
           _SAC_OUTLET,
           _p("fodder", gettext_noop("Makes bodies to sacrifice"), 6,
              tags=(*_CREATURE_TOKENS, "death-trigger-self", "recursion-self"),
              mechanics=("tokens",),
              does=gettext_noop("%(card)s gives you bodies to sacrifice"))),
          rules=(("outlet", "payoff", 1.0), ("fodder", "payoff", 0.7))),
    Theme("tokens", gettext_noop("Tokens"),
          gettext_noop("Fills the table with creature tokens and makes them count."),
          (_p("maker", gettext_noop("Makes creature tokens"), 10,
              tags=_CREATURE_TOKENS, mechanics=("tokens",),
              does=gettext_noop("%(card)s makes tokens")),
           _p("payoff", gettext_noop("Gets better with many tokens"), 5,
              tags=("synergy-token", "token-doubler", "token-increaser", "anthem",
                    "keyword-anthem"),
              does=gettext_noop("%(card)s makes them count")),
           # A doubler doubles every token, Clues and Treasure too.
           _p("other_maker", gettext_noop("Makes other tokens again and again"), 0,
              tags=("repeatable-token-generator",),
              does=gettext_noop("%(card)s makes tokens"), optional=True),
           _p("doubler", gettext_noop("Doubles tokens"), 0,
              tags=("token-doubler", "token-increaser"),
              does=gettext_noop("%(card)s makes them count"), optional=True)),
          rules=(("maker", "payoff", 1.0), ("other_maker", "doubler", 1.0))),
    Theme("reanimator", gettext_noop("Reanimator"),
          gettext_noop("Puts big creatures into its graveyard on purpose, then brings them "
                       "back cheaply."),
          (_p("reanimate", gettext_noop("Brings creatures back from a graveyard"), 6,
              tags=("reanimate", "mass-reanimation"), mechanics=("reanimate",),
              does=gettext_noop("%(card)s brings them back")),
           _p("fill", gettext_noop("Fills the graveyard"), 5,
              tags=("mill-self", "discard-outlet", "tutor-to-graveyard", "graveyard-fuel"),
              mechanics=("discard",),
              does=gettext_noop("%(card)s fills the graveyard")),
           _KILL, _GRAVE_THIEF),
          rules=(("fill", "reanimate", 1.0), ("kill", "grave_thief", 0.7))),
    Theme("graveyard", gettext_noop("Graveyard"),
          gettext_noop("Uses its graveyard as a second hand: casts, activates and counts "
                       "what is in it."),
          (_p("payoff", gettext_noop("Plays from or counts the graveyard"), 6,
              tags=("castable-from-graveyard", "activate-from-graveyard",
                    "cards-in-graveyard-matter", "gives-castable-from-graveyard",
                    "leaves-graveyard-trigger", "synergy-graveyard-cast"),
              does=gettext_noop("%(card)s plays from the graveyard")),
           _p("fill", gettext_noop("Fills the graveyard"), 5,
              tags=("mill-self", "discard-outlet", "graveyard-fuel"),
              does=gettext_noop("%(card)s fills the graveyard"))),
          rules=(("fill", "payoff", 1.0),)),
    Theme("spellslinger", gettext_noop("Spellslinger"),
          gettext_noop("Casts many instants and sorceries, and is rewarded for each one."),
          (_p("payoff", gettext_noop("Rewards casting spells"), 6,
              tags=("synergy-instant", "synergy-sorcery", "synergy-noncreature", "magecraft",
                    "copy-spell", "storm-count-matters", "second-spell-matters"),
              does=gettext_noop("%(card)s rewards each spell")),
           _p("spells", gettext_noop("Instants and sorceries"), 25,
              types=("Instant", "Sorcery"),
              does=gettext_noop("%(card)s is a spell to cast"))),
          rules=(("spells", "payoff", 1.0),)),
    Theme("counters", gettext_noop("+1/+1 counters"),
          gettext_noop("Puts +1/+1 counters on its creatures and grows them turn after turn."),
          (_p("payoff", gettext_noop("Cares about counters or doubles them"), 5,
              tags=("pp-counters-matter", "counter-doubler", "counter-increaser",
                    "repeatable-proliferate"),
              does=gettext_noop("%(card)s rewards the counters")),
           _p("source", gettext_noop("Puts +1/+1 counters"), 10,
              tags=("repeatable-pp-counters", "gives-pp-counters", "gives-pp-counters-to-all"),
              does=gettext_noop("%(card)s puts +1/+1 counters"))),
          rules=(("source", "payoff", 1.0),)),
    Theme("landfall", gettext_noop("Landfall"),
          gettext_noop("Plays extra lands and is paid every time one enters."),
          (_p("payoff", gettext_noop("Pays off when a land enters"), 5,
              tags=("landfall",),
              does=gettext_noop("%(card)s pays off each land")),
           _p("extra", gettext_noop("Puts extra lands into play"), 5,
              tags=("extra-land", "multi-land-ramp"),
              does=gettext_noop("%(card)s puts extra lands into play"))),
          rules=(("extra", "payoff", 1.0),)),
    Theme("voltron", gettext_noop("Voltron"),
          gettext_noop("Dresses up one creature - usually the commander - with Equipment and "
                       "Auras, and wins through commander damage."),
          (_p("gear", gettext_noop("Equipment and Auras for your own creatures"), 10,
              types=("Equipment", "Aura"),
              does=gettext_noop("%(card)s dresses a creature up")),
           _p("payoff", gettext_noop("Gets better when equipped or enchanted"), 3,
              tags=("synergy-equipment", "synergy-aura", "auto-equip",
                    "alternate-equip-cost"),
              does=gettext_noop("%(card)s grows when dressed up")),
           _p("protect", gettext_noop("Keeps that creature safe"), 5,
              tags=("protects-creature", "protects-all", "gives-hexproof", "gives-indestructible",
                    "gives-protection", "gives-ward", "gives-shroud"),
              does=gettext_noop("%(card)s keeps it safe"))),
          rules=(("gear", "payoff", 1.0), ("protect", "payoff", 0.5))),
    Theme("lifegain", gettext_noop("Lifegain"),
          gettext_noop("Gains life again and again, and turns each gain into something."),
          (_p("payoff", gettext_noop("Pays off when you gain life"), 5,
              tags=("lifegain-matters", "lifegain-increaser", "lifegain-to-damage"),
              does=gettext_noop("%(card)s pays off each gain")),
           _p("source", gettext_noop("Gains life again and again"), 10,
              tags=("repeatable-lifegain", "gives-lifelink"), mechanics=("lifegain",),
              does=gettext_noop("%(card)s gains life"))),
          rules=(("source", "payoff", 1.0),)),
    Theme("artifacts", gettext_noop("Artifacts"),
          gettext_noop("Runs many artifacts and counts them."),
          (_p("payoff", gettext_noop("Counts or rewards artifacts"), 6,
              tags=("synergy-artifact", "artifact-count-matters", "affinity-for-artifacts",
                    "artifactfall"),
              does=gettext_noop("%(card)s rewards the artifacts")),
           _p("artifacts", gettext_noop("Artifacts"), 25, types=("Artifact",),
              does=gettext_noop("%(card)s is one more artifact"))),
          rules=(("artifacts", "payoff", 1.0),)),
    Theme("enchantments", gettext_noop("Enchantments"),
          gettext_noop("Runs many enchantments and draws or grows from each one."),
          (_p("payoff", gettext_noop("Counts or rewards enchantments"), 5,
              tags=("synergy-enchantment", "synergy-aura"),
              # `synergy-saga` rolls up `synergy-historic`: legends and artifacts.
              direct=("synergy-saga",),
              does=gettext_noop("%(card)s rewards the enchantments")),
           _p("enchantments", gettext_noop("Enchantments"), 20, types=("Enchantment",),
              does=gettext_noop("%(card)s is one more enchantment"))),
          rules=(("enchantments", "payoff", 1.0),)),
    Theme("treasure", gettext_noop("Treasure"),
          gettext_noop("Makes Treasure tokens again and again, and spends or sacrifices them "
                       "for more."),
          (_p("maker", gettext_noop("Makes Treasure again and again"), 6,
              tags=("repeatable-treasures",), mechanics=("treasure",),
              does=gettext_noop("%(card)s makes Treasure")),
           _p("payoff", gettext_noop("Rewards Treasure or artifacts leaving"), 3,
              tags=("synergy-treasure", "sacrifice-outlet-artifact"),
              does=gettext_noop("%(card)s rewards the Treasure"))),
          rules=(("maker", "payoff", 1.0),)),
)

BY_KEY = {theme.key: theme for theme in THEMES}

#: The typal theme is built per creature type, so it is no entry of `THEMES`.
TYPAL = "typal"
TYPAL_LABEL = gettext_noop("Typal")
TYPAL_INFO = gettext_noop("Runs many creatures of one type, and cards that reward that type.")
TYPAL_MEMBERS = gettext_noop("Creatures of the type")
TYPAL_PAYOFF = gettext_noop("Rewards that type")
#: Typal payoffs need this many; the members need `TYPAL_MEMBERS_FULL`.
TYPAL_PAYOFF_NEED = 6
TYPAL_MEMBERS_FULL = 20

#: Every slug the catalogue matches on, for the slug check.
SLUGS = frozenset(
    slug for theme in THEMES for piece in theme.pieces
    for slug in piece.tags | piece.direct | piece.requires)


# --- the input --------------------------------------------------------------------

_SUBTYPES = re.compile(r"—\s*(.+)$")


@dataclass(frozen=True)
class ThemeCard:
    """One card of a deck as the themes read it."""

    name: str
    type_line: str = ""
    #: Tag slugs with the tree rolled up (`OracleCardTag`, every row).
    tags: frozenset[str] = frozenset()
    #: Only the tags the card wears itself (`OracleCardTag.is_direct`).
    direct: frozenset[str] = frozenset()
    mechanics: frozenset[str] = frozenset()
    quantity: int = 1
    commander: bool = False
    #: Changeling: every creature type at once.
    every_type: bool = False
    #: Does something again and again: an ability that can be activated or
    #: waits for an event (`repeats`). An engine needs one such card (PR 3).
    repeats: bool = False
    #: The `OracleCard` it is, the key a lock-in is stored by (PR 4).
    oracle_id: str = ""
    types: frozenset[str] = field(init=False)

    def __post_init__(self):
        front = self.type_line.split(" // ")[0]
        object.__setattr__(self, "types", frozenset(front.replace("—", " ").split()))

    @property
    def weight(self) -> int:
        """How often it counts: per copy (Relentless Rats), twice in the command
        zone, never as a basic land."""
        if "Basic" in self.types and "Land" in self.types:
            return 0
        return 2 if self.commander else self.quantity

    @property
    def creature_types(self) -> frozenset[str]:
        front = self.type_line.split(" // ")[0]
        if "Creature" not in front:
            return frozenset()
        match = _SUBTYPES.search(front)
        return frozenset(match.group(1).split()) if match else frozenset()


def repeats(tempo, tags) -> bool:
    """Whether a card works again and again: one of its abilities is
    repeatable or fires on an event (`DerivedProfile.tempo`, the rates of
    `cards.categories.REPEATS`), or Tagger says so (`repeatable-...`) for a
    card our blocks do not read."""
    return (any((entry or {}).get("rate") in REPEATS for entry in (tempo or {}).values())
            or any(tag.startswith("repeatable-") for tag in tags))


# --- the output -------------------------------------------------------------------


@dataclass(frozen=True)
class Part:
    """One piece of a found theme: how many cards hold it, and which."""

    key: str
    label: str
    count: int
    need: int
    cards: tuple[str, ...]
    #: The role the piece is, when one of our mechanics names it
    #: ("sac_outlet"): its symbol on the deck page (deck page v2, PR C).
    role: str = ""


@dataclass(frozen=True)
class Found:
    theme: str
    label: str
    info: str
    level: str
    fill: float
    parts: tuple[Part, ...]
    #: The creature type of a typal theme ("Angel"); empty for the others.
    subject: str = ""

    @property
    def cards(self) -> tuple[str, ...]:
        """Every card behind the theme once, in the order of its pieces."""
        return tuple(dict.fromkeys(name for part in self.parts for name in part.cards))


# --- detection --------------------------------------------------------------------


def _level(fill: float) -> str:
    return next((level for level, start in LEVELS if fill >= start), "")


def _capped(level: str, parts: list[Part]) -> str:
    """At most a hint while one of the pieces holds no card."""
    if level and any(part.count == 0 for part in parts):
        return HINT
    return level


def _fill(parts: list[Part]) -> float:
    """The mean fill of the pieces, the core (the first) weighing double."""
    shares = [min(part.count / part.need, 1.0) for part in parts]
    return (2 * shares[0] + sum(shares[1:])) / (len(shares) + 1)


def _part(key: str, label: str, need: int, cards: list[ThemeCard], role: str = "") -> Part:
    return Part(key, label, sum(card.weight for card in cards), need,
                tuple(sorted({card.name for card in cards})), role)


def _theme(theme: Theme, cards: list[ThemeCard]) -> Found | None:
    parts = [_part(piece.key, piece.label, piece.need,
                   [card for card in cards if card.weight and piece.holds(card)],
                   min(piece.mechanics, default=""))
             for piece in theme.counted]
    if parts[0].count < CORE_MIN:
        return None
    fill = _fill(parts)
    level = _capped(_level(fill), parts)
    if not level:
        return None
    return Found(theme.key, theme.label, theme.info, level, round(fill, 3), tuple(parts))


def _typal(cards: list[ThemeCard]) -> Found | None:
    """The creature type most of the deck shares, when it is a plan.

    A payoff is a card tagged for that type (`typal-angel`), or for a type
    its controller chooses (`typal-choose`): Kindred Discovery serves any
    tribe. Changelings are members of every type.
    """
    counted: dict[str, list[ThemeCard]] = {}
    for card in cards:
        if card.weight:
            for kind in card.creature_types:
                counted.setdefault(kind, []).append(card)
    if not counted:
        return None
    kind = max(sorted(counted), key=lambda name: sum(card.weight for card in counted[name]))
    changelings = [card for card in cards if card.weight and card.every_type
                   and card not in counted[kind]]
    members = _part("members", TYPAL_MEMBERS, TYPAL_MEMBERS_FULL, counted[kind] + changelings)
    if members.count < TYPAL_MEMBERS_MIN:
        return None
    wanted = {f"typal-{kind.lower()}", "typal-choose"}
    payoff = _part("payoff", TYPAL_PAYOFF, TYPAL_PAYOFF_NEED,
                   [card for card in cards if card.weight and wanted & card.tags])
    if payoff.count < CORE_MIN:
        return None
    parts = [payoff, members]
    fill = _fill(parts)
    level = _level(fill)
    if not level:
        return None
    return Found(TYPAL, TYPAL_LABEL, TYPAL_INFO, level, round(fill, 3), tuple(parts),
                 subject=kind)


def detect(cards) -> list[Found]:
    """Every theme the deck is built around, the strongest first.

    An empty list is an answer: plenty of good decks are "good stuff" with
    no single plan.
    """
    cards = list(cards)
    found = [result for theme in THEMES if (result := _theme(theme, cards))]
    if typal := _typal(cards):
        found.append(typal)
    return sorted(found, key=lambda result: (-result.fill, result.theme))
