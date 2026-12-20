"""Configuration for PCB Parts MCP server."""

import ipaddress
import math
import os
import re
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlsplit

# Problems with settings (an invalid value, or a number out of range), each naming the
# variable and the value used instead; the server logs them at startup. A bad value no longer stops
# the server from importing this module.
CONFIG_WARNINGS: list[str] = []


def number_setting(name: str, default: int | float, minimum: int | float,
                   environ: Mapping[str, str] = os.environ, warnings: list[str] = CONFIG_WARNINGS,
                   maximum: int | float | None = None, clamp: bool = True) -> int | float:
    """The environment variable `name` as a number of default's type (int or float). Unset or blank:
    the default. Not a number (`1,000`, `1e3` for an int), not finite, or an integer past a float's
    range (about 1.8e308, either sign): the default, with a warning. Below minimum: minimum, and
    above maximum (if given): maximum, with a warning. With clamp=False, out-of-range values
    use the default instead."""
    raw = (environ.get(name) or "").strip()
    if not raw:
        return default
    kind = type(default)
    try:
        value = kind(raw)
    except ValueError:
        warnings.append(f"{name}={raw!r} isn't a{'n integer' if kind is int else ' number'}; using {default}")
        return default
    try:
        finite = math.isfinite(value)
    except OverflowError:  # an int past a float's range: math.isfinite converts it
        warnings.append(f"{name}={raw[:20]!r}... ({len(raw)} characters) is out of range; using {default}")
        return default
    if not finite:
        warnings.append(f"{name}={raw!r} isn't a finite number; using {default}")
        return default
    if value < minimum:
        fallback = minimum if clamp else default
        warnings.append(f"{name}={raw!r} is below {minimum}; using {fallback}")
        return fallback
    if maximum is not None and value > maximum:
        fallback = maximum if clamp else default
        warnings.append(f"{name}={raw!r} is above {maximum}; using {fallback}")
        return fallback
    return value


def datasheet_link_base_setting(environ: Mapping[str, str] = os.environ,
                                warnings: list[str] = CONFIG_WARNINGS) -> str:
    """An optional public URL or 'direct'; invalid settings use request-derived links."""
    raw = (environ.get("DATASHEET_LINK_BASE") or "").strip()
    if not raw or raw == "direct":
        return raw
    try:
        url = urlsplit(raw)
        if (url.scheme in ("http", "https") and url.hostname and url.port != 0
                and url.username is None and url.password is None and not any(c in raw for c in "?#\\")
                and not re.search(r"[\s\x00-\x1f\x7f]", raw) and "://" not in raw.split("://", 1)[-1]):
            return raw.rstrip("/")
    except ValueError:
        pass
    warnings.append("DATASHEET_LINK_BASE must be an http(s) base URL or 'direct'; using the request host")
    return ""


def address_networks_setting(name: str, environ: Mapping[str, str] = os.environ,
                             warnings: list[str] = CONFIG_WARNINGS
                             ) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    """Comma-separated IPv4/IPv6 addresses or CIDR networks. A bare IPv6 address stands for its /64
    (as the per-address cap counts IPv6 callers); an explicit prefix is kept, so /128 is one address.
    An IPv4-mapped IPv6 entry (::ffff:a.b.c.d, prefix 96 or more) is its IPv4 network. Empty entries
    are skipped. Warnings name an entry's position, never its text: an invalid entry is skipped,
    and one with host bits set past its prefix blocks its whole network."""
    networks = []
    for position, entry in enumerate((environ.get(name) or "").split(","), 1):
        if not (entry := entry.strip()):
            continue
        try:
            network = ipaddress.ip_network(entry, strict=False)
        except ValueError:
            warnings.append(f"{name}: entry {position} isn't an IP address or network; skipped")
            continue
        if "/" in entry and _host_bits_set(entry):
            warnings.append(f"{name}: entry {position} has host bits set past its prefix; "
                            "blocking the whole network")
        mapped = network.network_address.ipv4_mapped if network.version == 6 else None
        if mapped is not None and network.prefixlen >= 96:
            network = ipaddress.IPv4Network((mapped, network.prefixlen - 96))
        elif network.version == 6 and "/" not in entry:
            network = ipaddress.IPv6Network((network.network_address, 64), strict=False)
        networks.append(network)
    return tuple(networks)


def _host_bits_set(entry: str) -> bool:
    try:
        ipaddress.ip_network(entry)
    except ValueError:  # parsed without strict, so only host bits past the prefix fail here
        return True
    return False


# Recorded stock events, built offline from the gzipped JSONL files in data/history/.
STOCK_HISTORY_DB_PATH = Path(os.getenv("JLCPCB_HISTORY_DB_PATH", str(
    Path(os.getenv("JLCPCB_DATA_DIR", str(Path(__file__).resolve().parents[2] / "data")))
    / "stock_history.db"
)))

# Server settings
# Bind address for uvicorn. Set 127.0.0.1 or ::1 for localhost only, :: for every IPv6
# interface, or a specific IPv4/IPv6 address. Empty counts as unset (uvicorn would read "" as every
# IPv4 and IPv6 interface), like MCP_ALLOWED_HOSTS below.
HTTP_HOST = os.getenv("HTTP_HOST", "").strip() or "0.0.0.0"
HTTP_PORT = number_setting("HTTP_PORT", 8080, 1, maximum=65535)
DATASHEET_LINK_BASE = datasheet_link_base_setting()
# Optional application log, separate from stdout's per-request log. Docker keeps it on the cache volume.
LOG_PATH = os.getenv("LOG_PATH", "")
LOG_KEEP_DAYS = number_setting("LOG_KEEP_DAYS", 30, 1)
LOG_MAX_BYTES_PER_DAY = number_setting("LOG_MAX_BYTES_PER_DAY", 50_000_000, 1)
# Requests a rolling minute per address (IPv4) or /64 (IPv6), at least 1. HTTP requests, not tool
# calls: most clients send three per call, and a BOM tool loading a board at its normal pace sends
# 120-180 a minute (ordinary addresses were refused at the earlier 100 on 2026-11-19).
RATE_LIMIT_REQUESTS = number_setting("RATE_LIMIT_REQUESTS", 300, 1)
# The AI platforms' shared outbound addresses (platform_ranges.py) get this many requests a minute
# per address instead of RATE_LIMIT_REQUESTS: claude.ai and ChatGPT connectors call from them for
# many users at once. 1,000 (about 330 tool calls) is about half what the 1-CPU server is estimated to
# sustain for database-served calls (scripts/load_test.py, 2026-11-18: about 1,800 a minute with
# the CPU scaled to the VPS), so one busy platform address can't take the whole server. Never less
# than RATE_LIMIT_REQUESTS (RateLimitMiddleware._limit_for takes the larger).
PLATFORM_RATE_LIMIT = number_setting("PLATFORM_RATE_LIMIT", 1000, 1)
# /health answers 503 (unhealthy) while a database pool has had jobs waiting and started none for
# this long: a worker is stuck (queries have no timeout) and every database call queued behind it
# waits; at two minute checks in a row the server exits for Docker to restart it
# (server._exit_if_stuck). Far above any one query (an ordinary search takes up to 1 s on the VPS);
# a long queue that keeps moving never counts.
DB_STUCK_WAIT_SECONDS = number_setting("DB_STUCK_WAIT_SECONDS", 60.0, 1.0)
# Measurement only: a database job counts as having waited once its queue delay reaches this.
DB_WAIT_COUNTED_SECONDS = 0.1
# Measurement only: a database job that ran this long counts as slow (/mcp/stats db_jobs), by tool.
DB_SLOW_SECONDS = 1.0
# Anthropic's published outbound ranges (https://platform.claude.com/docs/en/api/ip-addresses, "will
# not change without notice"), comma-separated; set empty to give them the normal limit
ANTHROPIC_IP_RANGES = [r.strip() for r in os.getenv("ANTHROPIC_IP_RANGES", "160.79.104.0/21,153.61.208.0/20").split(",")
                       if r.strip()]
# OpenAI's ChatGPT connectors list (https://openai.com/chatgpt-connectors.json, which can change):
# docker-build.yml downloads it on every image build, and the copy in data/platform_ranges/ is the
# fallback. The server never downloads it. Set empty to give OpenAI's addresses the normal limit.
OPENAI_IP_RANGES_FILE = os.getenv("OPENAI_IP_RANGES_FILE", str(
    Path(__file__).resolve().parents[2] / "data" / "platform_ranges" / "openai-chatgpt-connectors.json")).strip()

# Hostnames allowed in the Host header. fastmcp 3.x DNS-rebinding protection defaults to
# localhost-only and 421s everything else — so a request arriving as Host: pcbparts.dev (passed
# through by the reverse proxy) is rejected while the localhost healthcheck still passes. Add the
# public domain here. (127.0.0.1/localhost/::1 and the bind host are always allowed by fastmcp.)
ALLOWED_HOSTS = [h.strip() for h in os.getenv("MCP_ALLOWED_HOSTS", "pcbparts.dev").split(",") if h.strip()] \
    or ["pcbparts.dev"]  # an explicitly-empty env var must not collapse to localhost-only (breaks prod)

# Origins allowed for browser-based clients. TLS terminates at the reverse proxy, so the app
# sees scheme http:// — a browser's `Origin: https://pcbparts.dev` then fails fastmcp's
# same-origin fallback (scheme mismatch → 403). Allowlist the public https origins explicitly.
# Server-side clients (Claude Code, claude.ai) send no Origin header and are unaffected.
ALLOWED_ORIGINS = [f"https://{h}" for h in ALLOWED_HOSTS]

DIRECTORY_MCP_PATH = "/mcp-design"

# JLCPCB API endpoints
JLCPCB_SEARCH_URL = "https://jlcpcb.com/api/overseas-pcb-order/v1/shoppingCart/smtGood/selectSmtComponentList"
JLCPCB_DETAIL_URL = "https://cart.jlcpcb.com/shoppingCart/smtGood/getComponentDetail"

# EasyEDA API endpoints
EASYEDA_COMPONENT_URL = "https://easyeda.com/api/products/{lcsc}/components"
EASYEDA_SYMBOL_URL = "https://easyeda.com/api/components/{uuid}"
EASYEDA_CACHE_TTL = 3600  # Cache symbol data (/api/components) for 1 hour
EASYEDA_FOOTPRINT_CACHE_TTL = 86400  # Footprint availability (/api/products) rarely changes: 24 hours
EASYEDA_ERROR_CACHE_TTL = 300  # Cache errors for 5 minutes to avoid hammering failing API
EASYEDA_REQUEST_TIMEOUT = 15.0  # Total budget for EasyEDA (non-critical). wafer>=0.2 enforces
# a session-level timeout= as the TOTAL budget across all retries+rotations (not per-attempt). 5s
# was too tight to work through an EasyEDA WAF challenge. Since 0.5.6 the footprint check
# (/api/products) makes a single attempt, because its 403s are rate-limit blocks that retries prolong;
# symbol fetches (/api/components) still retry within this budget.
EASYEDA_ATTEMPT_TIMEOUT = 5.0  # Per-attempt cap for /api/components so retries can fire inside the budget
EASYEDA_CACHE_MAX_SIZE = 10000  # Max cached entries to prevent unbounded memory growth
# /api/products is rate-limited per IP: measured at 24 requests, then a bare CloudFront 403 that clears
# in about 2 minutes (docs/ref-easyeda-api.md). Stay under it process-wide and back off on the first 403.
# EasyEDA allows about one /api/products request per 14.3s per IP, with a reserve of about 7
# (measured 2026-11-22; docs/ref-easyeda-api.md). N per rolling W never sends more than N + t*N/W
# in t seconds, so 5 per 75s (one per 15s, bursts of 5) stays under both.
EASYEDA_PRODUCTS_BUDGET = 5  # Max /api/products requests...
EASYEDA_PRODUCTS_WINDOW = 75.0  # ...per rolling window (seconds)
EASYEDA_COOLDOWN_BASE = 120.0  # Pause after a 403; doubles on each repeat block
EASYEDA_COOLDOWN_MAX = 1800.0  # Cap for the doubling pause (30 minutes)
EASYEDA_MAX_FOOTPRINT_CHECKS = 15  # Footprint checks per find_alternatives(has_easyeda_footprint=...) call
# find_alternatives(land_compatible=true) compares footprint pads (land.py). Pads come from
# /api/components/{footprint uuid}, which isn't the rate-limited /api/products path, but its own limit
# was never measured, so fetches are capped per call and per process and stop on the first 403/429.
# Footprint UUIDs come from the seed/store only: a land check never asks /api/products.
EASYEDA_LAND_MAX_CHECKS = 30  # Candidates compared per call (more than the default 10 listed)
EASYEDA_LAND_BUDGET = 60  # Max footprint fetches for land checks...
EASYEDA_LAND_WINDOW = 60.0  # ...per rolling window (seconds), process-wide
# EasyEDA edits footprints in place under the same UUID. The server keeps any pads it has
# (data/easyeda/pads.csv, then live fetches in the store); scripts/build_easyeda_pads.py --refresh-days
# re-fetches seeded footprints older than this.
EASYEDA_PADS_REFRESH_DAYS = 90
EASYEDA_PADS_CACHE_MAX_SIZE = 20000  # In-memory pad lists (a few hundred bytes each)
# Persistent footprint answers (docs/ref-easyeda-api.md). The store is a SQLite file that survives
# restarts and redeploys when it sits on a volume (the Docker image sets /app/cache/easyeda.db);
# unset means memory only. Only the server opens it (JLCPCBClient takes the path as an argument).
# "Has a footprint" answers are kept for good (EasyEDA edits records in place and keeps their
# UUIDs); "no footprint" answers are re-checked after EASYEDA_NOT_FOUND_TTL.
EASYEDA_STORE_PATH = os.getenv("EASYEDA_STORE_PATH", "")
EASYEDA_NOT_FOUND_TTL = 7 * 86400  # EasyEDA draws footprints for parts after they go on sale
# A seed row's "no footprint" (data/easyeda/footprints.csv, checked in bulk on the user's own
# machine): a run takes weeks, so at 7 days most of its answers would be stale on arrival and prod
# would ask EasyEDA again; the seed's own monthly refresh re-checks them instead
EASYEDA_SEED_NOT_FOUND_TTL = 90 * 86400
# jlc_get_pinout re-checks a part whose symbol UUID stopped working, unless /api/products named that
# same UUID this recently (asking again would get the same answer)
EASYEDA_RECHECK_INTERVAL = 3600
EASYEDA_CONCURRENT_LIMIT = 5  # Max concurrent EasyEDA requests to avoid rate limiting
EASYEDA_RATE_LIMIT = 0.1  # Min seconds between requests to EasyEDA
EASYEDA_RATE_JITTER = 0.05  # Random jitter added to rate limit

# Request settings
REQUEST_TIMEOUT = 30.0  # Total budget per JLCPCB call (wafer>=0.2 counts retries+rotations against
# it). 30s restores the pre-wafer-0.2 effective budget (10s *per attempt* × retries/rotations);
# with a 10s total, one slow attempt + retry exhausted the budget and live tools timed out.
# Per-attempt cap so one hung attempt can't consume the whole budget and starve rotations.
JLCPCB_ATTEMPT_TIMEOUT = 5.0
MAX_RETRIES = 3

JLCPCB_CONCURRENT_LIMIT = 10  # Max concurrent requests to JLCPCB API (prevents IP blocking)
# Threads for component catalog reads (db_worker.COMPONENT_POOL), each with its own read connection:
# searches run in SQLite with the GIL released, so they use one CPU each (60 heavy searches at once
# took 9.4 s on 3 threads, 8.0 on 4, 7.3 on 5, 2026-11-30). At most the container's CPUs; one less leaves
# a CPU for the event loop.
DB_WORKERS = number_setting("DB_WORKERS", 3, 1, maximum=16)
# A live lookup of one LCSC code (jlc_get_part, jlc_stock_check) that the daily snapshot can answer waits
# this long for JLCPCB, its wait for one of the slots above included, then gives the snapshot's row with a
# "JLCPCB is slow" note. Without a row it waits for JLCPCB as before. A slow spell on 2026-11-30 held such
# lookups for 30 s each, and behind them everyone else's.
LIVE_FALLBACK_SECONDS = number_setting("LIVE_FALLBACK_SECONDS", 10.0, 1.0)
DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100
MAX_SEARCH_OFFSET = 10_000  # jlc_search offset: 100 pages of 100
DEFAULT_MIN_STOCK = 10
MAX_ALTERNATIVES = 50
# jlc_find_alternatives' board_quantity and placements_per_board, each: an order total for 10**200
# boards overflowed a float (an internal error); a million each is far past any real order
MAX_ORDER_QUANTITY = 1_000_000
# jlc_get_parts: parts per call, and the matches listed for each MPN (its total counts them all)
GET_PARTS_MAX_ITEMS = 50
GET_PARTS_MAX_MATCHES = 10

# Max element counts for list-valued tool params (reject abusive payloads; well above real use)
MAX_LIST_PARAM_ITEMS = 50
MAX_MEASURE_ITEMS = 20
# Max request body size (MCP JSON-RPC calls are a few KB; guards against memory-amplification)
MAX_REQUEST_BODY_BYTES = 1_000_000


def clamp_limit(limit: int, hi: int) -> int:
    """Clamp a user-supplied result limit to [1, hi].

    Floors at 1: a negative limit reaches SQLite as an unbounded ``LIMIT -1`` (full-table
    fetch / DoS), and 0 is never useful. Upper-bounds at ``hi``.
    """
    return max(1, min(int(limit), hi))

# LCSC's product data, read when JLCPCB lists no datasheet or no specs for a part (9 of 12 such parts
# sampled 2026-11-04 had an LCSC PDF). One request per part per PART_CACHE_TTL at most.
LCSC_PRODUCT_URL = "https://wmsc.lcsc.com/ftps/wm/product/detail"
LCSC_REQUEST_TIMEOUT = 8.0   # total budget
LCSC_ATTEMPT_TIMEOUT = 4.0   # per attempt, so a retry fits in the budget
LCSC_RATE_LIMIT = 0.5        # min seconds between requests

# Part cache settings (JLCPCB API)
PART_CACHE_TTL = 3600  # Cache part details for 1 hour
PART_CACHE_MAX_SIZE = 5000  # Max cached parts

# Wafer session settings for JLCPCB
JLCPCB_RATE_LIMIT = 0.2  # Min seconds between requests
JLCPCB_RATE_JITTER = 0.1  # Random jitter added to rate limit
JLCPCB_MAX_ROTATIONS = 10  # Max fingerprint rotations on 403

# Mouser API
MOUSER_API_KEY = os.getenv("MOUSER_API_KEY", "")
# Observed daily reset: 06:00 UTC. Configurable because a daylight-saving shift is unconfirmed.
MOUSER_DAY_START_HOUR = number_setting("MOUSER_DAY_START_HOUR", 6, 0, maximum=23, clamp=False)


def mouser_extra_keys(environ: Mapping[str, str], first: str = "") -> tuple[list[str], list[str]]:
    """Optional extra Mouser API keys, each used once Mouser refuses the previous key
    (MouserKeyPool): MOUSER_API_KEY_2, MOUSER_API_KEY_3, ... read in order until one is unset or
    blank. Returns the keys and a warning for each MOUSER_API_KEY_<n> that's set but not used:
    after that gap (MOUSER_API_KEY_3 without MOUSER_API_KEY_2), or repeating an earlier key. The
    warnings name variables only, never a key."""
    keys: list[str] = []
    seen = {first.strip()} if first.strip() else set()
    warnings: list[str] = []
    used: set[str] = set()
    number = 2
    while key := (environ.get(f"MOUSER_API_KEY_{number}") or "").strip():
        name = f"MOUSER_API_KEY_{number}"
        used.add(name)
        if key in seen:
            warnings.append(f"{name} is ignored: it's the same key as an earlier Mouser key")
        else:
            seen.add(key)
            keys.append(key)
        number += 1
    stop = f"MOUSER_API_KEY_{number}"
    for name in sorted((n for n, value in environ.items()
                        if re.fullmatch(r"MOUSER_API_KEY_\d+", n) and n not in used and (value or "").strip()),
                       key=lambda n: int(n.rsplit("_", 1)[1])):
        warnings.append(f"{name} is ignored: extra Mouser keys are read from MOUSER_API_KEY_2 up, in order, "
                        f"until one is missing ({stop} is)")
    return keys, warnings


MOUSER_EXTRA_API_KEYS, MOUSER_KEY_WARNINGS = mouser_extra_keys(os.environ, MOUSER_API_KEY)
MOUSER_BASE_URL = "https://api.mouser.com/api/v2"
# Mouser/DigiKey answers (stock, prices, lifecycle) are kept per part number in distributor_store.py
# (on the cache volume when DISTRIBUTOR_STORE_PATH is set), and one fetched answer serves every
# caller. Replies carry observed_at, so callers see the age.
# A found part: 3 days, so clients that re-read a BOM about daily get about 2 in 3 answers without
# a request, while stock and prices stay recent (Mouser's day is the scarcer one).
MOUSER_CACHE_TTL = 3 * 86400
# "Part not found": 3 days. A number the distributor doesn't list seldom gets listed within
# days, and asking again sooner spends the shared daily limit for the same miss.
MOUSER_NOT_FOUND_TTL = 3 * 86400

# DigiKey API
DIGIKEY_CLIENT_ID = os.getenv("DIGIKEY_CLIENT_ID", "")
DIGIKEY_CLIENT_SECRET = os.getenv("DIGIKEY_CLIENT_SECRET", "")
DIGIKEY_CLIENT_ID_2 = os.getenv("DIGIKEY_CLIENT_ID_2", "")
DIGIKEY_CLIENT_SECRET_2 = os.getenv("DIGIKEY_CLIENT_SECRET_2", "")
DIGIKEY_BASE_URL = "https://api.digikey.com/products/v4"
DIGIKEY_TOKEN_URL = "https://api.digikey.com/v1/oauth2/token"
DIGIKEY_CACHE_TTL = 86400  # a found part: a day, so stock and prices stay recent
DIGIKEY_NOT_FOUND_TTL = 3 * 86400  # as MOUSER_NOT_FOUND_TTL

# Lifecycle store (distributor_store.py, part_lifecycle): every lifecycle status Mouser or DigiKey
# states, by maker and MPN. Each kind of reading has its own lifetime (distributor_store._ttl).
# active: 60 days. A status changes rarely and with notice (JEDEC JESD48: at least 6 months from a
# discontinuation notice to the last order).
LIFECYCLE_TTL = 60 * 86400
# nrnd and last_time_buy: 30 days, the ones most likely to move on (to last-time-buy, obsolete) and
# where a last-buy date matters.
LIFECYCLE_WINDING_DOWN_TTL = 30 * 86400
# obsolete: a year. A part doesn't come back from obsolete.
LIFECYCLE_OBSOLETE_TTL = 365 * 86400
# Listed with no usable status (unknown): 90 days. A distributor that names no status for a part
# seldom names one soon after, and each new look spends the shared daily limit.
LIFECYCLE_UNKNOWN_TTL = 90 * 86400
# "Not listed" (the distributor has no part with that number: mostly Chinese makers' parts, which
# neither carries): 90 days. Such a part seldom gets listed, and each new look costs a request.
LIFECYCLE_NOT_LISTED_TTL = 90 * 86400
# part_lifecycle takes up to this many parts a call.
LIFECYCLE_MAX_PARTS = 50
DIGIKEY_LOCALE_SITE = os.getenv("DIGIKEY_LOCALE_SITE", "US")
DIGIKEY_LOCALE_LANGUAGE = os.getenv("DIGIKEY_LOCALE_LANGUAGE", "en")
DIGIKEY_LOCALE_CURRENCY = os.getenv("DIGIKEY_LOCALE_CURRENCY", "USD")
# Results a DigiKey reply lists, most stock first (the API's keyword search asks for this many)
DIGIKEY_MAX_RESULTS = 10

# ComponentSearchEngine (SamacSys)
# Search: rs.componentsearchengine.com alligator JSON API (no auth required)
# Downloads: rs.componentsearchengine.com/ga/model.php (requires CSEARCH_USER/CSEARCH_PASS)
# Requests a day for each Mouser key and DigiKey app. 0 sends none: only kept answers are given, and
# a lookup that needs a request is refused as over the daily quota.
DISTRIBUTOR_DAILY_LIMIT = number_setting("DISTRIBUTOR_DAILY_LIMIT", 1000, 0)
# Sent lookups per address per UTC day, Mouser and DigiKey counted together. 0 disables this cap.
DISTRIBUTOR_DAILY_PER_ADDRESS = number_setting("DISTRIBUTOR_DAILY_PER_ADDRESS", 300, 0)
# Addresses and networks that never cause a live Mouser or DigiKey request (stored answers still
# work), even when exempt from the cap or with the cap off. Set in the operator's env file only.
DISTRIBUTOR_BLOCKED_ADDRESSES = address_networks_setting("DISTRIBUTOR_BLOCKED_ADDRESSES")
# Our caps per rolling minute, below each API's own: Mouser allows 30 a minute, DigiKey 120 (and
# suspends an app for ten minutes for going over its per-second threshold).
MOUSER_PER_MINUTE = 25
DIGIKEY_PER_MINUTE = 100
# DigiKey requests go out at most this many a second; a burst waits its turn (DigiKeyClient)
DIGIKEY_PER_SECOND = 5
# Mouser/DigiKey daily request counts, and a pause DigiKey asked for, kept across restarts. The
# Docker image sets /app/cache/distributor_quota.json (the pcbparts-cache volume). Unset means
# memory only: every restart starts the day's count from 0, while DigiKey keeps counting.
DISTRIBUTOR_QUOTA_PATH = os.getenv("DISTRIBUTOR_QUOTA_PATH", "")
# Mouser/DigiKey answers and the lifecycle store (distributor_store.py), a SQLite file kept across
# restarts. The Docker image sets /app/cache/distributor.db (the pcbparts-cache volume). Unset means
# memory only: a restart empties both.
DISTRIBUTOR_STORE_PATH = os.getenv("DISTRIBUTOR_STORE_PATH", "")
# Private daily usage counts served at /mcp/stats (stats.py), kept across restarts. The Docker image
# sets /app/cache/usage_stats.json (the pcbparts-cache volume). Unset means memory only.
USAGE_STATS_PATH = os.getenv("USAGE_STATS_PATH", "")
STATS_TOKEN = os.getenv("STATS_TOKEN", "")
# Private per-day rows and failed queries; empty disables both (popular terms still count).
CALL_LOG_DIR = os.getenv("CALL_LOG_DIR", "")
CALL_LOG_DAYS = number_setting("CALL_LOG_DAYS", 30, 1)
CALL_LOG_MAX_ROWS = number_setting("CALL_LOG_MAX_ROWS", 1_000_000, 1)
FAILED_QUERY_DAYS = number_setting("FAILED_QUERY_DAYS", 7, 1)
FAILED_QUERY_CAP = number_setting("FAILED_QUERY_CAP", 5000, 1)

CSE_CONCURRENT_LIMIT = 3
CSE_RATE_LIMIT = 0.15
CSE_STATUS_RETRY_DELAY = 3.0  # seconds before asking again after a status other than "Success"
CSE_QUOTA_RETRY_SECONDS = 1800  # retry model downloads after SamacSys's daily quota refusal
CSE_REQUEST_TIMEOUT = float(os.getenv("CSE_REQUEST_TIMEOUT", "45"))
CSE_CACHE_TTL = 3600
CSE_KICAD_CACHE_TTL = 60 * 60 * 24  # Cache extracted KiCad files for 24 hours
# SQLite file of CSE searches and KiCad files (cse_store.py), kept across restarts; empty = memory only.
# A search where every part has a model is kept a year; a search with a part that has no model yet
# (CSE builds them on request), or with no parts, a week. KiCad files are kept for good.
CSE_STORE_PATH = os.getenv("CSE_STORE_PATH", "")
CSE_FOUND_TTL = 365 * 86400
CSE_NOT_FOUND_TTL = 7 * 86400
CSE_KICAD_CACHE_MAX_SIZE = 2000  # Max cached parts (each is a few KB of text)
CSE_USER = os.getenv("CSEARCH_USER", "")
CSE_PASS = os.getenv("CSEARCH_PASS", "")


def cse_extra_logins(environ: Mapping[str, str], first: tuple[str, str] = ("", "")
                     ) -> tuple[list[tuple[str, str]], list[str]]:
    """Optional extra SamacSys logins for model downloads, each used once SamacSys refuses the
    previous one's daily quota (CSEClient): CSEARCH_USER_2 with CSEARCH_PASS_2, then _3, ... read in
    order until a pair is unset or blank. Returns the (user, password) pairs and a warning for each
    variable that's set but not used: half a pair (which also ends the list), one after the end, or
    an earlier login's user again; also when there are extras but no first login. The warnings
    name variables only, never a user or password."""
    logins: list[tuple[str, str]] = []
    seen = {first[0].strip().lower()} if first[0].strip() else set()
    warnings: list[str] = []
    used: set[str] = set()
    number = 2
    while True:
        user_name, pass_name = f"CSEARCH_USER_{number}", f"CSEARCH_PASS_{number}"
        user = (environ.get(user_name) or "").strip()
        password = environ.get(pass_name) or ""
        if not user or not password.strip():
            stop = user_name
            if user or password.strip():
                given, stop = (user_name, pass_name) if user else (pass_name, user_name)
                used.add(given)
                warnings.append(f"{given} is ignored: {stop} is missing")
            break
        used.update((user_name, pass_name))
        if user.lower() in seen:
            warnings.append(f"{user_name} is ignored: it's the same user as an earlier SamacSys login")
        else:
            seen.add(user.lower())
            logins.append((user, password))
        number += 1
    pattern = re.compile(r"CSEARCH_(?:USER|PASS)_(\d+)")
    for name in sorted((n for n, value in environ.items()
                        if pattern.fullmatch(n) and n not in used and (value or "").strip()),
                       key=lambda n: (int(n.rsplit("_", 1)[1]), n)):
        warnings.append(f"{name} is ignored: extra SamacSys logins are read from CSEARCH_USER_2 and CSEARCH_PASS_2 "
                        f"up, in order, until one is missing ({stop} is)")
    if logins and not (first[0] and first[1]):
        warnings.append("Extra SamacSys logins are set without CSEARCH_USER and CSEARCH_PASS: "
                        "KiCad model downloads are off")
    return logins, warnings


CSE_EXTRA_LOGINS, CSE_LOGIN_WARNINGS = cse_extra_logins(os.environ, (CSE_USER, CSE_PASS))
