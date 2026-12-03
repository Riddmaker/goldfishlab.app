"""Core views: landing page, styleguide and health check."""

import logging
from dataclasses import dataclass
from datetime import date

from django.conf import settings
from django.db import connection
from django.http import Http404, JsonResponse
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from django.views.generic import TemplateView

from core import seo, shop, ticker
from core.tokens import color_families
from decks.analysis import KARSTEN_MAX, KARSTEN_MIN
from decks.forms import ImportForm
from goldfishlab import celery_app
from simulation import karsten
from simulations.provenance import SOURCES

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Feature:
    """One tile on the home page (B-13): what a deck page does, in a line."""

    icon: str
    title: str
    line: str
    #: Where "How this works" explains it (an id on the methodology page).
    anchor: str


#: Everything a deck page does beyond the two big tiles, in its order there.
#: A new deck-page function gets its tile here once it is live.
FEATURES = (
    Feature("new-hand", _("Keep or mulligan?"),
            _("Ten hands from your deck: keep or send back, then see the odds."), "mulligan"),
    Feature("tutor", _("Hand tutor"), _("Which plan does this hand have?"), "tutor"),
    Feature("deck", _("Deck in hand"),
            _("Shuffle, cut, deal piles and draw: your deck as on a table."), "in-hand"),
    Feature("combo", _("Combos"),
            _("The combos in your deck, and how often they come together."), "combos"),
    Feature("engine", _("Strategies"),
            _("What your deck is built around, and the cards that would feed it."), "strategies"),
    Feature("bracket", _("Bracket"),
            _("How fast the deck is, against the Commander Brackets."), "report-brackets"),
    Feature("version", _("Versions"),
            _("Take cards out, put cards in: the list before stays as version 1, with its runs."),
            "versions"),
)


class HomeView(TemplateView):
    """Landing page."""

    template_name = "core/home.html"

    def get_context_data(self, **kwargs):
        # The import form near the top, for everyone but a guest (see home.html).
        return {**super().get_context_data(**kwargs),
                "ticker": ticker.lines_for(self.request.user),
                "form": ImportForm(),
                "features": FEATURES,
                "shop_open": shop.is_open(self.request.user)}


class TickerView(HomeView):
    """The ticker's lines alone, for the home page to ask for every 30 s."""

    template_name = "core/_ticker_lines.html"


class RobotsView(TemplateView):
    """/robots.txt (P3): every crawler welcome, AI crawlers included.

    Only what is never worth fetching is blocked. Private pages are left open
    on purpose: they say `noindex`, and a crawler that is blocked from a page
    never reads that, so a blocked page linked from elsewhere can still turn up
    in results as a bare address.
    """

    template_name = "robots.txt"
    content_type = "text/plain; charset=utf-8"

    def get_context_data(self, **kwargs):
        return {**super().get_context_data(**kwargs),
                "sitemap_url": seo.absolute(self.request, reverse("sitemap"))}


class StyleguideView(TemplateView):
    """Live rendering of every design token and component.

    Kept as a real page rather than a static document so a token change is
    visible immediately and so tests/test_design_tokens.py has something to
    check against. A development tool: production answers 404.
    """

    template_name = "core/styleguide.html"

    def dispatch(self, request, *args, **kwargs):
        if not settings.DEBUG:
            raise Http404
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # Read the tokens fresh in DEBUG so editing input.css shows up on
        # reload without restarting the server.
        context["families"] = color_families(use_cache=not settings.DEBUG)
        return context


class MethodologyView(TemplateView):
    """What is simulated, what is not, and how the claims were checked.

    Kept as a first-class page rather than a paragraph in the footer because it
    is the one thing a competitor selling a single "power level" number cannot
    write: every honest sentence on it costs them their product. It is also the
    page that makes the coverage score comprehensible to somebody who has not
    read six phase documents.
    """

    template_name = "core/methodology.html"

    def get_context_data(self, **kwargs):
        # Where a card's value can come from - the old card list's preamble,
        # read off the same table the card pages label their rows with.
        # The land band the deck page draws, from the constant it judges by.
        # P16: Karsten's coloured-source table beside the engine's, which
        # tests/test_karsten.py keeps true.
        karsten_rows = [{"cost": cost, "karsten": karsten.PUBLISHED[cost],
                         "engine": karsten.REQUIRED[cost],
                         "more": karsten.REQUIRED[cost] - karsten.PUBLISHED[cost]}
                        for cost in karsten.PUBLISHED]
        return {**super().get_context_data(**kwargs), "sources": SOURCES,
                "karsten_min": KARSTEN_MIN, "karsten_max": KARSTEN_MAX,
                "karsten_rows": karsten_rows, "karsten_source": karsten.SOURCE,
                "karsten_same": sum(1 for row in karsten_rows if not row["more"]),
                "karsten_costs": len(karsten_rows)}


class TermsView(TemplateView):
    """Terms of service."""

    template_name = "core/terms.html"
    # A date, not text: each language writes it its own way (phase 12 I).
    # 2026-10-06: shared reports (P4) are published at their owner's choice.
    # 2026-10-08: plans paid monthly or yearly (P5).
    extra_context = {"updated": date(2026, 10, 8)}


class PrivacyView(TemplateView):
    """Privacy policy: what is stored, why, for how long, and how to end it."""

    template_name = "core/privacy.html"
    # 2026-10-06: shared reports (P4); usage counts (P2).
    # 2026-10-07: data pages opened are counted too (P11).
    # 2026-10-08: sponsors and shop links, Discord, Ko-fi, the EU
    # representative (D2, C1, M3, M4); accounts.consent.CONSENT_VERSION.
    # Also 2026-10-08: the changelog mail, opt-in (C7) - not a change anybody
    # must agree to again: nothing changes for whoever does not switch it on.
    # 2026-10-21: feedback on a deck summary, kept with its case - opt-in too,
    # so no new consent either.
    # 2026-11-08: the answers in Keep or mulligan? (Paket 5, PR 25) - stored
    # only for whoever plays it, so no new consent either (owner, E4).
    # Also 2026-11-08: the weekly news mail (PR 22), opt-in like the
    # changelog's - no new consent.
    # 2026-11-25: "Ask the AI" about a card (B-22) and a deck from photos
    # (B-14) - the photos only with their own consent, asked on the upload,
    # so no new consent for the policy either.
    # 2026-12-03: Mistral keeps nothing after the answer (zero data retention,
    # approved for our API organisation) - stricter than before, no new consent.
    extra_context = {"updated": date(2026, 12, 3)}


class ShopView(TemplateView):
    """The card shop (B-16): a small point-and-click game, played in the
    browser (static/js/shop.js) from the rooms in `core.shop`. Nothing is
    sent back; what is carried lives in the tab's sessionStorage."""

    template_name = "core/shop.html"

    def dispatch(self, request, *args, **kwargs):
        if not shop.is_open(request.user):
            raise Http404
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        return super().get_context_data(**kwargs, game=shop.game(), shop_name=shop.SHOP_NAME)


class ResourcesView(TemplateView):
    """Videos and sites worth knowing about Commander (Themen-Doc, Ressourcen).

    Static: the list is `core.resources`. Every link leaves the site, so each
    opens without a referrer and without a handle on this page.
    """

    template_name = "core/resources.html"

    def get_context_data(self, **kwargs):
        from core import resources

        return {**super().get_context_data(**kwargs),
                "videos": resources.VIDEOS, "links": resources.LINKS}


class ImprintView(TemplateView):
    """Legal notice: who runs this, as the Swiss UWG Art. 3 para. 1 lit. s asks."""

    template_name = "core/imprint.html"


def healthz(request):
    """Liveness and readiness probe.

    Checks the two dependencies that actually fail in production: the
    database (its node restarts on every redeploy) and Redis. Unauthenticated
    by design so Jelastic and uptime monitors can reach it.
    """
    checks = {}
    healthy = True

    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        checks["database"] = "ok"
    except Exception as exc:  # noqa: BLE001 - a probe must never raise
        logger.warning("healthz: database check failed: %s", exc)
        checks["database"] = "error"
        healthy = False

    try:
        celery_app.broker_connection().ensure_connection(max_retries=0, timeout=2)
        checks["redis"] = "ok"
    except Exception as exc:  # noqa: BLE001
        logger.warning("healthz: redis check failed: %s", exc)
        checks["redis"] = "error"
        healthy = False

    return JsonResponse(
        {"status": "ok" if healthy else "degraded", "checks": checks},
        status=200 if healthy else 503,
    )
