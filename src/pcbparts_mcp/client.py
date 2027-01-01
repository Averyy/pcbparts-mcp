"""JLCPCB API client for searching electronic components."""

import asyncio
import contextlib
import contextvars
import heapq
import logging
import math
import re
import sqlite3
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Literal
from urllib.parse import parse_qs, quote, urlparse

import wafer
from wafer import (
    ChallengeDetected,
    ConnectionFailed,
    EmptyResponse,
    RateLimited,
    WaferError,
    WaferHTTPError,
    WaferTimeout,
)

from .datasheet_links import is_jlcpcb_file, item_maker_datasheet, jlcpcb_file_link, listed_link
from .text import without_surrogates
from .config import (
    JLCPCB_SEARCH_URL,
    JLCPCB_DETAIL_URL,
    LCSC_PRODUCT_URL,
    LCSC_REQUEST_TIMEOUT,
    LCSC_ATTEMPT_TIMEOUT,
    LCSC_RATE_LIMIT,
    EASYEDA_COMPONENT_URL,
    EASYEDA_SYMBOL_URL,
    EASYEDA_CACHE_TTL,
    EASYEDA_FOOTPRINT_CACHE_TTL,
    EASYEDA_ERROR_CACHE_TTL,
    EASYEDA_REQUEST_TIMEOUT,
    EASYEDA_ATTEMPT_TIMEOUT,
    EASYEDA_CACHE_MAX_SIZE,
    EASYEDA_CONCURRENT_LIMIT,
    EASYEDA_RATE_LIMIT,
    EASYEDA_RATE_JITTER,
    EASYEDA_PRODUCTS_BUDGET,
    EASYEDA_PRODUCTS_WINDOW,
    EASYEDA_NOT_FOUND_TTL,
    EASYEDA_SEED_NOT_FOUND_TTL,
    EASYEDA_RECHECK_INTERVAL,
    EASYEDA_COOLDOWN_BASE,
    EASYEDA_COOLDOWN_MAX,
    EASYEDA_MAX_FOOTPRINT_CHECKS,
    EASYEDA_LAND_MAX_CHECKS,
    EASYEDA_LAND_BUDGET,
    EASYEDA_LAND_WINDOW,
    EASYEDA_PADS_CACHE_MAX_SIZE,
    JLCPCB_CONCURRENT_LIMIT,
    JLCPCB_RATE_LIMIT,
    JLCPCB_RATE_JITTER,
    JLCPCB_MAX_ROTATIONS,
    MAX_RETRIES,
    REQUEST_TIMEOUT,
    JLCPCB_ATTEMPT_TIMEOUT,
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    DEFAULT_MIN_STOCK,
    MAX_ALTERNATIVES,
    MAX_ORDER_QUANTITY,
    PART_CACHE_TTL,
    PART_CACHE_MAX_SIZE,
)
from . import stats
from .catalog_evidence import annotate_catalog, catalog_gap_note
from .cache import Cooldown, SlidingWindowBudget
from .shielded import Shielded
from .subcategory_aliases import SUBCATEGORY_ALIASES, resolve_subcategory_name as _resolve_subcategory_name
from .db_worker import COMPONENT_POOL, LOOKUP_POOL, run_db
from .easyeda_store import EasyEDAStore, FootprintAnswer, answer_problem, pick_answer
from .land import CONNECTOR_LAND_HINT, LAND_NOTE, compare_land, first_pad, land_rank
from .pinout import parse_easyeda_footprint
from .mounting import detect_mounting_type, english_package
from .search.resolvers import resolve_manufacturer
from .search.result import pcba_type_from_item
from .rf_coverage import COVERAGE_ORDER, RF_BAND_SUBCATEGORIES, check_candidates
from .alternatives import (
    COMPATIBILITY_RULES,
    is_compatible_alternative,
    verify_primary_spec_match,
    score_alternative,
    prefer_same_package,
    likely_drop_in,
    build_response,
    build_unsupported_response,
)

logger = logging.getLogger(__name__)

# UUID format pattern for EasyEDA symbols (32-char hex)
_UUID_PATTERN = re.compile(r'^[0-9a-f]{32}$', re.IGNORECASE)


class EasyEDAComponentNotFound(ValueError):
    """EasyEDA has no symbol with this UUID (it answers {"success": false, "code": 404})."""


class JLCPCBUnavailable(ValueError):
    """JLCPCB gave no usable answer (JLCPCBClient._request): the connection failed or timed out, the
    reply was empty, an HTTP error, a WAF challenge, rate limited, an API-level error or not a JSON
    object. Only this means "JLCPCB didn't answer": a reply that came but couldn't be read raises
    something else. The message is one of ours, safe to show."""


def _count_upstream(source: str, event: str, count: int = 1) -> None:
    """For /mcp/stats: a request sent to source, an answer its cache gave instead, or a request our
    budget or pause for it held back (stats.UPSTREAM_EVENTS). Counting never breaks a lookup."""
    stats.count_upstream(source, event, count)


def _wafer_retries(reply: Any) -> int:
    """The further attempts wafer made on its own for one request, as it reports them on its reply
    (or on the error carrying one): retries plus fingerprint rotations. 0 for anything else."""
    if isinstance(reply, BaseException):
        reply = getattr(reply, "response", None)
    return sum(n for n in (getattr(reply, "retries", 0), getattr(reply, "rotations", 0)) if type(n) is int)


async def _sent(source: str, request: Awaitable[Any]) -> Any:
    """Await one HTTP request to source, counting it (and wafer's own retries for it) as sent."""
    _count_upstream(source, "sent")
    try:
        response = await request
    except asyncio.CancelledError as e:
        stats.count_upstream_status(source, e)
        raise
    except Exception as e:
        stats.count_upstream_status(source, e)
        _count_upstream(source, "retries", _wafer_retries(e))
        raise
    stats.count_upstream_status(source, response)
    _count_upstream(source, "retries", _wafer_retries(response))
    return response


def _normalize_package_for_matching(pkg: str) -> str:
    """Normalize package name for fuzzy matching.

    Strips height suffixes from tantalum/electrolytic capacitor packages.
    These have identical footprints but different heights.

    Examples:
        'CASE-B-3528-21(mm)' -> 'CASE-B-3528'
        'CASE-B-3528-19(mm)' -> 'CASE-B-3528'
        'CASE-A-3216-18(mm)' -> 'CASE-A-3216'
        'SOT-23-3L' -> 'SOT-23-3L' (no change)
        'QFN-24-EP(4x4)' -> 'QFN-24-EP(4x4)' (no change)
    """
    # Only normalize known tantalum/electrolytic case packages: CASE-A through CASE-X
    # Pattern: CASE-{letter}-{dims}-{height}(mm) -> CASE-{letter}-{dims}
    # This is very specific to avoid false matches on other package types
    pkg = re.sub(r"^(CASE-[A-Z]-\d{4})-\d{1,2}\(mm\)$", r"\1", pkg)
    return pkg


# Bound at import: some tests replace this module's time with a stand-in that has no monotonic
_MONOTONIC = time.monotonic

# A datasheet_pdf link closer than this to expiring isn't served: the caller needs time to fetch it
PDF_LINK_MIN_REMAINING = 300
PDF_LINK_SECONDS = 1800  # how long JLCPCB signs a datasheet link for (x-oss-expires)
# /mcp/datasheet/<lcsc> signs links on request: DATASHEET_BURST at once when idle, then this many JLCPCB
# lookups a minute for all callers together (links already held are reused), so the short links can't
# drive JLCPCB traffic. 20 a minute turned away 38 and 52 visits a day (2026-11-29/30): a board's BOM
# opens its links together.
DATASHEET_SIGNINGS_PER_MINUTE = 60
DATASHEET_BURST = 20
DATASHEET_MAX_WAIT = 30
DATASHEET_LINK_CACHE_MAX = 5000
# A part without a datasheet PDF isn't looked up again for this long
DATASHEET_MISSING_TTL = 600
# The maker's link or LCSC's copy (no expiry) the redirect gives when JLCPCB keeps no PDF is held
# this long, as a live part is (PART_CACHE_TTL)
DATASHEET_UNSIGNED_TTL = PART_CACHE_TTL


# Seeded footprint answers read ahead for a batch of footprint checks (JLCPCBClient._footprint_seeds),
# by LCSC code, for the checks gathered in this context: one database job for the batch instead of one
# per part, so a single find_alternatives call can't queue 15 jobs ahead of everyone else's calls.
_prefetched_seeds: contextvars.ContextVar[dict[str, FootprintAnswer | None] | None] = contextvars.ContextVar(
    "pcbparts_prefetched_seeds", default=None)


class DatasheetLinkBusy(ValueError):
    """The minute's budget for signing datasheet links is used up; retry_after is when a slot frees."""

    def __init__(self, message: str, retry_after: int = 60):
        super().__init__(message)
        self.retry_after = retry_after


def _signed_url_expiry(url: str) -> float | None:
    """Expiry (epoch seconds) of a presigned object-storage URL, or None if it doesn't say.

    JLCPCB signs with OSS v4 (x-oss-date=20261101T151700Z&x-oss-expires=1800); v1 links carry
    Expires=<epoch>.
    """
    try:  # a malformed link (urlparse: "Invalid IPv6 URL") has no readable expiry either
        params = parse_qs(urlparse(url).query)
        if "x-oss-date" in params and "x-oss-expires" in params:
            issued = datetime.strptime(params["x-oss-date"][0], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
            expires = issued.timestamp() + int(params["x-oss-expires"][0])
        elif "Expires" in params:
            expires = float(params["Expires"][0])
        else:
            return None
        # One datetime can show: a link whose expiry it can't ("year 33715", inf) failed the whole part
        datetime.fromtimestamp(expires, timezone.utc)
    except (ValueError, IndexError, OverflowError, OSError):
        return None
    return expires


def datasheet_pdf_link(url: str | None, now: float | None = None) -> tuple[str | None, str | None]:
    """JLCPCB's direct datasheet PDF link and its expiry (ISO 8601 UTC), or (None, None).

    The API item's dataManualFileAccessIdUrl is the datasheet as a PDF on JLCPCB's storage, also
    for parts whose LCSC datasheet link is empty (GP2S+, C3155018). It is signed for about 30
    minutes, so a link without a readable expiry, or one about to expire, isn't returned.
    """
    if not url or not url.startswith("https://"):
        return None, None
    expires = _signed_url_expiry(url)
    if expires is None or expires - (time.time() if now is None else now) < PDF_LINK_MIN_REMAINING:
        return None, None
    return url, datetime.fromtimestamp(expires, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def lcsc_datasheet_pdf(product: dict[str, Any] | None) -> str | None:
    """LCSC's copy of the datasheet as a PDF (pdfUrl in its product data), or None."""
    url = (product or {}).get("pdfUrl")
    return url if isinstance(url, str) and url else None


def _on_lcsc(url: str) -> bool:
    """An http(s) link on LCSC's own hosts (lcsc.com and its subdomains: datasheet.lcsc.com)."""
    if not isinstance(url, str):
        return False
    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
    except ValueError:
        return False
    return parsed.scheme in ("https", "http") and (host == "lcsc.com" or host.endswith(".lcsc.com"))


def apply_lcsc_fallback(result: dict[str, Any], product: dict[str, Any] | None) -> None:
    """Fill a jlc_get_part reply's missing datasheet and specs from LCSC's product data.

    JLCPCB listed neither for YY-0807RGBJ26-07-FJ (C54796803), and the reply sent the caller to the
    maker's site, while LCSC's page linked a 14-page datasheet and listed its rise and fall times.
    """
    if not product:
        return
    pdf = lcsc_datasheet_pdf(product)
    if pdf and not result.get("datasheet_pdf") and not result.get("maker_datasheet"):
        code = product.get("productCode")
        result["datasheet_pdf"] = pdf
        result["datasheet"] = result.get("datasheet") or (f"https://www.lcsc.com/datasheet/{code}.pdf" if code else None)
        result["datasheet_note"] = "JLCPCB has no datasheet for this part; datasheet_pdf is LCSC's copy."
    if not result.get("specs"):
        specs = {p.get("paramNameEn"): p.get("paramValueEn") for p in product.get("paramVOList") or []
                 if p.get("paramNameEn") and p.get("paramValueEn") not in (None, "", "-")}
        if specs:
            result["specs"] = specs
            if result.get("data_source"):
                result["data_source"]["specs_provider"] = "LCSC"
            result["specs_note"] = ("JLCPCB lists no specs for this part; these are LCSC's, which searches don't "
                                    "use, so spec filters still leave it out.")
            annotate_catalog(result)


def _lcsc_product_url(value: Any, code: str | None) -> str | None:
    """Use only a single, well-formed LCSC URL; upstream sometimes doubles its prefix."""
    if isinstance(value, str):
        try:
            url = urlparse(value)
            if (url.scheme in ("http", "https") and url.hostname in ("lcsc.com", "www.lcsc.com")
                    and url.username is None and url.password is None and url.port != 0
                    and not re.search(r"[\s\\\x00-\x1f\x7f]", value)
                    and "http" not in value.split("://", 1)[-1].lower()):
                return value
        except ValueError:
            pass
    return f"https://www.lcsc.com/product-detail/{code}.html" if code else None


def _cached_datasheet(part: dict[str, Any], now: float) -> str | None:
    """The /mcp/datasheet link a cached live part gives without a request: JLCPCB's signed PDF
    unless about to expire (then None: it is signed again), else the maker's datasheet, JLCPCB's
    unsigned copy or LCSC's copy, as datasheet_pdf_url would choose."""
    if part.get("datasheet_pdf_expires"):
        return None if _pdf_link_expiring(part, now) else part.get("datasheet_pdf")
    copy = part.get("datasheet_pdf")
    own = copy if copy and jlcpcb_file_link({"dataManualUrl": copy}) else None
    return part.get("maker_datasheet") or own or (copy if copy and _on_lcsc(copy) else None)


def _pdf_link_expiring(result: dict[str, Any] | None, now: float) -> bool:
    """True if a cached part's datasheet_pdf link is about to expire (refetch the part)."""
    expires = (result or {}).get("datasheet_pdf_expires")
    if not expires:
        return False
    try:
        at = datetime.strptime(expires, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return True
    return at - now < PDF_LINK_MIN_REMAINING


class JLCPCBClient:
    """Async client for JLCPCB component search API with anti-detection via wafer."""

    def __init__(self, easyeda_store_path: str | None = None, *,
                 clock: Callable[[], float] | None = None,
                 sleep: Callable[[float], Awaitable[None]] | None = None):
        self._jlcpcb_session: wafer.AsyncSession | None = None
        self._easyeda_session: wafer.AsyncSession | None = None
        self._easyeda_products_session: wafer.AsyncSession | None = None
        self._lcsc_session: wafer.AsyncSession | None = None
        # EasyEDA /api/products blocks an IP after ~24 requests (docs/ref-easyeda-api.md): budget every
        # request and pause all of them after a block. Per client; the server has one, so process-wide.
        self._easyeda_products_budget = SlidingWindowBudget(EASYEDA_PRODUCTS_BUDGET, EASYEDA_PRODUCTS_WINDOW)
        self._easyeda_products_cooldown = Cooldown(EASYEDA_COOLDOWN_BASE, EASYEDA_COOLDOWN_MAX)
        # Footprint answers that outlive this process: the store (live answers, on a volume in
        # Docker) and the seed (data/easyeda/footprints.csv via components.db, set by the server).
        # Both sit behind the in-memory footprint cache; see easyeda_store.pick_answer(). Only the
        # server passes a store path, so tests and scripts never write to a real store.
        self._easyeda_store = EasyEDAStore(easyeda_store_path) if easyeda_store_path else None
        self._easyeda_seed: Callable[[str], FootprintAnswer | None] | None = None
        # Database parts that can meet a part's compatibility rules (set by the server); find_alternatives
        # adds them to its live search, which only sees the best-stocked parts with the same primary value
        self._alternative_candidates: Callable[..., list[dict[str, Any]]] | None = None
        self._alternative_price_tiers: Callable[[list[str]], dict[str, str]] | None = None
        self._price_tiers_as_of: str | None = None
        self._subcategory_parts: Callable[..., list[dict[str, Any]]] | None = None
        self._snapshot_part: Callable[[str], dict[str, Any] | None] | None = None
        # lcsc -> answer that replaces an older store or seed answer in this process: a re-check
        # marker once the part's symbol UUID stopped working, then the live answer if the store
        # couldn't take it. Only parts whose UUID stopped working, so it stays small.
        self._easyeda_overrides: dict[str, FootprintAnswer] = {}
        # Footprint pads for land checks (land.py): footprint uuid -> (fetched at, pads; [] = none).
        # Fetches have their own budget and pause, separate from /api/products (see config.py).
        self._footprint_pads_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}
        self._easyeda_pads_seed: Callable[[str], tuple[list[dict[str, Any]], float] | None] | None = None
        self._easyeda_land_session: wafer.AsyncSession | None = None
        self._easyeda_land_budget = SlidingWindowBudget(EASYEDA_LAND_BUDGET, EASYEDA_LAND_WINDOW)
        self._easyeda_land_cooldown = Cooldown(EASYEDA_COOLDOWN_BASE, EASYEDA_COOLDOWN_MAX)
        # Category cache - lazily populated from API or set externally
        self._categories: list[dict[str, Any]] = []
        self._category_map: dict[int, dict[str, Any]] = {}  # id -> category
        self._category_name_map: dict[str, int] = {}  # lowercase name -> category_id (O(1) lookup)
        self._catalog_extra: tuple | None = None  # add_catalog_ids' arguments, reapplied by set_categories
        self._subcategory_map: dict[int, tuple[int, dict[str, Any]]] = {}  # id -> (parent_id, subcategory)
        self._subcategory_name_map: dict[str, int] = {}  # name -> subcategory_id
        # EasyEDA footprint cache: lcsc -> (timestamp, result_dict, is_error)
        self._easyeda_cache: dict[str, tuple[float, dict[str, Any], bool]] = {}
        # EasyEDA component cache: uuid -> (timestamp, result_dict, is_error)
        self._easyeda_component_cache: dict[str, tuple[float, dict[str, Any] | ValueError, bool]] = {}
        # Part details cache: lcsc -> (timestamp, result_dict | None)
        self._part_cache: dict[str, tuple[float, dict[str, Any] | None]] = {}
        # Signed datasheet links for /mcp/datasheet: lcsc -> (url or None, valid until), and the
        # shared signing budget: a burst of DATASHEET_BURST, then one a second (DATASHEET_SIGNINGS_PER_MINUTE).
        self._datasheet_links: dict[str, tuple[str | None, float]] = {}
        self._datasheet_clock = clock or time.time
        self._slot_clock = _MONOTONIC  # JLCPCB slot waits (tests replace it)
        self._datasheet_sleep = sleep or asyncio.sleep
        self._datasheet_tokens = float(DATASHEET_BURST)
        self._datasheet_updated: float | None = None
        self._datasheet_inflight: dict[str, asyncio.Task[str | None]] = {}
        self._requests = Shielded()
        # Locks for thread-safe cache access during concurrent async operations
        self._easyeda_cache_lock: asyncio.Lock | None = None
        self._easyeda_component_cache_lock: asyncio.Lock | None = None
        self._part_cache_lock: asyncio.Lock | None = None
        # Semaphore to limit concurrent EasyEDA requests (avoid rate limiting)
        self._easyeda_semaphore: asyncio.Semaphore | None = None
        # Semaphore to limit concurrent JLCPCB requests (prevents IP blocking at scale)
        self._jlcpcb_semaphore: asyncio.Semaphore | None = None

    def _get_easyeda_cache_lock(self) -> asyncio.Lock:
        """Lazy init lock (must be created in async context)."""
        if self._easyeda_cache_lock is None:
            self._easyeda_cache_lock = asyncio.Lock()
        return self._easyeda_cache_lock

    def _get_easyeda_component_cache_lock(self) -> asyncio.Lock:
        """Lazy init lock (must be created in async context)."""
        if self._easyeda_component_cache_lock is None:
            self._easyeda_component_cache_lock = asyncio.Lock()
        return self._easyeda_component_cache_lock

    def _get_part_cache_lock(self) -> asyncio.Lock:
        """Lazy init lock (must be created in async context)."""
        if self._part_cache_lock is None:
            self._part_cache_lock = asyncio.Lock()
        return self._part_cache_lock

    def set_categories(self, categories: list[dict[str, Any]]) -> None:
        """Set pre-loaded categories to avoid redundant API calls.

        Call this after fetch_categories() to share the cache.
        """
        self._categories = categories
        self._category_map.clear()
        self._category_name_map.clear()
        self._subcategory_map.clear()
        self._subcategory_name_map.clear()

        for cat in categories:
            self._category_map[cat["id"]] = cat
            self._build_category_name_mappings(cat)
            for sub in cat.get("subcategories", []):
                self._subcategory_map[sub["id"]] = (cat["id"], sub)
                # Store lowercase for case-insensitive matching
                self._subcategory_name_map[sub["name"].lower()] = sub["id"]
        if self._catalog_extra is not None:  # a new listing keeps the whole catalog's IDs and names
            self.add_catalog_ids(*self._catalog_extra)

    def add_catalog_ids(self, categories: dict[int, dict[str, Any]], subcategories: dict[int, dict[str, Any]],
                        subcategory_names: dict[str, int] | None = None) -> None:
        """Every category and subcategory the catalog has, including those with no part in the
        snapshot (set_categories leaves them out of the listing): jlc_stock_check looks for exactly
        those parts. Their IDs and names then resolve here as jlc_search resolves them (the same
        names, so "Stepper motor" is the subcategory of that name, not Stepper Motor Driver)."""
        self._catalog_extra = (categories, subcategories, subcategory_names)
        for cat_id, cat in categories.items():
            if cat_id not in self._category_map:
                entry = {"id": cat_id, "name": cat["name"], "count": 0, "subcategories": []}
                self._category_map[cat_id] = entry
                self._build_category_name_mappings(entry)
        for sub_id, sub in subcategories.items():
            if sub_id not in self._subcategory_map and sub.get("category_id") in self._category_map:
                self._subcategory_map[sub_id] = (sub["category_id"], {"id": sub_id, "name": sub["name"], "count": 0})
                self._subcategory_name_map.setdefault(sub["name"].lower(), sub_id)
        if subcategory_names:  # the catalog's own map, in its order: partial names then tie the same way
            self._subcategory_name_map = dict(subcategory_names)

    def _build_category_name_mappings(self, cat: dict[str, Any]) -> None:
        """Build O(1) name lookup mappings for a category.

        Handles case-insensitive matching and simple singular forms.
        Only adds singular mapping for simple -s plurals (not -ies, -es, etc.)
        to avoid incorrect mappings like "Batteries" -> "Batterie".
        """
        name_lower = cat["name"].lower()
        self._category_name_map[name_lower] = cat["id"]

        # Only map singular form for simple -s plurals (not -ies, -es, -ses, -xes, -ches, -shes)
        # e.g., "capacitors" -> "capacitor", "resistors" -> "resistor"
        # but NOT "batteries" -> "batterie" or "switches" -> "switche"
        if (
            name_lower.endswith("s")
            and not name_lower.endswith("ies")
            and not name_lower.endswith("ses")
            and not name_lower.endswith("xes")
            and not name_lower.endswith("ches")
            and not name_lower.endswith("shes")
        ):
            # "Others" must not take the name of the category called "other" (an exact name, set
            # before or after this, always wins)
            self._category_name_map.setdefault(name_lower[:-1], cat["id"])

    def _get_jlcpcb_session(self) -> wafer.AsyncSession:
        """Get or create persistent JLCPCB session.

        Wafer handles TLS fingerprint rotation, header generation, rate limiting,
        and retry logic automatically.
        """
        if self._jlcpcb_session is None:
            self._jlcpcb_session = wafer.AsyncSession(
                timeout=REQUEST_TIMEOUT,
                attempt_timeout=JLCPCB_ATTEMPT_TIMEOUT,  # cap each try so rotations can fire within the budget
                max_retries=MAX_RETRIES,
                max_rotations=JLCPCB_MAX_ROTATIONS,
                rate_limit=JLCPCB_RATE_LIMIT,
                rate_jitter=JLCPCB_RATE_JITTER,
                cache_dir=None,
                rotate_every=1,
                headers={
                    "Accept": "application/json, text/plain, */*",
                    "Accept-Language": "en-US,en;q=0.9",
                    "Accept-Encoding": "gzip, deflate, br, zstd",
                },
            )
        return self._jlcpcb_session

    def _get_easyeda_session(self) -> wafer.AsyncSession:
        """Get or create persistent EasyEDA session (symbol data, /api/components)."""
        if self._easyeda_session is None:
            self._easyeda_session = wafer.AsyncSession(
                timeout=EASYEDA_REQUEST_TIMEOUT,
                attempt_timeout=EASYEDA_ATTEMPT_TIMEOUT,  # cap each try so retries can fire within the budget
                max_retries=MAX_RETRIES,
                rate_limit=EASYEDA_RATE_LIMIT,
                rate_jitter=EASYEDA_RATE_JITTER,
            )
        return self._easyeda_session

    def _get_easyeda_products_session(self) -> wafer.AsyncSession:
        """Get or create the EasyEDA session for footprint checks (/api/products).

        Exactly one request per call: that endpoint answers a rate-limit block with a bare 403, and
        wafer would otherwise retry and rotate it (2-3 requests), which keeps the block going.
        """
        if self._easyeda_products_session is None:
            self._easyeda_products_session = wafer.AsyncSession(
                timeout=EASYEDA_REQUEST_TIMEOUT,
                attempt_timeout=EASYEDA_REQUEST_TIMEOUT,  # single attempt gets the whole budget
                max_retries=0,
                max_rotations=0,  # 403/429 come back as responses instead of being retried
                rate_limit=EASYEDA_RATE_LIMIT,
                rate_jitter=EASYEDA_RATE_JITTER,
            )
        return self._easyeda_products_session

    def _get_easyeda_land_session(self) -> wafer.AsyncSession:
        """EasyEDA session for land-check footprint fetches (/api/components/{footprint uuid}).

        One attempt per request, like the /api/products session: a 403/429 pauses land checks
        instead of being retried and rotated, which would prolong a block.
        """
        if self._easyeda_land_session is None:
            self._easyeda_land_session = wafer.AsyncSession(
                timeout=EASYEDA_REQUEST_TIMEOUT,
                attempt_timeout=EASYEDA_REQUEST_TIMEOUT,
                max_retries=0,
                max_rotations=0,
                rate_limit=EASYEDA_RATE_LIMIT,
                rate_jitter=EASYEDA_RATE_JITTER,
            )
        return self._easyeda_land_session

    def _get_lcsc_session(self) -> wafer.AsyncSession:
        """LCSC's product-data API (datasheet and specs when JLCPCB lists none)."""
        if self._lcsc_session is None:
            self._lcsc_session = wafer.AsyncSession(
                timeout=LCSC_REQUEST_TIMEOUT,
                attempt_timeout=LCSC_ATTEMPT_TIMEOUT,
                max_retries=1,
                rate_limit=LCSC_RATE_LIMIT,
                cache_dir=None,
                headers={"Accept": "application/json, text/plain, */*"},
            )
        return self._lcsc_session

    async def lcsc_product(self, lcsc: str) -> dict[str, Any] | None:
        """LCSC's product data for a part (pdfUrl, paramVOList), or None when LCSC has none or
        doesn't answer: the reply then keeps JLCPCB's own (lack of) datasheet and specs."""
        try:
            response = await _sent("lcsc", self._get_lcsc_session().get(LCSC_PRODUCT_URL, params={"productCode": lcsc}))
            response.raise_for_status()
            data = without_surrogates(response.json())
        except (WaferError, ValueError) as e:
            logger.warning(f"LCSC product data unavailable for {lcsc}: {type(e).__name__}")
            return None
        product = data.get("result") if isinstance(data, dict) and data.get("code") == 200 else None
        return product if isinstance(product, dict) and product.get("productCode") == lcsc else None

    async def close(self):
        """Release persistent HTTP sessions and the footprint store."""
        pending = list(self._datasheet_inflight.values())
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        await self._requests.close()
        self._jlcpcb_session = None
        self._easyeda_session = None
        self._easyeda_products_session = None
        self._easyeda_land_session = None
        self._lcsc_session = None
        if self._easyeda_store is not None:
            self._easyeda_store.close()

    def set_easyeda_seed(self, lookup: Callable[[str], FootprintAnswer | None]) -> None:
        """Use seeded footprint answers (ComponentDatabase.get_easyeda_seed)."""
        self._easyeda_seed = lookup

    def set_easyeda_pads_seed(self, lookup: Callable[[str], tuple[list[dict[str, Any]], float] | None]) -> None:
        """Use seeded footprint pads (ComponentDatabase.get_easyeda_pads) for land checks."""
        self._easyeda_pads_seed = lookup

    def set_alternative_candidates(self, lookup: Callable[..., list[dict[str, Any]]]) -> None:
        """Use database candidates in find_alternatives (ComponentDatabase.find_alternative_candidates)."""
        self._alternative_candidates = lookup

    def set_subcategory_parts(self, lookup: Callable[..., list[dict[str, Any]]]) -> None:
        """Use every maker's parts for RF similar parts (ComponentDatabase.subcategory_parts)."""
        self._subcategory_parts = lookup

    def set_snapshot_part(self, lookup: Callable[[str], dict[str, Any] | None]) -> None:
        """Start find_alternatives' search from the snapshot's part (ComponentDatabase.get_part_snapshot)."""
        self._snapshot_part = lookup

    def set_alternative_price_tiers(
        self, lookup: Callable[[list[str]], dict[str, str]], as_of: str | None,
    ) -> None:
        """Use snapshot price breaks for alternatives savings, fetched as one batch."""
        self._alternative_price_tiers = lookup
        self._price_tiers_as_of = as_of

    def easyeda_store_size(self) -> int | None:
        """Answers in the footprint store, or None when there's no usable store (memory only)."""
        store = self._easyeda_store
        return len(store) if store is not None and store.enabled else None

    async def _ensure_categories(self) -> None:
        """Ensure categories are loaded (lazy initialization)."""
        if self._categories:
            return

        self._categories = await self.fetch_categories()

        # Build lookup maps
        for cat in self._categories:
            self._category_map[cat["id"]] = cat
            self._build_category_name_mappings(cat)
            for sub in cat.get("subcategories", []):
                self._subcategory_map[sub["id"]] = (cat["id"], sub)
                # Store lowercase for case-insensitive matching
                self._subcategory_name_map[sub["name"].lower()] = sub["id"]

    def _get_category(self, category_id: int) -> dict[str, Any] | None:
        """Get category by ID from cache."""
        return self._category_map.get(category_id)

    def _get_subcategory(self, subcategory_id: int) -> tuple[int, dict[str, Any]] | None:
        """Get subcategory by ID from cache. Returns (parent_id, subcategory) or None."""
        return self._subcategory_map.get(subcategory_id)

    def get_subcategory_id_by_name(self, name: str) -> int | None:
        """Get subcategory ID by name from cache.

        Supports:
        - Common aliases like "mosfet", "mlcc", "ldo" via SUBCATEGORY_ALIASES
        - Case-insensitive exact match
        - Partial match with shortest-match priority (e.g., "crystal" -> "crystals")
        """
        return _resolve_subcategory_name(name, self._subcategory_name_map)

    # Common abbreviations mapped to category name substrings
    # These are resolved dynamically against fetched categories at runtime
    _ABBREVIATION_TO_CATEGORY: dict[str, str] = {
        "led": "Optoelectronics",
        "leds": "Optoelectronics",
        "esd": "Circuit Protection",
        "adc": "Data Acquisition",
        "adcs": "Data Acquisition",
        "bjt": "Transistors",
        "bjts": "Transistors",
        "fet": "Transistors",
        "fets": "Transistors",
    }

    # Sort mode mapping: user-friendly name -> API value
    _SORT_MODE_MAP: dict[str, str] = {
        "quantity": "STOCK_SORT",
        "price": "PRICE_SORT",
    }

    def _resolve_manufacturer(self, name: str) -> str:
        """Resolve manufacturer alias to full name, as jlc_search resolves it: aliases, then known
        names (any case), then both ignoring punctuation; else the name unchanged."""
        return resolve_manufacturer(name)

    def _resolve_manufacturers(self, names: list[str]) -> list[str]:
        """Resolve a list of manufacturer names/aliases."""
        return [self._resolve_manufacturer(name) for name in names]

    def _resolve_abbreviation(self, abbrev: str) -> int | None:
        """Resolve an abbreviation to a category ID using the live category cache."""
        category_name = self._ABBREVIATION_TO_CATEGORY.get(abbrev)
        if not category_name:
            return None

        # Find category by name (case-insensitive, partial match)
        category_name_lower = category_name.lower()
        for cat in self._categories:
            if category_name_lower in cat["name"].lower():
                return cat["id"]
        return None

    def match_category_by_name(self, query: str) -> int | None:
        """Match a query string against category names.

        Returns category_id if query matches a category name (case-insensitive).
        Handles common variations like singular/plural ("capacitor" -> "Capacitors"),
        and common abbreviations like "LED" -> Optoelectronics.

        Note: Requires categories to be loaded first via set_categories() or _ensure_categories().
        """
        if not query or not self._categories:
            return None

        query_lower = query.lower().strip()

        # O(1) lookup for exact match or singular form
        if query_lower in self._category_name_map:
            return self._category_name_map[query_lower]

        # Check explicit abbreviation mappings (resolved dynamically)
        abbrev_match = self._resolve_abbreviation(query_lower)
        if abbrev_match is not None:
            return abbrev_match

        # Fallback: prefix matching for partial names (e.g., "resistor" matches "resistors")
        for cat in self._categories:
            cat_name = cat["name"].lower()
            if cat_name.startswith(query_lower) and len(query_lower) >= 4:
                return cat["id"]

        return None

    async def _request(self, url: str, params: dict[str, Any]) -> dict[str, Any]:
        """Execute request to JLCPCB API.

        Wafer handles TLS fingerprinting, header rotation, rate limiting,
        retries, and 403 recovery automatically.

        Uses a semaphore to limit concurrent requests across all users, preventing
        IP-based blocking when the server handles many simultaneous requests.
        """
        # Limit concurrent requests to JLCPCB to prevent IP blocking at scale
        async with self._jlcpcb_slot():
            session = self._get_jlcpcb_session()
            # Sanitize logged values to prevent log injection (control chars can manipulate terminal/logs)
            raw_keyword = str(params.get('keyword', params))
            log_keyword = raw_keyword if raw_keyword.isprintable() else ''.join(
                c if c.isprintable() or c == ' ' else f'\\x{ord(c):02x}'
                for c in raw_keyword
            )
            logger.debug(f"JLCPCB request: {log_keyword}")
            try:
                response = await _sent("jlcpcb", session.post(
                    url,
                    json=params,
                    headers={
                        "Origin": "https://jlcpcb.com",
                        "Referer": "https://jlcpcb.com/parts",
                        "Sec-Fetch-Site": "same-origin",
                        "Sec-Fetch-Mode": "cors",
                        "Sec-Fetch-Dest": "empty",
                    },
                ))
            except ChallengeDetected as e:
                logger.warning(f"JLCPCB WAF challenge ({e.challenge_type}): {log_keyword}")
                raise JLCPCBUnavailable("JLCPCB blocked request with WAF challenge — try again later")
            except RateLimited:
                logger.warning(f"JLCPCB rate limited: {log_keyword}")
                raise JLCPCBUnavailable("JLCPCB rate limited — try again later")
            except EmptyResponse:
                logger.warning(f"JLCPCB empty response: {log_keyword}")
                raise JLCPCBUnavailable("JLCPCB returned empty response — try again later")
            except ConnectionFailed as e:
                logger.warning(f"JLCPCB connection failed ({e.reason}): {log_keyword}")
                raise JLCPCBUnavailable("JLCPCB connection failed — try again later")
            except WaferTimeout:
                logger.warning(f"JLCPCB request timeout: {log_keyword}")
                raise JLCPCBUnavailable("JLCPCB request timed out — try again later")
            except WaferError as e:  # too many redirects, an oversized reply, a failed token: no answer either
                logger.warning(f"JLCPCB request failed ({type(e).__name__}): {log_keyword}")
                raise JLCPCBUnavailable("JLCPCB connection failed — try again later")
            logger.debug(f"JLCPCB response: {response.status_code}")
            try:
                response.raise_for_status()
            except WaferHTTPError as e:
                logger.warning(f"JLCPCB HTTP {e.status_code}: {log_keyword}")
                raise JLCPCBUnavailable(f"JLCPCB returned HTTP {e.status_code} — try again later")
            # A 200 that isn't a JSON object (an error page): our message, the decoder's stays in the log
            try:
                data = without_surrogates(response.json())
            except ValueError as e:
                logger.warning(f"JLCPCB reply not JSON ({e}): {log_keyword}")
                raise JLCPCBUnavailable("JLCPCB returned an unreadable response — try again later") from e
            if not isinstance(data, dict):
                logger.warning(f"JLCPCB reply not a JSON object ({type(data).__name__}): {log_keyword}")
                raise JLCPCBUnavailable("JLCPCB returned an unreadable response — try again later")

            # Check for API-level errors
            if data.get("code") != 200:
                error_msg = data.get("message", "Unknown API error")
                raise JLCPCBUnavailable(f"JLCPCB API error: {error_msg}")

            return data

    def _get_easyeda_semaphore(self) -> asyncio.Semaphore:
        """Get or create semaphore for rate-limiting EasyEDA requests."""
        if self._easyeda_semaphore is None:
            self._easyeda_semaphore = asyncio.Semaphore(EASYEDA_CONCURRENT_LIMIT)
        return self._easyeda_semaphore

    @contextlib.asynccontextmanager
    async def _jlcpcb_slot(self):
        """One of the shared JLCPCB request slots. How long getting it took goes to /mcp/stats
        (jlcpcb_slot_waits): a slow JLCPCB fills them and everyone waits. A wait given up (a slow
        lookup falling back to the snapshot cancels it) is counted too: those are the longest."""
        semaphore = self._get_jlcpcb_semaphore()
        waiting_since = self._slot_clock()
        try:
            await semaphore.acquire()
        finally:
            stats.count_jlcpcb_slot_wait(self._slot_clock() - waiting_since)
        try:
            yield
        finally:
            semaphore.release()

    def _get_jlcpcb_semaphore(self) -> asyncio.Semaphore:
        """Get or create semaphore for rate-limiting JLCPCB requests.

        Limits concurrent outbound requests to prevent IP-based blocking
        when multiple users hit the server simultaneously.
        """
        if self._jlcpcb_semaphore is None:
            self._jlcpcb_semaphore = asyncio.Semaphore(JLCPCB_CONCURRENT_LIMIT)
        return self._jlcpcb_semaphore

    def _cleanup_easyeda_cache_unlocked(self) -> None:
        """Remove expired entries and enforce max cache size. Must hold lock."""
        now = time.time()
        # Remove expired entries
        expired = [
            k for k, (ts, _, is_error) in self._easyeda_cache.items()
            if now - ts >= (EASYEDA_ERROR_CACHE_TTL if is_error else EASYEDA_FOOTPRINT_CACHE_TTL)
        ]
        for k in expired:
            del self._easyeda_cache[k]

        # If still over max size, remove oldest entries
        if len(self._easyeda_cache) > EASYEDA_CACHE_MAX_SIZE:
            sorted_keys = sorted(
                self._easyeda_cache.keys(),
                key=lambda k: self._easyeda_cache[k][0]  # Sort by timestamp
            )
            for k in sorted_keys[:len(self._easyeda_cache) - EASYEDA_CACHE_MAX_SIZE]:
                del self._easyeda_cache[k]

    async def _cache_easyeda_result(self, lcsc: str, result: dict[str, Any], is_error: bool) -> None:
        """Cache EasyEDA result with lock protection."""
        async with self._get_easyeda_cache_lock():
            self._easyeda_cache[lcsc] = (time.time(), result, is_error)
            if len(self._easyeda_cache) >= int(EASYEDA_CACHE_MAX_SIZE * 0.9):
                self._cleanup_easyeda_cache_unlocked()

    async def _footprint_seeds(self, codes: list[str]) -> dict[str, FootprintAnswer | None] | None:
        """The seeded footprint answers for these LCSC codes, read in ONE database job (None without a
        seed). For _prefetched_seeds; a code whose lookup fails is left out and looked up alone."""
        lookup = self._easyeda_seed
        codes = sorted({code for code in (c.strip().upper() for c in codes)
                        if code.startswith("C") and code[1:].isascii() and code[1:].isdigit()})
        if lookup is None or not codes:
            return None

        def read_all() -> dict[str, FootprintAnswer | None]:
            seeds = {}
            for code in codes:
                try:
                    seeds[code] = lookup(code)
                except Exception as e:  # the seed is an optimization; a broken one must not break lookups
                    logger.warning(f"EasyEDA footprint seed lookup failed for {code}: {type(e).__name__}: {e}")
            return seeds

        try:
            return await run_db(LOOKUP_POOL, read_all)
        except Exception as e:
            logger.warning(f"EasyEDA footprint seed lookups failed: {type(e).__name__}: {e}")
            return None

    async def _stored_footprint(self, lcsc: str, now: float) -> dict[str, Any] | None:
        """A footprint answer from the store or seed that can be served without asking EasyEDA."""
        seed = None
        prefetched = _prefetched_seeds.get()
        if prefetched is not None and lcsc in prefetched:
            seed = prefetched[lcsc]
        elif self._easyeda_seed is not None:
            try:
                seed = await run_db(LOOKUP_POOL, self._easyeda_seed, lcsc)
            except Exception as e:  # the seed is an optimization; a broken one must not break lookups
                logger.warning(f"EasyEDA footprint seed lookup failed for {lcsc}: {type(e).__name__}: {e}")
        # Read mutable answers after the await: an invalidation/live answer may have
        # arrived while the catalog lookup waited. Writable stores stay on this thread.
        candidates: list[FootprintAnswer | None] = [self._easyeda_overrides.get(lcsc)]
        if self._easyeda_store is not None:
            candidates.append(self._easyeda_store.get(lcsc))
        answer = pick_answer(candidates, now, EASYEDA_NOT_FOUND_TTL, seed=seed,
                             seed_not_found_ttl=EASYEDA_SEED_NOT_FOUND_TTL)
        return answer.as_result() if answer is not None else None

    def footprint_seed(self, lcsc: str) -> FootprintAnswer | None:
        """A part's seeded footprint answer, read now: call it inside a database job (run_db), then
        pass it to known_footprint. None without a seed or when the read fails."""
        if self._easyeda_seed is None:
            return None
        try:
            return self._easyeda_seed(lcsc.strip().upper())
        except Exception as e:  # the seed is an optimization; a broken one must not break lookups
            logger.warning(f"EasyEDA footprint seed lookup failed for {lcsc}: {type(e).__name__}: {e}")
            return None

    async def known_footprint(self, lcsc: str, seed: FootprintAnswer | None) -> dict[str, Any]:
        """has_easyeda_footprint and the UUIDs where they're already known, never a request: a live
        answer in the memory cache, the store, or `seed` (footprint_seed's, read by the caller in
        its own database job). has_easyeda_footprint None (unknown) otherwise. Not counted in the
        upstream stats: no request would have been made."""
        lcsc = lcsc.strip().upper()
        now = time.time()
        async with self._get_easyeda_cache_lock():
            cached = self._easyeda_cache.get(lcsc)
        if cached is not None and not cached[2] and now - cached[0] < EASYEDA_FOOTPRINT_CACHE_TTL:
            return dict(cached[1])
        token = _prefetched_seeds.set({lcsc: seed})
        try:
            stored = await self._stored_footprint(lcsc, now)
        finally:
            _prefetched_seeds.reset(token)
        return stored if stored is not None else {
            "has_easyeda_footprint": None, "easyeda_symbol_uuid": None, "easyeda_footprint_uuid": None}

    async def _record_live_footprint(self, lcsc: str, result: dict[str, Any]) -> None:
        """Keep a real /api/products answer in memory and in the store."""
        now = time.time()
        await self._cache_easyeda_result(lcsc, result, False)
        has, symbol_uuid, footprint_uuid = (
            result["has_easyeda_footprint"], result["easyeda_symbol_uuid"], result["easyeda_footprint_uuid"])
        if self._easyeda_store is not None and self._easyeda_store.put(lcsc, result, checked_at=now):
            self._easyeda_overrides.pop(lcsc, None)  # the store holds the newer answer
        elif lcsc in self._easyeda_overrides and answer_problem(has, symbol_uuid, footprint_uuid) is None:
            # No store to hold it: keep the answer here, or the older seed answer it replaced
            # would come back once the memory cache expires. An answer that can't be kept (no
            # symbol UUID) leaves the re-check marker, so the part is asked again then.
            self._easyeda_overrides[lcsc] = FootprintAnswer(has, symbol_uuid, footprint_uuid, now)

    async def invalidate_easyeda_footprint(self, lcsc: str) -> None:
        """Forget a part's footprint answer so the next check asks EasyEDA.

        For when its symbol UUID stopped working (EasyEDA re-linked or removed the part). Overrides
        the store and the seed; the part's cached details go too, since they carry the old UUIDs.
        """
        now = time.time()
        async with self._get_easyeda_cache_lock():
            self._easyeda_cache.pop(lcsc, None)
        async with self._get_part_cache_lock():
            self._part_cache.pop(lcsc, None)
        self._easyeda_overrides[lcsc] = FootprintAnswer(None, None, None, now)
        if self._easyeda_store is not None:
            self._easyeda_store.mark_stale(lcsc, checked_at=now)

    def footprint_confirmed_recently(self, lcsc: str, symbol_uuid: str) -> bool:
        """Whether /api/products named `symbol_uuid` for this part within EASYEDA_RECHECK_INTERVAL.

        If that UUID is dead, re-checking the part would get the same answer and spend the
        request budget, so the caller shouldn't invalidate it again yet.
        """
        lcsc = lcsc.strip().upper()
        now = time.time()
        live: list[tuple[float, str | None]] = []  # (checked at, symbol UUID) of live answers only
        cached = self._easyeda_cache.get(lcsc)
        if cached is not None and not cached[2]:
            live.append((cached[0], cached[1].get("easyeda_symbol_uuid")))
        override = self._easyeda_overrides.get(lcsc)
        if override is not None and override.has_footprint is not None:
            live.append((override.checked_at, override.symbol_uuid))
        if self._easyeda_store is not None and (stored := self._easyeda_store.get(lcsc)) is not None:
            live.append((stored.checked_at, stored.symbol_uuid))
        return any(uuid == symbol_uuid and now - at < EASYEDA_RECHECK_INTERVAL for at, uuid in live)

    async def check_easyeda_footprint(self, lcsc: str) -> dict[str, Any]:
        """Check if a part has an EasyEDA footprint/symbol available.

        Args:
            lcsc: LCSC part code (e.g., "C12345")

        Returns:
            Dict with:
            - has_easyeda_footprint: True/False/None (None = unknown: error, or EasyEDA
              rate-limiting this server, see _check_easyeda_footprint)
            - easyeda_symbol_uuid: UUID string or None
            - easyeda_footprint_uuid: UUID string or None
        """
        result, _ = await self._check_easyeda_footprint(lcsc)
        return result

    async def _check_easyeda_footprint(self, lcsc: str) -> tuple[dict[str, Any], str]:
        """check_easyeda_footprint() plus how the answer was reached.

        Status is one of:
        - "cached" / "stored" / "checked": a real answer (from the memory cache / from the store or
          seed / from one /api/products request)
        - "invalid": not an LCSC code, no request made
        - "error": the request failed; cached as unknown for EASYEDA_ERROR_CACHE_TTL
        - "blocked": this request got EasyEDA's rate-limit 403/429 and started a cooldown
        - "cooldown" / "budget": skipped without a request (a cooldown is running, or the
          rolling request budget is spent)
        Every status except "cached", "stored" and "checked" comes with has_easyeda_footprint=None.
        """
        lcsc = lcsc.strip().upper()

        # Default result for errors/timeouts/skips
        unknown_result: dict[str, Any] = {
            "has_easyeda_footprint": None,
            "easyeda_symbol_uuid": None,
            "easyeda_footprint_uuid": None,
        }

        # Validate LCSC format (C followed by digits)
        if not lcsc or not lcsc.startswith("C") or not (lcsc[1:].isascii() and lcsc[1:].isdigit()):
            return unknown_result, "invalid"

        # Check cache first (with TTL awareness for errors vs successes)
        now = time.time()
        async with self._get_easyeda_cache_lock():
            if lcsc in self._easyeda_cache:
                timestamp, result, is_error = self._easyeda_cache[lcsc]
                ttl = EASYEDA_ERROR_CACHE_TTL if is_error else EASYEDA_FOOTPRINT_CACHE_TTL
                if now - timestamp < ttl:
                    _count_upstream("easyeda_products", "cached")  # a cached failure saves a request too
                    return result, "error" if is_error else "cached"

        stored = await self._stored_footprint(lcsc, now)
        if stored is not None:
            _count_upstream("easyeda_products", "cached")
            return stored, "stored"

        cooldown = self._easyeda_products_cooldown
        if cooldown.active:
            _count_upstream("easyeda_products", "rate_limited")
            return unknown_result, "cooldown"

        return await self._requests.run(self._request_easyeda_footprint(lcsc, unknown_result))

    async def _request_easyeda_footprint(self, lcsc: str, unknown_result: dict[str, Any]) -> tuple[dict[str, Any], str]:
        cooldown = self._easyeda_products_cooldown
        # Use semaphore to limit concurrent requests
        async with self._get_easyeda_semaphore():
            # Check again after waiting: a block may have started while this call was queued
            if cooldown.active:
                _count_upstream("easyeda_products", "rate_limited")
                return unknown_result, "cooldown"
            if not self._easyeda_products_budget.try_acquire():
                _count_upstream("easyeda_products", "rate_limited")
                # Warn once per window so prod logs show when real traffic outgrows the budget
                if self._easyeda_products_budget.report_due():
                    logger.warning(
                        f"EasyEDA footprint request budget spent ({EASYEDA_PRODUCTS_BUDGET} per "
                        f"{EASYEDA_PRODUCTS_WINDOW:.0f}s); skipping checks (footprint unknown) until it frees up. "
                        f"Logged at most once per {EASYEDA_PRODUCTS_WINDOW:.0f}s."
                    )
                logger.debug(f"EasyEDA footprint check for {lcsc} skipped: request budget spent")
                return unknown_result, "budget"
            session = self._get_easyeda_products_session()
            try:
                # URL-encode the LCSC code for safety
                url = EASYEDA_COMPONENT_URL.format(lcsc=quote(lcsc, safe=''))

                response = await _sent("easyeda_products", session.get(url))

                # EasyEDA's rate-limit block is a bare CloudFront 403 (429 also counts). Retrying keeps
                # it going, so pause every footprint check instead. Not cached per part: the cooldown
                # covers it, and the part gets checked normally once it ends.
                if response.status_code in (403, 429):
                    pause = cooldown.trip()
                    challenge = response.challenge_type
                    logger.warning(
                        f"EasyEDA footprint check for {lcsc} got HTTP {response.status_code}"
                        f"{f' ({challenge})' if challenge else ''}; pausing footprint checks for {pause:.0f}s"
                    )
                    return unknown_result, "blocked"

                # 404 means no footprint exists
                if response.status_code == 404:
                    result: dict[str, Any] = {
                        "has_easyeda_footprint": False,
                        "easyeda_symbol_uuid": None,
                        "easyeda_footprint_uuid": None,
                    }
                    cooldown.record_success()
                    await self._record_live_footprint(lcsc, result)
                    return result, "checked"

                response.raise_for_status()
                data = without_surrogates(response.json())

                # Check response structure
                if data.get("success") is True:
                    # Symbol UUID is in result.uuid, footprint UUID is in packageDetail.uuid
                    result_data = data.get("result", {})
                    package_detail = result_data.get("packageDetail", {})
                    result = {
                        "has_easyeda_footprint": True,
                        "easyeda_symbol_uuid": result_data.get("uuid"),
                        "easyeda_footprint_uuid": package_detail.get("uuid") if package_detail else None,
                    }
                else:
                    # success: false means no footprint
                    result = {
                        "has_easyeda_footprint": False,
                        "easyeda_symbol_uuid": None,
                        "easyeda_footprint_uuid": None,
                    }

                cooldown.record_success()
                await self._record_live_footprint(lcsc, result)
                return result, "checked"

            except Exception as e:
                # Log the error for debugging, cache with shorter TTL to avoid hammering
                logger.warning(f"EasyEDA footprint check failed for {lcsc}: {type(e).__name__}: {e}")
                await self._cache_easyeda_result(lcsc, unknown_result, True)
                return unknown_result, "error"

    def _cleanup_easyeda_component_cache_unlocked(self) -> None:
        """Clean up expired entries if cache is too large. Must hold lock."""
        if len(self._easyeda_component_cache) > EASYEDA_CACHE_MAX_SIZE:
            now = time.time()
            expired = [
                k for k, (ts, _, is_err) in self._easyeda_component_cache.items()
                if now - ts > (EASYEDA_ERROR_CACHE_TTL if is_err else EASYEDA_CACHE_TTL)
            ]
            for k in expired:
                del self._easyeda_component_cache[k]

    async def _cache_easyeda_component_result(
        self, uuid: str, result: dict[str, Any] | ValueError, is_error: bool
    ) -> None:
        """Cache EasyEDA component result with lock protection."""
        async with self._get_easyeda_component_cache_lock():
            self._easyeda_component_cache[uuid] = (time.time(), result, is_error)
            self._cleanup_easyeda_component_cache_unlocked()

    def _cleanup_part_cache_unlocked(self) -> None:
        """Clean up expired part cache entries if cache is too large. Must hold lock."""
        if len(self._part_cache) >= int(PART_CACHE_MAX_SIZE * 0.9):
            now = time.time()
            # Remove expired entries
            expired = [
                k for k, (ts, _) in self._part_cache.items()
                if now - ts >= PART_CACHE_TTL
            ]
            for k in expired:
                del self._part_cache[k]

            # If still over max size, remove oldest entries
            if len(self._part_cache) > PART_CACHE_MAX_SIZE:
                sorted_keys = sorted(
                    self._part_cache.keys(),
                    key=lambda k: self._part_cache[k][0]  # Sort by timestamp
                )
                for k in sorted_keys[:len(self._part_cache) - PART_CACHE_MAX_SIZE]:
                    del self._part_cache[k]

    async def _cache_part_result(self, lcsc: str, result: dict[str, Any] | None) -> None:
        """Cache part result with lock protection."""
        async with self._get_part_cache_lock():
            self._part_cache[lcsc] = (time.time(), result)
            self._cleanup_part_cache_unlocked()

    async def get_easyeda_component(self, uuid: str) -> dict[str, Any]:
        """Fetch component symbol data from EasyEDA API.

        Args:
            uuid: EasyEDA symbol UUID (32-character hex string)

        Returns:
            Dict with component data including dataStr.shape array containing pin elements.

        Raises:
            ValueError: If UUID is invalid or API request fails.
        """
        if not uuid or not isinstance(uuid, str):
            raise ValueError("UUID is required")

        # Validate UUID format (32-char hex)
        uuid = uuid.strip()
        if not _UUID_PATTERN.match(uuid):
            raise ValueError("Invalid UUID format")

        # Check cache first
        now = time.time()
        async with self._get_easyeda_component_cache_lock():
            if uuid in self._easyeda_component_cache:
                timestamp, cached_result, is_error = self._easyeda_component_cache[uuid]
                ttl = EASYEDA_ERROR_CACHE_TTL if is_error else EASYEDA_CACHE_TTL
                if now - timestamp < ttl:
                    _count_upstream("easyeda_components", "cached")
                    if is_error:
                        raise cached_result  # Re-raise cached error
                    return cached_result  # type: ignore

        # Use semaphore to limit concurrent requests
        async with self._get_easyeda_semaphore():
            session = self._get_easyeda_session()
            try:
                url = EASYEDA_SYMBOL_URL.format(uuid=quote(uuid, safe=''))

                response = await _sent("easyeda_components", session.get(url))
                data = without_surrogates(response.json()) if response.status_code == 200 else None

                # EasyEDA answers a missing symbol with HTTP 200 and {"success": false, "code": 404}
                if response.status_code == 404 or (isinstance(data, dict) and data.get("code") == 404):
                    error = EasyEDAComponentNotFound(f"EasyEDA has no symbol {uuid}")
                    await self._cache_easyeda_component_result(uuid, error, True)
                    raise error
                response.raise_for_status()

                # Check response structure
                if not data.get("success"):
                    error = ValueError("Failed to fetch component data from EasyEDA")
                    logger.warning(f"EasyEDA API error for {uuid}: {data.get('message', 'Unknown error')}")
                    await self._cache_easyeda_component_result(uuid, error, True)
                    raise error

                result = data.get("result", {})
                if "dataStr" not in result:
                    logger.warning(f"EasyEDA symbol {uuid}: no dataStr (fields: {', '.join(sorted(result))[:200]})")
                    error = ValueError("Invalid EasyEDA response - missing dataStr")
                    await self._cache_easyeda_component_result(uuid, error, True)
                    raise error

                # Cache successful result
                await self._cache_easyeda_component_result(uuid, result, False)
                return result

            except ValueError:
                raise  # Don't retry validation errors
            except Exception as e:
                logger.warning(f"EasyEDA component fetch failed for {uuid}: {type(e).__name__}: {e}")
                error = ValueError("Failed to fetch component data from EasyEDA")
                await self._cache_easyeda_component_result(uuid, error, True)
                raise error

    def _build_search_params(
        self,
        query: str | None = None,
        category_id: int | None = None,
        subcategory_id: int | None = None,
        min_stock: int | None = None,
        library_type: str | None = None,
        package: str | None = None,
        manufacturer: str | None = None,
        packages: list[str] | None = None,
        manufacturers: list[str] | None = None,
        sort_by: Literal["quantity", "price"] | None = None,
        page: int = 1,
        limit: int = DEFAULT_PAGE_SIZE,
    ) -> dict[str, Any]:
        """Build search request parameters."""
        # Enforce valid limit range (1 to MAX_PAGE_SIZE)
        effective_limit = max(1, min(limit, MAX_PAGE_SIZE))
        params: dict[str, Any] = {
            "currentPage": page,
            "pageSize": effective_limit,
            "searchSource": "search",
        }

        # Sorting: quantity (highest first), price (cheapest first)
        if sort_by and sort_by in self._SORT_MODE_MAP:
            params["sortMode"] = self._SORT_MODE_MAP[sort_by]
            params["sortASC"] = "ASC" if sort_by == "price" else "DESC"

        # Keyword search
        if query:
            params["keyword"] = query

        # Category filtering (requires searchType: 3)
        if category_id:
            cat = self._get_category(category_id)
            if cat:
                params["firstSortId"] = category_id
                params["firstSortName"] = cat["name"]
                params["searchType"] = 3

        # Subcategory filtering
        if subcategory_id:
            result = self._get_subcategory(subcategory_id)
            if result:
                parent_cat_id, sub = result
                # Ensure parent category is set
                if not category_id:
                    parent_cat = self._get_category(parent_cat_id)
                    if parent_cat:
                        params["firstSortId"] = parent_cat_id
                        params["firstSortName"] = parent_cat["name"]
                        params["searchType"] = 3
                params["secondSortId"] = subcategory_id
                params["secondSortName"] = sub["name"]

        # Stock filtering
        if min_stock is not None:
            params["startStockNumber"] = min_stock

        # Library type filtering
        if library_type:
            if library_type == "basic":
                params["componentLibraryType"] = "base"
            elif library_type == "extended":
                params["componentLibraryType"] = "expand"
            elif library_type == "preferred":
                params["preferredComponentFlag"] = True
            elif library_type == "no_fee":
                # Handled in search() with two sequential API calls (basic + preferred)
                pass

        # Package filtering (single or multi-select)
        if packages:
            # Multi-select: OR filter across multiple packages
            params["componentSpecificationList"] = packages
        elif package:
            params["componentSpecification"] = package

        # Manufacturer filtering (single or multi-select) with alias resolution
        if manufacturers:
            # Multi-select: OR filter across multiple manufacturers
            params["componentBrandList"] = self._resolve_manufacturers(manufacturers)
        elif manufacturer:
            params["componentBrand"] = self._resolve_manufacturer(manufacturer)

        return params

    def _transform_part(self, item: dict[str, Any], slim: bool = True, with_prices: bool = False) -> dict[str, Any]:
        """Transform API response to our format. with_prices keeps the price tiers in a slim part."""
        # Get price from the first tier; full details retain every stated price tier.
        # `or []` guards against componentPrices being present-but-null (API returns null
        # for some parts) — otherwise len()/indexing raises on None. Tier dicts keep
        # bracket access on purpose: a malformed tier should fail loud, not degrade silently.
        prices = item.get("componentPrices") or []
        price = prices[0]["productPrice"] if prices else None

        # Map library type: preferred parts have componentLibraryType=expand but
        # preferredComponentFlag=True — they have no assembly fee (same as basic)
        lib_type = item.get("componentLibraryType", "")
        is_preferred = item.get("preferredComponentFlag", False)
        if is_preferred:
            library_type = "preferred"
        elif lib_type == "base":
            library_type = "basic"
        elif lib_type == "expand":
            library_type = "extended"
        else:
            library_type = lib_type

        # Note: API returns firstSortName as subcategory, secondSortName as category
        stock = item.get("stockCount")
        package = english_package(item.get("componentSpecificationEn"))
        subcategory = item.get("firstSortName")
        category = item.get("secondSortName")
        # Get subcategory_id from API or lookup by name
        subcategory_id = item.get("firstSortId")
        if not subcategory_id and subcategory:
            subcategory_id = self._subcategory_name_map.get(subcategory.lower())
        result: dict[str, Any] = {
            "lcsc": item.get("componentCode"),
            "model": item.get("componentModelEn"),
            "manufacturer": item.get("componentBrandEn"),
            "package": package,
            "stock": stock,
            "price": round(price, 4) if price is not None else None,
            "library_type": library_type,
            "preferred": item.get("preferredComponentFlag", False),
            "category": category,
            "subcategory": subcategory,
            "subcategory_id": subcategory_id,
            "mounting_type": detect_mounting_type(package, category=category, subcategory=subcategory),
        }
        if pcba := pcba_type_from_item(item):
            result["pcba_type"] = pcba

        if not any(item.get(k) for k in ("dataManualUrl", "dataManualFileAccessIdUrl", "dataManualOfficialLink")):
            result["no_datasheet"] = True

        # Include key specs in slim mode
        # All attributes as a dict for compatibility checking and display
        attrs = item.get("attributes") or []  # Handle null/None
        result["specs"] = {
            a.get("attribute_name_en"): a.get("attribute_value_name")
            for a in attrs
            if a.get("attribute_name_en")
        }

        if not slim:
            # Full details
            if not result["specs"]:
                result["description"] = item.get("describe")
                result["specs_note"] = ("LCSC lists no specs for this part, so searches with spec filters "
                                        "leave it out; check it against the datasheet.")
            elif note := catalog_gap_note(subcategory, result["specs"]):
                result["specs_note"] = note
            result["min_order"] = item.get("minPurchaseNum")
            result["reel_qty"] = item.get("encapsulationNumber")
            # LCSC's datasheet link is a viewer page, and some parts have none (empty or null);
            # JLCPCB's own copy is a direct PDF behind a link that expires (see datasheet_pdf_link)
            result["datasheet"] = listed_link(item.get("dataManualUrl")) or None
            pdf_url, pdf_expires = datasheet_pdf_link(item.get("dataManualFileAccessIdUrl"))
            # JLCPCB has no PDF for some parts (TPS61023DRLR C919459) but lists the maker's link
            maker = item_maker_datasheet(item)
            if pdf_url:
                result["datasheet_pdf"] = pdf_url
                result["datasheet_pdf_expires"] = pdf_expires
            elif not maker and (own := jlcpcb_file_link(item)):
                # Its own unsigned copy (C5213), when no maker link is listed: it is on jlcpcb.com,
                # which may refuse plain downloaders, so the maker's link comes first, as before 0.10.15
                result["datasheet_pdf"] = own
            if maker:
                result["maker_datasheet"] = maker
            if not result.get("datasheet_pdf") and not maker:
                result["datasheet_note"] = ("JLCPCB has no datasheet PDF for this part; find it on the "
                                            "manufacturer's site by its part number.")
            # Missing or malformed for some parts; the product-detail URL works from the code.
            code = item.get("componentCode")
            result["lcsc_url"] = _lcsc_product_url(item.get("lcscGoodsUrl"), code)

        # Every stated price tier: full details, and a stock check of one LCSC code (a BOM line)
        if prices and (not slim or with_prices):
            result["prices"] = [
                {
                    "qty": f"{p['startNumber']}+",
                    "price": round(p["productPrice"], 4),
                }
                for p in prices
            ]

        result["data_source"] = {"kind": "live_lookup", "provider": "JLCPCB",
                                 "observed_at": datetime.now(timezone.utc).isoformat()}
        annotate_catalog(result)
        return result

    async def search(
        self,
        query: str | None = None,
        category_id: int | None = None,
        subcategory_id: int | None = None,
        min_stock: int = DEFAULT_MIN_STOCK,
        library_type: str | None = None,
        package: str | None = None,
        manufacturer: str | None = None,
        packages: list[str] | None = None,
        manufacturers: list[str] | None = None,
        sort_by: Literal["quantity", "price"] | None = None,
        page: int = 1,
        limit: int = DEFAULT_PAGE_SIZE,
        with_prices: bool = False,
    ) -> dict[str, Any]:
        """Search for components. with_prices adds each part's price tiers (prices)."""
        # Load categories if filtering by category/subcategory, or if we have a query
        # that might match a category name
        if category_id or subcategory_id or query:
            await self._ensure_categories()

        # Auto-match query to category if no category specified
        # e.g., "capacitor" -> category_id=2 (Capacitors)
        if query and not category_id and not subcategory_id:
            matched_category = self.match_category_by_name(query)
            if matched_category:
                category_id = matched_category
                query = None  # Use category filter instead of keyword

        # no_fee = basic + preferred, but the JLCPCB API can't OR these in one call.
        # Make two sequential requests and merge results.
        if library_type == "no_fee":
            shared = dict(
                query=query, category_id=category_id, subcategory_id=subcategory_id,
                min_stock=min_stock, package=package, manufacturer=manufacturer,
                packages=packages, manufacturers=manufacturers,
                sort_by=sort_by, page=page,
            )
            basic_limit = max(1, (limit + 1) // 2)
            pref_limit = max(1, limit // 2)
            basic_params = self._build_search_params(
                **shared, library_type="basic", limit=basic_limit,
            )

            # Sequential to respect rate limits (same hostname)
            basic_data = await self._request(JLCPCB_SEARCH_URL, basic_params)
            basic_info = (basic_data.get("data") or {}).get("componentPageInfo") or {}
            basic_total = basic_info.get("total") or 0
            if limit == 1:
                shared["page"] = max(1, page - basic_total)
            preferred_params = self._build_search_params(
                **shared, library_type="preferred", limit=pref_limit,
            )
            preferred_data = await self._request(JLCPCB_SEARCH_URL, preferred_params)
            pref_info = (preferred_data.get("data") or {}).get("componentPageInfo") or {}

            basic_items = basic_info.get("list") or []
            pref_items = pref_info.get("list") or []
            if limit == 1 and page <= basic_total:
                # The preferred response supplies its total; basic items come first.
                pref_items = []

            # Interleave basic and preferred so both types get fair representation
            seen: set[str] = set()
            items: list[dict[str, Any]] = []
            bi, pi = 0, 0
            while len(items) < limit and (bi < len(basic_items) or pi < len(pref_items)):
                if bi < len(basic_items):
                    lcsc = basic_items[bi].get("componentCode")
                    if lcsc and lcsc not in seen:
                        seen.add(lcsc)
                        items.append(basic_items[bi])
                    bi += 1
                if len(items) < limit and pi < len(pref_items):
                    lcsc = pref_items[pi].get("componentCode")
                    if lcsc and lcsc not in seen:
                        seen.add(lcsc)
                        items.append(pref_items[pi])
                    pi += 1

            pref_total = pref_info.get("total") or 0
            total = basic_total + pref_total
            if limit == 1:
                total_pages = total
                has_more = page < total
            else:
                total_pages = max(
                    (basic_total + basic_limit - 1) // basic_limit,
                    (pref_total + pref_limit - 1) // pref_limit,
                )
                has_more = page * basic_limit < basic_total or page * pref_limit < pref_total
            results = [self._transform_part(item, slim=True, with_prices=with_prices) for item in items]
        else:
            # Standard single-call path
            params = self._build_search_params(
                query=query, category_id=category_id, subcategory_id=subcategory_id,
                min_stock=min_stock, library_type=library_type, package=package,
                manufacturer=manufacturer, packages=packages, manufacturers=manufacturers,
                sort_by=sort_by, page=page, limit=limit,
            )

            response = await self._request(JLCPCB_SEARCH_URL, params)
            data = response.get("data") or {}
            page_info = data.get("componentPageInfo") or {}

            items = page_info.get("list") or []
            total = page_info.get("total") or 0

            results = [self._transform_part(item, slim=True, with_prices=with_prices) for item in items]

            total_pages = (total + limit - 1) // limit if limit > 0 else 0
            has_more = page * limit < total

        return {
            "results": results,
            "page": page,
            "per_page": limit,
            "total": total,
            "total_pages": total_pages,
            "has_more": has_more,
        }

    async def get_part(self, lcsc: str, answered: asyncio.Event | None = None) -> dict[str, Any] | None:
        """Get full details for a specific part, including EasyEDA footprint availability.

        Results are cached for 1 hour to reduce API calls. Stock/price changes
        are infrequent enough that this is acceptable for most use cases.
        """
        # Normalize LCSC code to uppercase (e.g., c20917 -> C20917)
        lcsc = lcsc.strip().upper()

        # Validate LCSC code format (C followed by digits)
        if not lcsc or not lcsc.startswith("C") or not (lcsc[1:].isascii() and lcsc[1:].isdigit()):
            return None

        # Check cache first
        now = time.time()
        cached: tuple[float, dict[str, Any] | None] | None = None
        async with self._get_part_cache_lock():
            entry = self._part_cache.get(lcsc)
            # A cached part whose datasheet_pdf link is about to expire is fetched again for a new link
            if entry is not None and now - entry[0] < PART_CACHE_TTL and not _pdf_link_expiring(entry[1], now):
                cached = entry
        if cached is not None:
            _count_upstream("jlcpcb", "cached")
            if answered is not None:  # JLCPCB's answer is in hand: an EasyEDA re-check below isn't JLCPCB's delay
                answered.set()
            timestamp, cached_result = cached
            if cached_result is not None and cached_result.get("has_easyeda_footprint") is None:
                # The footprint was unknown when this part was cached (EasyEDA error or rate limit).
                # Re-check it through the footprint cache rather than serving the unknown for the
                # rest of the part's TTL; the part keeps its timestamp so stock/price age as before.
                easyeda_info = await self.check_easyeda_footprint(lcsc)
                if easyeda_info["has_easyeda_footprint"] is not None:
                    cached_result = {**cached_result, **easyeda_info}
                    async with self._get_part_cache_lock():
                        if self._part_cache.get(lcsc, (None,))[0] == timestamp:
                            self._part_cache[lcsc] = (timestamp, cached_result)
            return cached_result

        # Search for the exact part code
        params = {
            "keyword": lcsc,
            "currentPage": 1,
            "pageSize": 10,
            "searchSource": "search",
        }

        response = await self._request(JLCPCB_SEARCH_URL, params)
        if answered is not None:  # JLCPCB has answered: a caller waiting on it stops counting (server._live_within)
            answered.set()
        data = response.get("data", {})
        component_info = data.get("componentPageInfo") or {}
        items = component_info.get("list") or []

        # Find exact match
        for item in items:
            if item.get("componentCode") == lcsc:
                result = self._transform_part(item, slim=False)
                # JLCPCB lists no datasheet for 18% of parts and no specs for some; LCSC often has both
                if (not result.get("datasheet_pdf") and not result.get("maker_datasheet")) or not result.get("specs"):
                    apply_lcsc_fallback(result, await self.lcsc_product(lcsc))
                # Add EasyEDA footprint availability
                easyeda_info = await self.check_easyeda_footprint(lcsc)
                result.update(easyeda_info)
                # Cache the result
                await self._cache_part_result(lcsc, result)
                return result

        # Cache negative result (part not found)
        await self._cache_part_result(lcsc, None)
        return None

    async def datasheet_pdf_url(self, lcsc: str) -> str | None:
        """The link the /mcp/datasheet/<lcsc> redirect gives, in the order a live reply prefers:
        JLCPCB's PDF, signed and valid for at least PDF_LINK_MIN_REMAINING; else the maker's
        datasheet (maker_datasheet: item_maker_datasheet); else JLCPCB's own unsigned file
        (jlcpcb_file_link); else LCSC's PDF (apply_lcsc_fallback's, only on an LCSC host). None if the
        part or all four aren't found. Never a link taken from the request.

        Reuses a link from the part cache or an earlier redirect; otherwise makes one JLCPCB search
        request (never EasyEDA, unlike get_part), and one to LCSC when JLCPCB lists neither PDF nor
        maker link. Beyond DATASHEET_BURST at once a visit waits for its slot, up to
        DATASHEET_MAX_WAIT seconds (raises DatasheetLinkBusy beyond it). Simultaneous visits for
        a part share one request. JLCPCB errors raise ValueError (JLCPCBUnavailable), as elsewhere.
        """
        lcsc = lcsc.strip().upper()
        if not lcsc.startswith("C") or not (lcsc[1:].isascii() and lcsc[1:].isdigit()):
            return None
        found, url = await self._held_datasheet(lcsc)
        if found:
            return url
        task = self._datasheet_inflight.get(lcsc)
        if task is not None:
            url = await asyncio.shield(task)
            _count_upstream("jlcpcb", "cached")
            stats.count_datasheet_link("reused")
            return url
        task = asyncio.create_task(self._sign_datasheet(lcsc))
        self._datasheet_inflight[lcsc] = task

        def finished(done: asyncio.Task) -> None:
            self._datasheet_inflight.pop(lcsc, None)
            # A disconnected visitor doesn't cancel the shared request or leave an unread exception.
            if not done.cancelled():
                done.exception()

        task.add_done_callback(finished)
        return await asyncio.shield(task)

    async def _held_datasheet(self, lcsc: str) -> tuple[bool, str | None]:
        now = self._datasheet_clock()
        async with self._get_part_cache_lock():
            entry = self._part_cache.get(lcsc)
        part = entry[1] if entry else None
        if part and (url := _cached_datasheet(part, now)):
            _count_upstream("jlcpcb", "cached")
            stats.count_datasheet_link("reused")
            return True, url
        held = self._datasheet_links.get(lcsc)
        if held and (held[0] is None and now < held[1] or held[0] and held[1] - now >= PDF_LINK_MIN_REMAINING):
            _count_upstream("jlcpcb", "cached")
            stats.count_datasheet_link("reused")
            return True, held[0]
        return False, None

    async def _sign_datasheet(self, lcsc: str) -> str | None:
        now = self._datasheet_clock()
        spacing = 60 / DATASHEET_SIGNINGS_PER_MINUTE
        if self._datasheet_updated is not None:
            self._datasheet_tokens = min(float(DATASHEET_BURST),
                                        self._datasheet_tokens + max(0, now - self._datasheet_updated) / spacing)
        self._datasheet_updated = now
        delay = max(0.0, (1 - self._datasheet_tokens) * spacing)
        if delay > DATASHEET_MAX_WAIT:
            _count_upstream("jlcpcb", "rate_limited")
            wait = max(1, math.ceil(delay - DATASHEET_MAX_WAIT))
            raise DatasheetLinkBusy(
                f"This server signs at most {DATASHEET_SIGNINGS_PER_MINUTE} new datasheet links a minute for all "
                f"users; try again in {wait}s. A datasheet_pdf link a live jlc_get_part reply gave in the last "
                f"{(PDF_LINK_SECONDS - PDF_LINK_MIN_REMAINING) // 60} minutes opens without one.", retry_after=wait)
        # Reserve before awaiting: negative tokens are the slots already promised to other visits.
        self._datasheet_tokens -= 1
        if delay:
            await self._datasheet_sleep(delay)
            found, url = await self._held_datasheet(lcsc)
            if found:
                # The reserved slot went unused (for example, get_part refreshed this link).
                self._datasheet_tokens = min(float(DATASHEET_BURST), self._datasheet_tokens + 1)
                return url
        stats.count_datasheet_link("signed")
        if delay:
            stats.count_datasheet_link("waited")
        response = await self._request(JLCPCB_SEARCH_URL, {
            "keyword": lcsc, "currentPage": 1, "pageSize": 10, "searchSource": "search",
        })
        items = ((response.get("data") or {}).get("componentPageInfo") or {}).get("list") or []
        item = next((i for i in items if i.get("componentCode") == lcsc), None)
        now = self._datasheet_clock()
        url, _ = datasheet_pdf_link((item or {}).get("dataManualFileAccessIdUrl"), now=now)
        if url:
            valid_until = _signed_url_expiry(url) or now
        else:  # no PDF on JLCPCB's storage (TPS61023DRLR C919459): what the live reply gives instead
            url = await self._unsigned_datasheet(lcsc, item) if item else None
            valid_until = now + (DATASHEET_UNSIGNED_TTL if url else DATASHEET_MISSING_TTL)
        if len(self._datasheet_links) >= DATASHEET_LINK_CACHE_MAX:
            self._datasheet_links = {k: v for k, v in self._datasheet_links.items() if v[1] > now}
            while len(self._datasheet_links) >= DATASHEET_LINK_CACHE_MAX:
                self._datasheet_links.pop(next(iter(self._datasheet_links)))
        self._datasheet_links[lcsc] = (url, valid_until)
        return url

    async def _unsigned_datasheet(self, lcsc: str, item: dict[str, Any]) -> str | None:
        """For a JLCPCB item without a signed PDF, the link a live reply gives instead: the maker's
        (maker_datasheet), else JLCPCB's own unsigned copy (on jlcpcb.com, which may refuse plain
        downloaders), else LCSC's PDF (asking LCSC, as get_part does), if it is on an LCSC host."""
        if maker := item_maker_datasheet(item):
            return maker
        if own := jlcpcb_file_link(item):
            return own
        pdf = lcsc_datasheet_pdf(await self.lcsc_product(lcsc))
        return pdf if pdf and _on_lcsc(pdf) else None

    def _cache_footprint_pads(self, uuid: str, fetched_at: float, pads: list[dict[str, Any]]) -> None:
        cache = self._footprint_pads_cache
        cache.pop(uuid, None)  # re-insert at the end: the dict's order is oldest first
        cache[uuid] = (fetched_at, pads)
        while len(cache) > EASYEDA_PADS_CACHE_MAX_SIZE:
            cache.pop(next(iter(cache)))

    async def footprint_pads(self, uuid: str) -> tuple[list[dict[str, Any]] | None, str]:
        """An EasyEDA footprint's pads for land checks, and how they were found.

        Status: "cached" / "stored" / "seeded" / "fetched" (pads, possibly [] when EasyEDA has none),
        or "budget" / "cooldown" / "blocked" / "error" / "invalid" (pads None: not compared).
        Memory, then the newer of the store (live fetches, on the volume) and the seed (pads.csv in
        components.db), then one /api/components request within the land budget. A footprint we
        have is never fetched again here, whatever its age: refreshing is scripts/build_easyeda_pads.py's job.
        """
        if not uuid or not _UUID_PATTERN.match(uuid):
            return None, "invalid"
        now = time.time()
        cached = self._footprint_pads_cache.get(uuid)
        if cached is not None:
            _count_upstream("easyeda_pads", "cached")
            return cached[1], "cached"
        stored = self._easyeda_store.get_pads(uuid) if self._easyeda_store is not None else None
        seeded = None
        if self._easyeda_pads_seed is not None:
            try:
                seeded = await run_db(LOOKUP_POOL, self._easyeda_pads_seed, uuid)
            except Exception as e:  # the seed is an optimization; a broken one must not break lookups
                logger.warning(f"EasyEDA pads seed lookup failed for {uuid}: {type(e).__name__}: {e}")
        if stored is not None or seeded is not None:
            (pads, fetched_at), status = max(
                ((answer, status) for answer, status in ((stored, "stored"), (seeded, "seeded")) if answer),
                key=lambda pair: pair[0][1])
            self._cache_footprint_pads(uuid, fetched_at, pads)
            _count_upstream("easyeda_pads", "cached")
            return pads, status
        cooldown = self._easyeda_land_cooldown
        if cooldown.active:
            _count_upstream("easyeda_pads", "rate_limited")
            return None, "cooldown"
        async with self._get_easyeda_semaphore():
            if cooldown.active:  # a block may have started while this call was queued
                _count_upstream("easyeda_pads", "rate_limited")
                return None, "cooldown"
            if not self._easyeda_land_budget.try_acquire():
                _count_upstream("easyeda_pads", "rate_limited")
                if self._easyeda_land_budget.report_due():
                    logger.warning(
                        f"EasyEDA land-check budget spent ({EASYEDA_LAND_BUDGET} footprint fetches per "
                        f"{EASYEDA_LAND_WINDOW:.0f}s); comparing only stored footprints until it frees up.")
                return None, "budget"
            try:
                response = await _sent("easyeda_pads", self._get_easyeda_land_session().get(
                    EASYEDA_SYMBOL_URL.format(uuid=quote(uuid, safe=""))))
                if response.status_code in (403, 429):
                    pause = cooldown.trip()
                    logger.warning(f"EasyEDA footprint fetch for {uuid} got HTTP {response.status_code}; "
                                   f"pausing land checks for {pause:.0f}s")
                    return None, "blocked"
                data = without_surrogates(response.json()) if response.status_code == 200 else None
                if response.status_code == 404 or (isinstance(data, dict) and data.get("code") == 404):
                    pads: list[dict[str, Any]] = []  # EasyEDA has no such footprint
                else:
                    response.raise_for_status()
                    if not isinstance(data, dict) or not data.get("success"):
                        logger.warning(f"EasyEDA footprint fetch for {uuid}: unexpected reply {str(data)[:200]}")
                        return None, "error"
                    footprint = parse_easyeda_footprint(data.get("result") or {})
                    pads = footprint["pads"] if footprint else []
            except Exception as e:
                logger.warning(f"EasyEDA footprint fetch for {uuid} failed: {type(e).__name__}: {e}")
                return None, "error"
        cooldown.record_success()
        self._cache_footprint_pads(uuid, now, pads)
        if self._easyeda_store is not None:
            self._easyeda_store.put_pads(uuid, pads, fetched_at=now)
        return pads, "fetched"

    async def _footprint_uuid(self, part: dict[str, Any], now: float) -> str | None:
        """A part's EasyEDA footprint UUID from the part itself, the store or the seed (never
        /api/products: a land check must not spend that endpoint's small budget)."""
        if uuid := part.get("easyeda_footprint_uuid"):
            return uuid
        lcsc = part.get("lcsc")
        stored = await self._stored_footprint(lcsc, now) if lcsc else None
        return (stored or {}).get("easyeda_footprint_uuid")

    async def _land_checks(self, original: dict[str, Any], window: list[dict[str, Any]]
                           ) -> tuple[dict[str, Any], str | None]:
        """Compare each window part's footprint pads with the original's; sets part["land"].

        Returns the stage report and the original's pad 1 (for land_rank). Distinct footprints are fetched in waves of the EasyEDA
        concurrency limit; after a 403/429 the rest come back as cooldown without a request.
        """
        now = time.time()
        stage: dict[str, Any] = {"requested": True, "checked": 0, "fits": 0, "fits_turned": 0,
                                 "pin1_moved": 0, "no_fit": 0, "unknown": 0, "limit": EASYEDA_LAND_MAX_CHECKS}
        original_uuid = await self._footprint_uuid(original, now)
        uuids = [await self._footprint_uuid(part, now) for part in window]
        fetched: dict[str, tuple[list[dict[str, Any]] | None, str]] = {}
        wanted = list(dict.fromkeys(u for u in [original_uuid, *uuids] if u))
        for i in range(0, len(wanted), EASYEDA_CONCURRENT_LIMIT):
            wave = wanted[i:i + EASYEDA_CONCURRENT_LIMIT]
            for uuid, answer in zip(wave, await asyncio.gather(*[self.footprint_pads(u) for u in wave])):
                fetched[uuid] = answer
        original_pads = fetched.get(original_uuid, (None, ""))[0] if original_uuid else None
        if not original_pads:
            stage["original"] = ("no known EasyEDA footprint" if not original_uuid else
                                 "footprint has no pads" if original_pads == [] else
                                 "footprint couldn't be fetched")
            stage["unknown"] = len(window)
            for part in window:
                part["land"] = None
            return stage, None
        pin1 = first_pad(original_pads)
        reasons: dict[str, int] = {}
        for part, uuid in zip(window, uuids):
            pads, status = fetched.get(uuid, (None, "")) if uuid else (None, "")
            land = compare_land(original_pads, pads) if pads else None
            if land is None:
                reason = ("no_footprint_id" if not uuid else "no_pads" if pads == [] else
                          "too_many_pads" if pads else status or "error")
                reasons[reason] = reasons.get(reason, 0) + 1
                stage["unknown"] += 1
                part["land"] = None
                continue
            stage["checked"] += 1
            rank = land_rank(land, pin1)
            stage["no_fit" if rank == 0 else "pin1_moved" if rank == 2 else
                  "fits_turned" if rank == 3 else "fits"] += 1
            part["land"] = land
        if reasons:
            stage["unknown_reasons"] = reasons
        stage["fetched"] = sum(1 for _, status in fetched.values() if status == "fetched")
        return stage, pin1

    def _alternative_search_params(self, original: dict[str, Any], *, limit: int, min_stock: int,
                                   same_package: bool, footprint_filter: bool) -> dict[str, Any]:
        """find_alternatives' live search: the part's subcategory with its primary value, or its maker
        for a type without rules."""
        subcategory_name = original.get("subcategory")
        rules = COMPATIBILITY_RULES.get(subcategory_name) if subcategory_name else None
        is_supported = rules is not None
        primary_attr = rules.get("primary") if rules else None
        primary_value = original.get("specs", {}).get(primary_attr) if primary_attr else None

        # Build search params - fetch extra for filtering
        # Higher multiplier when same_package=True since we post-filter by package
        # (need more candidates to find matching package variants)
        search_multiplier = 5 if is_supported else 3
        if same_package:
            search_multiplier = 10  # More candidates for package filtering
        search_params: dict[str, Any] = {
            "min_stock": min_stock,
            "sort_by": "quantity",  # Best availability first
            "limit": limit * search_multiplier + (20 if footprint_filter else 0),
            "library_type": "all",  # Don't filter here - let scoring prioritize
        }

        # Add primary spec as query for more relevant results
        # Skip generic/unhelpful values that return no results
        GENERIC_VALUES = {"Others", "Other", "-", "N/A", "None", ""}
        if primary_value and primary_value not in GENERIC_VALUES:
            search_params["query"] = primary_value
        elif not is_supported:
            # For unsupported categories with generic primary values,
            # use manufacturer to find similar parts from same vendor
            # (e.g., find other ESP32 variants from Espressif)
            manufacturer = original.get("manufacturer")
            if manufacturer:
                search_params["manufacturer"] = manufacturer

        subcategory_id = self.get_subcategory_id_by_name(subcategory_name) if subcategory_name else None
        if subcategory_id:
            search_params["subcategory_id"] = subcategory_id
        return search_params

    async def _snapshot_original(self, lcsc: str) -> dict[str, Any] | None:
        """The snapshot's copy of a part, so find_alternatives can start its search beside the live
        lookup; None without a database or when the snapshot doesn't list it."""
        if self._snapshot_part is None:
            return None
        try:
            return await run_db(LOOKUP_POOL, self._snapshot_part, lcsc.strip().upper())
        except (OSError, sqlite3.Error):
            logger.warning("Snapshot lookup for alternatives failed", exc_info=True)
            return None

    async def find_alternatives(
        self,
        lcsc: str,
        min_stock: int = DEFAULT_MIN_STOCK,
        same_package: bool = False,
        library_type: str | None = None,
        has_easyeda_footprint: bool | None = None,
        limit: int = 10,
        board_quantity: int = 1,
        placements_per_board: int = 1,
        land_compatible: bool = False,
    ) -> dict[str, Any]:
        """Find alternative parts similar to a given component.

        Checks catalog primary, must-match and same-or-better rules. Missing required matches
        are listed separately as unverified_alternatives; unchecked requirements need manual review.
        For unsupported subcategories, returns similar_parts for manual comparison.

        Args:
            lcsc: LCSC part code to find alternatives for (e.g., "C2557")
            min_stock: Minimum stock for alternatives (default: DEFAULT_MIN_STOCK)
            same_package: If True, only return parts with the same package size
            library_type: Filter by library type ("basic", "preferred", "no_fee", "extended")
                          Use "no_fee" to find basic/preferred alternatives for extended parts.
            has_easyeda_footprint: If True, only return parts with EasyEDA footprints.
                                   If False, only parts without footprints.
                                   If None (default), don't filter by footprint.
                                   Note: filtering is slower as it checks each part.
            limit: Maximum entries per verified/unverified list (default: 10, max: 50)
            board_quantity: Boards in the order for savings (default: 1, max MAX_ORDER_QUANTITY)
            placements_per_board: Placements of the original per board (default: 1, max MAX_ORDER_QUANTITY)
            land_compatible: Compare the top EASYEDA_LAND_MAX_CHECKS candidates' EasyEDA footprint
                             pads with the original's (land.py) and list the best fits first

        Returns:
            Dict with original part info, alternatives (verified compatible), and
            similar_parts (for unsupported categories requiring manual verification).
        """
        if not re.fullmatch(r"C[0-9]+", lcsc.strip(), re.IGNORECASE):
            return {"error": "lcsc must be an LCSC C-code (e.g., C6186); use jlc_get_part(mpn=...) to find the code for an MPN"}
        if board_quantity < 1 or placements_per_board < 1:
            return {"error": "board_quantity and placements_per_board must be positive integers"}
        if board_quantity > MAX_ORDER_QUANTITY or placements_per_board > MAX_ORDER_QUANTITY:
            return {"error": f"board_quantity and placements_per_board must be at most {MAX_ORDER_QUANTITY:,} each"}

        # Validate and cap limit
        effective_limit = max(1, min(limit, MAX_ALTERNATIVES))
        effective_min_stock = max(0, min_stock)

        # Ensure categories are loaded for subcategory lookup
        await self._ensure_categories()

        def search_params_for(part: dict[str, Any]) -> dict[str, Any]:
            return self._alternative_search_params(
                part, limit=effective_limit, min_stock=effective_min_stock, same_package=same_package,
                footprint_filter=has_easyeda_footprint is not None)

        early: asyncio.Task[dict[str, Any]] | None = None
        early_params: dict[str, Any] | None = None
        if (snapshot := await self._snapshot_original(lcsc)) is not None:
            early_params = search_params_for(snapshot)
            early = asyncio.create_task(self.search(**early_params))
        try:
            # Get the original part details (includes EasyEDA info)
            original = await self.get_part(lcsc)
            if not original:
                return {"error": f"Part {lcsc.strip().upper()} not found"}
            search_params = search_params_for(original)
            if early is not None and search_params == early_params:
                result = await early
            else:
                result = await self.search(**search_params)
        finally:
            if early is not None:
                early.cancel()
                await asyncio.gather(early, return_exceptions=True)

        # Check if category is supported for compatibility checking
        subcategory_name = original.get("subcategory")
        rules = COMPATIBILITY_RULES.get(subcategory_name) if subcategory_name else None
        is_supported = rules is not None
        primary_attr = rules.get("primary") if rules else None
        primary_value = original.get("specs", {}).get(primary_attr) if primary_attr else None
        subcategory_id = search_params.get("subcategory_id")

        # Note: We don't pass package to search anymore - we do fuzzy post-filtering
        # This allows matching variants like CASE-B-3528-21(mm) vs CASE-B-3528-19(mm)

        retrieved = result.get("results", [])
        # search() caps a page at MAX_PAGE_SIZE, so report the limit the request actually ran with
        live_limit = max(1, min(search_params["limit"], MAX_PAGE_SIZE))
        stages: dict[str, Any] = {
            "retrieval": {"live_search": {
                "retrieved": len(retrieved), "limit": live_limit,
                "hit_limit": len(retrieved) >= live_limit,
                "error": result.get("error"),
            }},
        }

        async def retrieve(source, callback, **kwargs):
            report = {"retrieved": 0, "limit": kwargs.get("limit", 500),
                      "hit_limit": False, "error": None}
            stages["retrieval"][source] = report
            try:
                parts = await run_db(COMPONENT_POOL, callback, **kwargs)
            except Exception as exc:
                logger.warning("Alternative source %s failed: %s", source, exc)
                # A fixed label: raw SQLite text ("database is locked", table names) stays in the log
                report["error"] = "retrieval_failed"
                return []
            report.update(retrieved=len(parts), hit_limit=len(parts) >= report["limit"],
                          **getattr(parts, "retrieval", {}))
            return parts

        # Filter out the original part
        original_lcsc = original.get("lcsc", "").upper()
        candidates = [
            p for p in result.get("results", [])
            if p.get("lcsc", "").upper() != original_lcsc
        ]

        # Filter by same package if requested (using fuzzy matching)
        package_filter = bool(same_package and original.get("package"))
        orig_pkg_normalized = _normalize_package_for_matching(original.get("package") or "")
        # "SOT-23-6", "SMD2020-4P", "SMD,8x2.8mm" name a footprint; "SMD" or "Plugin" alone doesn't
        specific_package = bool(re.search(r"\d", original.get("package") or ""))
        package_considered = len(candidates)
        if package_filter:
            candidates = [
                p for p in candidates
                if _normalize_package_for_matching(p.get("package", "")) == orig_pkg_normalized
            ]

        package_failed = package_considered - len(candidates)

        # The live search sees only the best-stocked parts with the primary value; for a part like a
        # 60V 83A MOSFET those are small-signal 60V parts that fail every check. Add database parts that
        # pass, picked in score order (no-fee first, then stock). Their stock is from the daily data.
        if is_supported and subcategory_id and self._alternative_candidates is not None:
            def passes(part: dict[str, Any]) -> bool:
                if part.get("lcsc", "").upper() == original_lcsc:
                    return False
                if package_filter and _normalize_package_for_matching(part.get("package", "")) != orig_pkg_normalized:
                    return False
                if primary_attr and not verify_primary_spec_match(original, part, primary_attr):
                    return False
                return is_compatible_alternative(original, part, subcategory_name or "")[0]

            live_codes = {p.get("lcsc") for p in candidates}
            candidates += [
                p for p in await retrieve(
                    "database", self._alternative_candidates,
                    original=original,
                    subcategory=subcategory_name,
                    subcategory_id=subcategory_id,
                    min_stock=effective_min_stock,
                    library_type=None if library_type == "no_fee" else library_type,
                    accept=passes,
                    limit=search_params["limit"],
                )
                if p.get("lcsc") not in live_codes
            ]

        # RF parts: the live search above only saw the original maker's best-stocked parts, so add every
        # maker's parts in the subcategory and check them against the original's frequency band
        frequency_check = None
        if not is_supported and subcategory_name in RF_BAND_SUBCATEGORIES:
            if subcategory_id and self._subcategory_parts is not None:
                live_codes = {p.get("lcsc") for p in candidates}
                candidates += [
                    p for p in await retrieve(
                        "rf_subcategory", self._subcategory_parts,
                        subcategory_id=subcategory_id,
                        min_stock=effective_min_stock,
                        library_type=None if library_type == "no_fee" else library_type,
                    )
                    if p.get("lcsc") not in live_codes and p.get("lcsc", "").upper() != original_lcsc
                    and not (package_filter
                             and _normalize_package_for_matching(p.get("package", "")) != orig_pkg_normalized)
                ]
            # Before the footprint checks and the limit, so both see the best-covering parts first
            frequency_check = check_candidates(original, candidates)
        elif (not is_supported and subcategory_id and specific_package
              and self._subcategory_parts is not None):
            # Other part types without rules: the live search above saw only the original maker's parts,
            # but drop-ins are often another maker's part in the same package (XINGLIGHT's WS2812B-2020,
            # UMW's TPS22917DBVR); add every maker's parts in the original's package
            live_codes = {p.get("lcsc") for p in candidates}
            candidates += [
                p for p in await retrieve(
                    "package_subcategory", self._subcategory_parts,
                    subcategory_id=subcategory_id,
                    min_stock=effective_min_stock,
                    library_type=None if library_type == "no_fee" else library_type,
                    limit=5000,
                )
                if p.get("lcsc") not in live_codes and p.get("lcsc", "").upper() != original_lcsc
                and _normalize_package_for_matching(p.get("package", "")) == orig_pkg_normalized
            ]

        # For SUPPORTED categories: verify primary spec matches and compatibility
        # For UNSUPPORTED categories: skip verification, just return similar_parts
        if package_filter:
            package_kept = [p for p in candidates
                            if _normalize_package_for_matching(p.get("package") or "") == orig_pkg_normalized]
            package_failed += len(candidates) - len(package_kept)
            candidates = package_kept
        compatible: list[dict[str, Any]] = []
        verification_info_map: dict[str, dict[str, Any]] = {}

        primary_stage = {"passed": 0, "failed": 0, "unknown": 0}
        spec_stage = {"passed": 0, "failed": 0, "unknown": 0}
        for part in candidates:
            if is_supported:
                if primary_attr and not verify_primary_spec_match(original, part, primary_attr):
                    primary_stage["failed"] += 1
                    continue
                is_compat, info = is_compatible_alternative(original, part, subcategory_name or "")
                primary_unknown = (not primary_attr or primary_attr in info.get("specs_unparseable", [])
                                   or primary_attr in info.get("unverified_requirements", []))
                primary_stage["unknown" if primary_unknown else "passed"] += 1
                spec_stage["failed" if not is_compat else
                           "unknown" if info.get("specs_unparseable") or info.get("unverified_requirements")
                           else "passed"] += 1
                if not is_compat:
                    continue
            else:
                primary_stage["unknown"] += 1
                spec_stage["unknown"] += 1
                info = {"specs_verified": [], "specs_unparseable": []}
            compatible.append(part)
            verification_info_map[part.get("lcsc", "")] = info
        stages.update(primary=primary_stage, specs=spec_stage)

        # Eligibility must precede the bounded footprint window. Keep extended fallback examples
        # separate: they can use only the budget left after all eligible candidates in the window.
        extended_pool = [p for p in compatible if p.get("library_type") == "extended"
                         and not verification_info_map[p.get("lcsc", "")].get("unverified_requirements")]
        allowed_libraries = {"no_fee": ("basic", "preferred"), "basic": ("basic",),
                             "preferred": ("preferred",), "extended": ("extended",)}.get(library_type)
        eligible = [p for p in compatible if not allowed_libraries or p.get("library_type") in allowed_libraries]
        stages["eligibility"] = {
            "library": {"passed": len(eligible), "failed": len(compatible) - len(eligible)},
            "package": {"applied": package_filter, "passed": len(candidates), "failed": package_failed},
        }
        compatible = eligible
        footprint_filter: dict[str, Any] | None = None
        footprint_stage = {"requested": has_easyeda_footprint, "checked": 0, "compatible": 0,
                           "incompatible": 0, "unknown": 0, "not_checked_cap": 0,
                           "eligible_checked": 0, "fallback_checked": 0}
        if has_easyeda_footprint is not None:
            max_easyeda_checks = min(effective_limit * 2, EASYEDA_MAX_FOOTPRINT_CHECKS)
            footprint_stage["limit"] = max_easyeda_checks
            statuses = []

            async def check_footprints(parts, budget, fallback=False):
                window = [p for p in parts[:budget] if p.get("lcsc")]
                # The window's seed answers in one database job, not one per part (_prefetched_seeds)
                token = _prefetched_seeds.set(await self._footprint_seeds([p["lcsc"] for p in window]))
                try:
                    checks = await asyncio.gather(*[self._check_easyeda_footprint(p["lcsc"]) for p in window])
                finally:
                    _prefetched_seeds.reset(token)
                footprint_stage["checked"] += len(window)
                footprint_stage["fallback_checked" if fallback else "eligible_checked"] += len(window)
                footprint_stage["not_checked_cap"] += max(0, len(parts) - budget)
                kept = []
                for part, (info, status) in zip(window, checks):
                    statuses.append(status)
                    has_fp = info.get("has_easyeda_footprint")
                    outcome = "unknown" if has_fp is None else (
                        "compatible" if has_fp == has_easyeda_footprint else "incompatible")
                    footprint_stage[outcome] += 1
                    if outcome == "compatible":
                        part.update(info)
                        kept.append(part)
                return kept

            compatible = await check_footprints(eligible, max_easyeda_checks)
            extended_verified = [p for p in compatible if p.get("library_type") == "extended"
                                 and not verification_info_map[p["lcsc"]].get("unverified_requirements")]
            if library_type == "no_fee" and not any(
                    not verification_info_map[p["lcsc"]].get("unverified_requirements") for p in compatible):
                extended_verified = await check_footprints(
                    extended_pool, max_easyeda_checks - footprint_stage["checked"], fallback=True)
            footprint_filter = self._footprint_filter_note(
                candidates=footprint_stage["checked"] + footprint_stage["not_checked_cap"],
                checked=footprint_stage["checked"], capped=footprint_stage["not_checked_cap"] > 0,
                statuses=statuses, unknown=footprint_stage["unknown"],
            )
        else:
            extended_verified = extended_pool
        extended_count = len(extended_verified)
        stages["footprints"] = footprint_stage

        # Score and rank alternatives
        min_price = min((p.get("price") for p in compatible if p.get("price")), default=None)
        scored: list[tuple[int, dict[str, Any], dict[str, int], dict[str, Any]]] = []
        for part in compatible:
            score, breakdown = score_alternative(part, original, min_price)
            verify_info = verification_info_map.get(part.get("lcsc", ""), {"specs_verified": [], "specs_unparseable": []})
            scored.append((score, part, breakdown, verify_info))

        # Part types without rules: parts in the original's package and family come first
        drop_ins = {} if is_supported else {
            part.get("lcsc", ""): note for part in compatible
            if (note := likely_drop_in(original, part, _normalize_package_for_matching(
                part.get("package") or "") == orig_pkg_normalized))
        }

        # Within each fee tier, prefer the original footprint for passives and crystals.
        def rank(item):
            score, part, _, _ = item
            coverage = part.get("frequency_coverage")
            if coverage:
                # RF: how much of the original's band a part covers comes before fee, stock and price
                return (COVERAGE_ORDER[coverage["status"]], coverage.get("share") or 0.0, score)
            if not is_supported:
                # Drop-ins, then parts in the original's package (any maker), then the rest
                return (part.get("lcsc", "") in drop_ins, specific_package
                        and _normalize_package_for_matching(part.get("package") or "") == orig_pkg_normalized, score)
            if prefer_same_package(subcategory_name or ""):
                return (
                    part.get("library_type") in ("basic", "preferred"),
                    _normalize_package_for_matching(part.get("package") or "") == orig_pkg_normalized,
                    score,
                )
            return (score,)

        unverified = [item for item in scored if item[3].get("unverified_requirements")]
        verified_scored = [item for item in scored if not item[3].get("unverified_requirements")]
        land_stage: dict[str, Any] | None = None
        if land_compatible:
            # The best-ranked candidates, more than are listed: a part just past the list's cut that
            # fits the original's pads (C225233 was 16th of 39 at limit=15) moves up
            window = [part for _, part, _, _ in heapq.nlargest(EASYEDA_LAND_MAX_CHECKS, verified_scored, key=rank)]
            land_stage, pin1 = await self._land_checks(original, window)
            land_stage["not_checked_cap"] = len(verified_scored) - len(window)
            spec_rank = rank

            def rank(item):  # noqa: F811 - same order, land fit first (unchecked parts rank as unknown)
                return (land_rank(item[1].get("land"), pin1), *spec_rank(item))
        top_scored = heapq.nlargest(effective_limit, verified_scored, key=rank)
        top_unverified = heapq.nlargest(effective_limit, unverified, key=rank)
        # A no-fee request that leaves nothing named only a count of the extended matches, so a BOM
        # sweep needed a second call per part to see them (C13564: 0 alternatives, 23 extended)
        extended_examples: list[dict[str, Any]] = []
        if library_type == "no_fee" and not top_scored and extended_verified:
            ext_min_price = min((p.get("price") for p in extended_verified if p.get("price")), default=None)
            ranked = heapq.nlargest(3, (
                (score_alternative(p, original, ext_min_price)[0], p, {}, {}) for p in extended_verified), key=rank)
            extended_examples = [
                {key: part.get(key) for key in ("lcsc", "model", "manufacturer", "package", "stock", "price")}
                for _, part, _, _ in ranked
            ]

        # Build response (different structure for supported vs unsupported)
        if is_supported:
            candidate_tiers = {}
            if top_scored and self._alternative_price_tiers is not None:
                try:
                    candidate_tiers = await run_db(
                        LOOKUP_POOL, self._alternative_price_tiers,
                        [part["lcsc"] for _, part, _, _ in top_scored],
                    )
                except Exception as exc:
                    logger.warning("Alternative price tiers lookup failed: %s", exc)
            response = build_response(
                original, top_scored, subcategory_name or "", primary_attr, primary_value, effective_limit,
                unverified_alternatives=top_unverified, library_type=library_type,
                extended_count=extended_count, board_quantity=board_quantity, placements_per_board=placements_per_board,
                extended_examples=extended_examples,
                candidate_price_tiers=candidate_tiers, price_tiers_as_of=self._price_tiers_as_of,
            )
        else:
            response = build_unsupported_response(
                original, top_scored, subcategory_name or "", primary_attr, effective_limit,
                frequency_check=frequency_check, drop_ins=drop_ins,
                extended_count=extended_count if library_type == "no_fee" else 0, extended_examples=extended_examples,
            )
        stages["output"] = {
            "limit_per_list": effective_limit,
            "alternatives_truncated": max(0, len(verified_scored) - len(top_scored)) if is_supported else 0,
            "unverified_alternatives_truncated": max(0, len(unverified) - len(top_unverified)) if is_supported else 0,
            "similar_parts_truncated": max(0, len(verified_scored) - len(top_scored)) if not is_supported else 0,
            "extended_examples_truncated": max(0, extended_count - len(extended_examples)) if extended_examples else 0,
        }
        if land_stage is not None:
            stages["land"] = land_stage
            response["summary"]["land_note"] = LAND_NOTE
        elif original.get("category") == "Connectors":
            response["summary"]["land_note"] = CONNECTOR_LAND_HINT
        response["summary"]["stages"] = stages
        if footprint_filter:
            response["summary"]["footprint_filter"] = footprint_filter
        await self._add_known_footprints(response)
        return response

    async def _add_known_footprints(self, response: dict[str, Any]) -> None:
        """has_easyeda_footprint on the returned parts where the seed or store already knows it.

        No EasyEDA request and no change to the ranking: the alternatives listed footprint
        availability only when the has_easyeda_footprint filter ran, so it took another call each.
        Parts the seed doesn't know are left without the field (the seed can't prove "none"). The
        seed answers are read in one database job (_prefetched_seeds): one each was up to 100
        queued jobs per call, ahead of everyone else's database calls.
        """
        now = time.time()
        parts = [part for key in ("alternatives", "unverified_alternatives", "similar_parts")
                 for part in response.get(key) or []]
        parts += response.get("summary", {}).get("extended_examples") or []
        parts = [part for part in parts if part.get("lcsc") and "has_easyeda_footprint" not in part]
        if not parts:
            return
        token = _prefetched_seeds.set(await self._footprint_seeds([part["lcsc"] for part in parts]))
        try:
            for part in parts:
                stored = await self._stored_footprint(part["lcsc"], now)
                if stored is not None and stored.get("has_easyeda_footprint") is not None:
                    part["has_easyeda_footprint"] = stored["has_easyeda_footprint"]
        finally:
            _prefetched_seeds.reset(token)

    def _footprint_filter_note(
        self, candidates: int, checked: int, capped: bool, statuses: list[str], unknown: int | None = None
    ) -> dict[str, Any] | None:
        """Explain how the has_easyeda_footprint filter was limited, or None if it wasn't."""
        blocked = sum(1 for s in statuses if s in ("blocked", "cooldown"))
        over_budget = sum(1 for s in statuses if s == "budget")
        failed = sum(1 for s in statuses if s == "error")
        if not capped and not blocked and not over_budget and not failed and not unknown:
            return None
        notes = []
        if capped:
            notes.append(
                f"Checked EasyEDA footprints for the top {checked} of {candidates} candidates "
                f"(at most min(2 * limit, {EASYEDA_MAX_FOOTPRINT_CHECKS}) per call), so more matching parts may exist."
            )
        if blocked:
            wait = max(1, round(self._easyeda_products_cooldown.remaining / 60))
            notes.append(
                f"{blocked} candidate(s) skipped: EasyEDA is rate-limiting footprint lookups "
                f"from this server. Try again in about {wait} min."
            )
        if over_budget:
            notes.append(
                f"{over_budget} candidate(s) skipped to stay under EasyEDA's rate limit. "
                f"Try again in about {round(EASYEDA_PRODUCTS_WINDOW / 60)} min."
            )
        if failed:
            notes.append(f"{failed} candidate(s) skipped: their EasyEDA footprint lookup failed.")
        other_unknown = (unknown or 0) - blocked - over_budget - failed
        if other_unknown > 0:
            notes.append(f"{other_unknown} candidate(s) skipped: footprint availability is unknown.")
        return {
            "candidates": candidates,
            "checked": checked,
            "unknown": unknown if unknown is not None else blocked + over_budget + failed,
            "note": " ".join(notes),
        }

    async def fetch_categories(self) -> list[dict[str, Any]]:
        """Fetch current categories and subcategories from JLCPCB API.

        Returns a list of categories, each with:
        - id: Category ID (componentSortKeyId)
        - name: Category name
        - count: Number of components
        - subcategories: List of subcategories with same structure
        """
        # Use searchType=3 to get category data in response
        params = {
            "currentPage": 1,
            "pageSize": 1,
            "searchSource": "search",
            "searchType": 3,
        }

        response = await self._request(JLCPCB_SEARCH_URL, params)
        data = response.get("data", {})
        sort_list = data.get("sortAndCountVoList", [])

        if not sort_list:
            return []

        categories = []
        for cat in sort_list:
            subcategories = []
            for sub in cat.get("childSortList") or []:
                subcategories.append({
                    "id": sub.get("componentSortKeyId"),
                    "name": sub.get("sortName"),
                    "count": sub.get("componentCount", 0),
                })

            categories.append({
                "id": cat.get("componentSortKeyId"),
                "name": cat.get("sortName"),
                "count": cat.get("componentCount", 0),
                "subcategories": subcategories,
            })

        return categories
