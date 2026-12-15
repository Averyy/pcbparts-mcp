import hashlib
import logging
import sqlite3
import zlib
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from starlette.datastructures import QueryParams
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from . import stats
from .config import DEFAULT_MIN_STOCK, MAX_SEARCH_OFFSET
from .db import DEFAULT_DATA_DIR, ComponentDatabase, get_db
from .db_worker import LOOKUP_POOL, run_db
from .search.mpn import LCSC_CODE

logger = logging.getLogger(__name__)

SEARCH_PATH = "/mcp/catalog/search"
HISTORY_PATH = "/mcp/catalog/history"
USAGE_PATH = "/mcp/usage"
USAGE_WEEK = 7
HISTORY_DB = DEFAULT_DATA_DIR / "history/build/catalog_history.db"
_PARAMETERS = {"q", "offset", "stock", "library", "package", "manufacturer", "sort"}
_MAX_ENTRIES = 160
_MAX_DEMO_ENTRIES = 64
_DEMO_KEEP = "max-age=86400"
_MAX_ENTRY_BYTES = 128 * 1024
_PAGES = {
    "/": "home",
    "/index.html": "home",
    "/parts/": "part_search",
    "/parts/index.html": "part_search",
    "/parts/mouser-digikey-mcp/": "distributors",
    "/parts/mouser-digikey-mcp/index.html": "distributors",
}


def _search_source(request: Request) -> str:
    try:
        page = _PAGES.get(urlsplit(request.headers.get("referer", "")).path, "other")
    except ValueError:
        page = "other"
    if page == "home":
        return "home_typed" if request.headers.get("x-search-source") == "typed" else "home_demo"
    return page


def _number(params: QueryParams, name: str, minimum: int, maximum: int) -> int:
    value = params.get(name, str(minimum))
    if value.isascii() and value.isdecimal() and len(value) <= len(str(maximum)):
        number = int(value)
        if minimum <= number <= maximum:
            return number
    raise ValueError(f"{name} must be an integer between {minimum} and {maximum}.")


def _arguments(params: QueryParams) -> dict:
    if params.keys() - _PARAMETERS or len(params.multi_items()) != len(params):
        raise ValueError("Unknown or repeated search parameter.")
    query = params.get("q", "").strip()
    if not 1 <= len(query) <= 500:
        raise ValueError(
            "Enter a part number or specification of up to 500 characters."
        )
    package = params.get("package", "").strip()
    manufacturer = params.get("manufacturer", "").strip()
    if max(len(package), len(manufacturer)) > 200:
        raise ValueError(
            "Package and manufacturer must each be at most 200 characters."
        )
    if any(
        not value.isprintable() or "\ufffd" in value
        for value in (query, package, manufacturer)
    ):
        raise ValueError("Invalid characters in search parameters.")
    library = params.get("library") or None
    if library not in (None, "basic", "preferred", "no_fee", "extended", "all"):
        raise ValueError("Choose basic, preferred, no_fee, extended or all.")
    sort = params.get("sort", "recommended")
    if sort not in ("recommended", "price", "stock"):
        raise ValueError("Choose recommended, price or stock.")
    return {
        "query": query,
        "min_stock": _number(params, "stock", DEFAULT_MIN_STOCK, 100_000_000),
        "offset": _number(params, "offset", 0, MAX_SEARCH_OFFSET),
        "library_type": library,
        "manufacturer": manufacturer or None,
        "package": package or None,
        "sort_by": "price" if sort == "price" else "stock",
        "prefer_no_fee": sort == "recommended",
    }


def _encoded(data: dict) -> tuple[bytes, str]:
    body = JSONResponse(data).body
    return body, '"' + hashlib.sha256(body).hexdigest() + '"'


def _revalidate(request: Request, body: bytes, tag: str, keep: str = "no-cache") -> Response:
    headers = {"ETag": tag, "Cache-Control": "private, " + keep}
    if any(
        t.strip().removeprefix("W/") in ("*", tag)
        for t in request.headers.get("if-none-match", "").split(",")
    ):
        return Response(status_code=304, headers=headers)
    return Response(body, media_type="application/json", headers=headers)


def search_route(search: Callable[..., Awaitable[dict]]) -> Route:
    @lru_cache(maxsize=1)
    def responses(
        database: ComponentDatabase,
    ) -> tuple[dict[tuple, tuple[bytes, str, bool]], OrderedDict[tuple, tuple[bytes, str, bool]]]:
        return {}, OrderedDict()

    async def catalog_search(request: Request) -> Response:
        uncached = {"Cache-Control": "no-store"}
        try:
            args = _arguments(request.query_params)
        except ValueError as exc:
            stats.count_website("search_invalid")
            return JSONResponse({"error": str(exc)}, status_code=400, headers=uncached)
        source = "search_" + _search_source(request)
        demo, cache = responses(get_db())
        key = tuple(args.items())
        if key in demo:
            body, tag, empty = demo[key]
            stats.count_website("search_cached")
        elif key in cache:
            cache.move_to_end(key)
            body, tag, empty = cache[key]
            stats.count_website("search_cached")
        else:
            try:
                result = await search(**args, strict=True, limit=12)
                if result.get("error"):
                    stats.count_website(source)
                    stats.count_website("search_empty")
                    return JSONResponse(result, headers=uncached)
                body, tag = _encoded(result)
                empty = not result.get("results")
            except (ValueError, OverflowError):
                stats.count_website("search_invalid")
                return JSONResponse(
                    {"error": "Check the search filters and try again."},
                    status_code=400,
                    headers=uncached,
                )
            except sqlite3.Error:
                stats.count_website("search_failed")
                return JSONResponse(
                    {"error": "Catalog unavailable. Try again later."},
                    status_code=503,
                    headers=uncached,
                )
            if len(body) <= _MAX_ENTRY_BYTES:
                if source == "search_home_demo" and len(demo) < _MAX_DEMO_ENTRIES:
                    demo[key] = body, tag, empty
                else:
                    cache[key] = body, tag, empty
                    if len(cache) > _MAX_ENTRIES:
                        cache.popitem(last=False)
        keep = _DEMO_KEEP if source == "search_home_demo" else "no-cache"
        response = _revalidate(request, body, tag, keep)
        stats.count_website(source)
        if empty:
            stats.count_website("search_empty")
        if response.status_code == 304:
            stats.count_website("search_not_modified")
        return response

    return Route(SEARCH_PATH, catalog_search, methods=["GET"])


def history_days(
    code: str,
    observed: str,
    stock: int | None,
    price: float | None,
    prices_as_of: str | None,
    path: Path = HISTORY_DB,
    *,
    fallback: list[dict] | None = None,
) -> list[dict]:
    last = date.fromisoformat(observed)
    dates = [(last - timedelta(days=i)).isoformat() for i in range(30, -1, -1)]
    days = {
        day: {"date": day, "stock": None, "price": None, "prices_as_of": None}
        for day in dates
    }
    if path.is_file():
        uri = path.resolve().as_uri() + "?mode=ro&immutable=1"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            row = db.execute(
                "SELECT samples FROM history WHERE lcsc=?", (code,)
            ).fetchone()
            if row:
                calendar = db.execute(
                    "SELECT date, prices_as_of FROM snapshots ORDER BY slot"
                ).fetchall()
                samples = zlib.decompress(row[0]).split(b"\n")
                for (day, priced), sample in zip(calendar, samples, strict=True):
                    if sample and day in days:
                        units, amount, *source = sample.split(b"\t")
                        if source:
                            priced = source[0].decode("ascii")
                        days[day].update(
                            stock=int(units) if units else None,
                            price=float(amount) if amount else None,
                            prices_as_of=priced if amount else None,
                        )
    elif fallback:
        for row in fallback:
            if row["date"] in days:
                days[row["date"]].update(row)
    archived = days[observed]
    source_date = archived["prices_as_of"]
    if (
        archived["price"] == price
        and source_date
        and (prices_as_of or "") < source_date <= observed
    ):
        prices_as_of = source_date
    days[observed].update(
        stock=0 if stock is None and archived["stock"] == 0 else stock,
        price=price,
        prices_as_of=prices_as_of if price is not None else None,
    )
    return list(days.values())


def _history(code: str, path: Path) -> dict | None:
    catalog = get_db()
    part = catalog.get_by_lcsc(code)
    if not part:
        return None
    observed = catalog.scraped_at()
    if not observed:
        raise ValueError("Missing catalog timestamp")
    priced = catalog.prices_as_of()
    if (
        priced
        and priced == catalog.price_tiers_as_of()
        and not catalog.get_price_tiers([code])
    ):
        priced = None
    days = history_days(
        code,
        observed[:10],
        part["stock"],
        part["price"],
        priced[:10] if priced else None,
        path,
    )
    return {"lcsc": code, "mpn": part["model"], "days": days}


def history_route(path: Path = HISTORY_DB) -> Route:
    async def catalog_history(request: Request) -> Response:
        uncached = {"Cache-Control": "no-store"}
        params = request.query_params
        code = params.get("lcsc", "")
        if (
            len(params.multi_items()) != 1
            or len(code) > 16
            or not LCSC_CODE.fullmatch(code)
        ):
            stats.count_website("history_invalid")
            return JSONResponse(
                {"error": "Enter one LCSC code."}, status_code=400, headers=uncached
            )
        try:
            result = await run_db(LOOKUP_POOL, _history, code.upper(), path)
            if result is None:
                stats.count_website("history_not_found")
                return JSONResponse(
                    {"error": "Code not in this catalog."},
                    status_code=404,
                    headers=uncached,
                )
            response = _revalidate(request, *_encoded(result))
            stats.count_website("history")
            if response.status_code == 304:
                stats.count_website("history_not_modified")
            return response
        except (sqlite3.Error, ValueError, zlib.error):
            stats.count_website("history_failed")
            return JSONResponse(
                {"error": "Catalog history unavailable."},
                status_code=503,
                headers=uncached,
            )

    return Route(HISTORY_PATH, catalog_history, methods=["GET"])


def public_usage(summary: dict, today: str) -> dict:
    days = sorted((d for d in summary.get("days") or [] if d.get("date", "") < today), key=lambda d: d["date"])
    usage: dict = dict.fromkeys(
        ("calls", "calls_from", "calls_to", "daily_users", "users_from", "users_to",
         "median_ms", "latency_from", "latency_to")
    )
    if days:
        usage.update(calls=sum(d.get("calls") or 0 for d in days), calls_from=days[0]["date"], calls_to=days[-1]["date"])
    users = [d for d in summary.get("daily_users") or [] if d.get("complete") and d.get("users") is not None][:USAGE_WEEK]
    if users:
        usage.update(daily_users=round(sum(d["users"] for d in users) / len(users)),
                     users_from=users[-1]["date"], users_to=users[0]["date"])
    bounds = summary.get("latency_bounds_ms") or []
    timed = [d for d in days if d.get("latency")][-USAGE_WEEK:]
    counts = [0] * (len(bounds) + 1)
    for day in timed:
        for tool in day["latency"].values():
            for i, count in enumerate((tool.get("counts") or [])[: len(counts)]):
                counts[i] += count
    if sum(counts):
        middle, cumulative = (sum(counts) + 1) // 2, 0
        for upper, count in zip((*bounds, None), counts):
            cumulative += count
            if cumulative >= middle:
                usage.update(median_ms=upper, latency_from=timed[0]["date"], latency_to=timed[-1]["date"])
                break
    return usage


def usage_route() -> Route:
    kept: dict = {}

    async def site_usage(request: Request) -> Response:
        now = datetime.now(UTC)
        today = now.date().isoformat()
        if kept.get("day") != today:
            try:
                kept.update(day=today, body=public_usage(stats.usage.summary(stats.KEEP_DAYS), today))
            except Exception:
                logger.exception("Public usage figures failed")
                return JSONResponse({"error": "Usage unavailable."}, status_code=503,
                                    headers={"Cache-Control": "no-store"})
        midnight = datetime.combine(now.date() + timedelta(days=1), datetime.min.time(), UTC)
        seconds = max(60, int((midnight - now).total_seconds()))
        return JSONResponse(kept["body"], headers={"Cache-Control": f"public, max-age={seconds}"})

    return Route(USAGE_PATH, site_usage, methods=["GET"])
