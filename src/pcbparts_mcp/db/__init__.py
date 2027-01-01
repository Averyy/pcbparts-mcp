"""Database package for parametric component search.

Provides SQL-based search with attribute filtering that's impossible with the API:
- Range queries: "Vgs(th) < 2.5V", "Capacitance >= 10uF"
- Multi-attribute: "N-channel MOSFET with Id >= 5A AND Rds(on) < 50mOhm"

The database is built from scraped JSONL data on first use.
"""

import json
import logging
import os
import sqlite3
import threading
from datetime import datetime, timezone
from functools import wraps
from pathlib import Path
from typing import Any, Callable, Literal, ParamSpec, TypeVar

from ..config import DEFAULT_MIN_STOCK
from ..easyeda_store import FootprintAnswer, unpack_pads
from ..mounting import english_package, jlcpcb_package_spellings
from ..search import SearchEngine, SpecFilter, expand_package, resolve_manufacturer, row_to_dict, get_attribute_names
from ..search.engine import register_search_functions
from ..search.query_builder import build_fts_clause
from ..search.spec_filter import CONNECTOR_COLUMN_NAMES, like_text
from ..search.spec_sort import SpecSort
from .connection import build_database, load_caches
from .lookup import (
    add_snapshot_prices, get_by_lcsc, get_by_lcsc_batch, get_by_mpn, get_price_tiers, get_snapshot_rows, get_sold_out_rows,
    sold_out_part,
)
from .categories import (
    CandidateBatch,
    get_subcategory_name,
    get_category_for_subcategory,
    get_categories_for_client,
    find_alternative_candidates,
    subcategory_parts,
)
from .attributes import list_attributes
from .stats import get_stats

logger = logging.getLogger(__name__)

__all__ = [
    "ComponentDatabase",
    "get_db",
    "close_db",
]

# Database paths - configurable via environment variables
_PACKAGE_DATA_DIR = Path(__file__).parent.parent.parent.parent / "data"
DEFAULT_DATA_DIR = Path(os.environ.get("JLCPCB_DATA_DIR", str(_PACKAGE_DATA_DIR)))
DEFAULT_DB_PATH = Path(os.environ.get("JLCPCB_DB_PATH", str(DEFAULT_DATA_DIR / "components.db")))


def _iso_utc(value: str) -> str | None:
    """The manifest's "2026-11-04T20:10:49.531605+00:00" as "2026-11-04T20:10:49Z"; None for a value
    that isn't an ISO time or can't be put in UTC ("0001-01-01T00:00:00+14:00" is before year 1
    there), so a bad header never stops the server opening the database."""
    try:
        moment = datetime.fromisoformat(value)
        if moment.tzinfo is not None:
            moment = moment.astimezone(timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None
    return moment.replace(microsecond=0, tzinfo=None).isoformat() + "Z"


P = ParamSpec("P")
T = TypeVar("T")


def _reads(func: Callable[P, T]) -> Callable[P, T]:
    """A ComponentDatabase operation: it runs on the calling thread's own read connection, at the
    same time as other threads' operations, and close() waits for it. A nested call (an operation
    calling another on the same thread) reuses that thread's connection and is counted once."""
    @wraps(func)
    def wrapped(self, *args, **kwargs):
        outermost = self._begin()
        try:
            return func(self, *args, **kwargs)
        finally:
            self._end(outermost)
    return wrapped


class ComponentDatabase:
    """SQLite database for parametric component search.

    Thread safety: operations (@_reads) run concurrently, each thread on its own read connection,
    opened on its first use (COMPONENT_POOL's and LOOKUP_POOL's workers, or any other caller's thread) with the
    same settings, and no lock is held while a query runs. One short lock (the _state condition)
    guards the instance's state: initialization, after the optional build of a missing database,
    happens once, before any connection is used; close() stops new operations, waits for running
    ones, closes every thread's connection, and a later call initializes again. Runtime queries are
    read-only (query_only); WAL is configured on each connection, as at initialization. What
    initialization loads is replaced only by the next initialization; the caches filled during
    reads (attribute shares and names, PCBA types, the search engine's) are computed whole and
    assigned, so two threads filling one at once only repeat the work.
    """

    def __init__(self, db_path: Path | None = None, data_dir: Path | None = None):
        self.db_path = db_path or DEFAULT_DB_PATH
        self.data_dir = data_dir or DEFAULT_DATA_DIR
        # Guards the state below; operations take it only to start and end, never while querying
        self._state = threading.Condition(threading.RLock())
        self._ready = False  # initialized: what _initialize loads is set, connections may open
        self._closing = False  # close() is waiting for running operations: new ones wait for it
        self._active = 0  # outermost operations running, on any thread
        self._generation = 0  # one per initialization: a thread's connection from an earlier one is closed
        self._connections: list[sqlite3.Connection] = []  # every thread's open connection, for close()
        self._local = threading.local()  # per thread: depth (operations nested), slot [generation, connection, trace]
        self._trace: tuple[Callable[[str], object] | None] | None = None  # set_trace_callback's; None: never set
        self._subcategories: dict[int, dict[str, Any]] = {}  # id -> {name, category_id, category_name}
        self._categories: dict[int, dict[str, Any]] = {}  # id -> {name, slug}
        # Reverse lookups for name -> id resolution
        self._subcategory_name_to_id: dict[str, int] = {}  # lowercase name -> id
        self._category_name_to_id: dict[str, int] = {}  # lowercase name -> id
        self._category_to_subcategories: dict[int, list[int]] = {}  # category_id -> [subcategory_ids]
        self._search_engine: SearchEngine | None = None
        self._attribute_shares: dict[tuple[tuple[int, ...], tuple[str, ...]], float] = {}
        self._attribute_names: dict[int, frozenset[str]] = {}  # subcategory id -> attribute names it states
        self._pcba_type_loaded: bool | None = None
        self._scraped_at: str | None = None
        self._prices_as_of: str | None = None
        self._price_tiers_as_of: str | None = None  # None: no price breaks loaded (built without the file)
        self._price_tiers_parts = 0
        self._english_packages = False
        self._has_sold_out = False  # built since 0.10.0: parts kept after they left the snapshot
        self._has_mpns_by_stock = False

    def _ensure_db(self) -> None:
        """Initialize once, building a missing database first; a no-op after. Thread-safe."""
        if self._ready:
            return
        with self._state:
            while self._closing:
                self._state.wait()
            self._initialize()

    def _connect(self) -> sqlite3.Connection:
        """A new read connection with the settings every thread's has. No statement cache: with
        it, concurrent queries spent their time waiting on the mutex of SQLite's process-wide
        allocator (sqlite3Malloc), and 3 threads ran 20 searches slower than one did; without it
        they ran 2.8x faster than one-at-a-time did, and one thread alone about 10% faster
        (2026-11-19, local). Likely cause: kept statements fill each connection's own
        small-allocation pool (lookaside), so a query's allocations fall through to the shared one."""
        conn = sqlite3.connect(self.db_path, check_same_thread=False, cached_statements=0)
        try:
            conn.execute("PRAGMA journal_mode=WAL")  # match sensor_db/boards_db; docstring guarantee
            conn.execute("PRAGMA query_only=ON")
            conn.row_factory = sqlite3.Row
            register_search_functions(conn)
        except BaseException:
            conn.close()
            raise
        return conn

    def _initialize(self) -> None:
        """Under _state: load what every operation reads, once per initialization. The connection
        it reads with becomes this thread's. A failure leaves the instance uninitialized, so the
        next call tries again."""
        if self._ready:
            return

        if not self.db_path.exists():
            # Ensure parent directory exists
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            logger.info(f"Database not found at {self.db_path}, building...")
            build_database(self.data_dir, self.db_path)

        conn = self._connect()
        try:
            indexes = {row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index' AND name IN ('idx_mpn_lower', 'idx_mpn_key')"
            )}
            limitations = []
            if len(indexes) < 2:
                limitations.append(
                    "some quiescent-current filters miss parts and MPN lookups are slow"
                    if "idx_mpn_lower" not in indexes
                    else "separator-insensitive MPN lookups are slow"
                )
            columns = {row[1] for row in conn.execute("PRAGMA table_info(components)")}
            if not CONNECTOR_COLUMN_NAMES <= columns:
                limitations.append("connector filters and series ranking are slow")
            if "rds_gate_min_v" not in columns:
                limitations.append("MOSFET gate-drive ranking is slow")
            # Built since 0.8.15: packages in English ("Plugin", not "插件"), JLCPCB's spellings kept
            english_packages = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'package_spellings'").fetchone() is not None
            if not english_packages:
                limitations.append("package names keep JLCPCB's Chinese words, unlike live replies")
            has_sold_out = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'sold_out'").fetchone() is not None
            if not has_sold_out:
                limitations.append("parts that left the snapshot aren't kept, so lookups miss them")
            has_mpns_by_stock = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'mpns_by_stock'").fetchone() is not None
            if not has_mpns_by_stock:
                limitations.append("part-number fragment hints are slow")
            if limitations:
                logger.warning(
                    "Component database %s predates this version: %s. "
                    "Rebuild with .venv/bin/python scripts/build_database.py",
                    self.db_path, "; ".join(limitations),
                )

            try:
                meta = dict(conn.execute(
                    "SELECT key, value FROM metadata WHERE key IN "
                    "('scraped_at', 'prices_as_of', 'price_tiers_loaded', 'price_tiers_scraped_at', "
                    "'price_tiers_parts')").fetchall())
            except sqlite3.OperationalError:  # built before 0.8.15
                meta = {}

            # Load caches
            (
                subcategories,
                categories,
                subcategory_name_to_id,
                category_name_to_id,
                category_to_subcategories,
            ) = load_caches(conn)

            # Initialize search engine after caches are loaded; it queries on each thread's connection
            search_engine = SearchEngine(
                conn=conn,
                subcategories=subcategories,
                categories=categories,
                subcategory_name_to_id=subcategory_name_to_id,
                category_name_to_id=category_name_to_id,
                category_to_subcategories=category_to_subcategories,
                connection=self._thread_connection,
            )
        except BaseException:
            conn.close()
            raise

        self._english_packages = english_packages
        self._has_sold_out = has_sold_out
        self._has_mpns_by_stock = has_mpns_by_stock
        self._scraped_at = _iso_utc(meta["scraped_at"]) if "scraped_at" in meta else None
        # Weekly since 0.9.0, or the price breaks' time since 0.10.15; earlier data scraped both together
        self._prices_as_of = _iso_utc(meta["prices_as_of"]) if "prices_as_of" in meta else self._scraped_at
        # Since 0.10.0 every price break from the daily scrape, when the build had the file
        self._price_tiers_as_of = (_iso_utc(meta.get("price_tiers_scraped_at"))
                                   if meta.get("price_tiers_loaded") == "1" else None)
        parts = meta.get("price_tiers_parts")
        self._price_tiers_parts = int(parts) if self._price_tiers_as_of and str(parts).isdigit() else 0
        self._subcategories = subcategories
        self._categories = categories
        self._subcategory_name_to_id = subcategory_name_to_id
        self._category_name_to_id = category_name_to_id
        self._category_to_subcategories = category_to_subcategories
        self._search_engine = search_engine
        self._connections.append(conn)
        self._local.slot = [self._generation, conn, None]
        self._ready = True

    def _begin(self) -> bool:
        """Start an operation on this thread (_reads); True for the outermost one. Waits while
        close() runs, and initializes first if needed."""
        local = self._local
        depth = getattr(local, "depth", 0)
        if depth:  # nested: this thread's operation is already counted, and close() waits for it
            local.depth = depth + 1
            return False
        with self._state:
            while self._closing:
                self._state.wait()
            self._initialize()
            self._active += 1
        local.depth = 1
        return True

    def _end(self, outermost: bool) -> None:
        local = self._local
        local.depth -= 1
        if outermost:
            with self._state:
                self._active -= 1
                if not self._active:
                    self._state.notify_all()  # a close() may be waiting

    def _thread_connection(self) -> sqlite3.Connection | None:
        """The calling thread's read connection, opened on its first use since initialization;
        None before initialization and after close(). Only this thread queries on it; it stays
        open until close() (which closes it once no operation runs), so the callers are long-lived
        threads: the event loop (startup) and COMPONENT_POOL's and LOOKUP_POOL's workers."""
        slot = getattr(self._local, "slot", None)
        if slot is None or slot[0] != self._generation:
            with self._state:
                if not self._ready:
                    return None
                conn = self._connect()
                self._connections.append(conn)
                slot = self._local.slot = [self._generation, conn, None]
        trace = self._trace
        if slot[2] is not trace:  # set_trace_callback changed it: this thread applies it to its own
            slot[1].set_trace_callback(trace[0] if trace else None)
            slot[2] = trace
        return slot[1]

    @property
    def _conn(self) -> sqlite3.Connection | None:
        """The calling thread's read connection (_thread_connection)."""
        return self._thread_connection()

    def set_trace_callback(self, callback: Callable[[str], object] | None) -> None:
        """sqlite3's set_trace_callback for every thread's read connection: each thread applies it
        to its own connection at its next use, so no connection is changed while another thread
        queries on it. None stops tracing. For tests and debugging."""
        with self._state:
            self._trace = (callback,)

    def close(self) -> None:
        """Close every thread's connection once the operations running on other threads finish
        (new ones wait, then initialize again). Thread-safe."""
        own = 1 if getattr(self._local, "depth", 0) else 0  # called inside this thread's own operation
        with self._state:
            while self._closing:
                self._state.wait()
            self._closing = True
            try:
                while self._active > own:
                    self._state.wait()
                connections, self._connections = self._connections, []
                for conn in connections:
                    try:
                        conn.close()
                    except sqlite3.Error:
                        logger.warning("Closing a component database connection failed", exc_info=True)
                self._generation += 1
                self._ready = False
                self._search_engine = None
                self._pcba_type_loaded = None
            finally:
                self._closing = False
                self._state.notify_all()

    def scraped_at(self) -> str | None:
        """When the catalog's stock was scraped ("2026-11-04T20:10:49Z"), or None for a database
        built before 0.8.15."""
        self._ensure_db()
        return self._scraped_at

    def prices_as_of(self) -> str | None:
        """When the catalog's 1-piece prices were scraped: with the price breaks, daily, when the build
        had newer ones (since 0.10.15: build_database.refresh_prices), else the last weekly refresh (a
        part new since then has the price it was first scraped with). scraped_at for older data."""
        self._ensure_db()
        return self._prices_as_of

    def price_tiers_as_of(self) -> str | None:
        """When the price breaks in snapshot replies' prices were scraped (daily, since 0.10.0), or
        None when the database has none (built without price_tiers.tsv.gz: prices is then the
        1-piece price only, as of prices_as_of)."""
        self._ensure_db()
        return self._price_tiers_as_of

    def price_tiers_parts(self) -> int:
        """How many catalog parts have price breaks loaded (0 when price_tiers_as_of is None)."""
        self._ensure_db()
        return self._price_tiers_parts

    @_reads
    def get_price_tiers(self, lcsc_codes: list[str]) -> dict[str, str]:
        """Packed snapshot tiers for a batch of parts; absent parts have no tiers.

        Alternatives lists have at most 50 parts, so all their tiers take one query.
        """
        self._ensure_db()
        if self._price_tiers_as_of is None:
            return {}
        return get_price_tiers(self._conn, list(dict.fromkeys(lcsc_codes)))

    def english_packages(self) -> bool:
        """Whether the database was built with packages in English (english_package), since 0.8.15."""
        self._ensure_db()
        return self._english_packages

    @_reads
    def upstream_packages(self, packages: list[str]) -> list[str]:
        """Packages as JLCPCB's live search filters them: each given one, its English spelling
        (english_package) and JLCPCB's own spellings of that ("Plugin,12.6x4.4mm" also sends
        "插件,12.6x4.4mm"), so a package copied from any reply finds its parts. The spellings come
        from the translation rules, which also cover parts not in the catalog (stock under 10), and
        from the catalog's own (package_spellings: SOT23-6 is also "SOТ23-6", Cyrillic Т)."""
        self._ensure_db()
        spellings: dict[str, None] = {}
        for package in packages:
            english = english_package(package) or package
            spellings.update(dict.fromkeys((package, *jlcpcb_package_spellings(package))))
            try:
                rows = self._conn.execute("SELECT upstream FROM package_spellings WHERE package = ? "
                                          "ORDER BY upstream", (english,)).fetchall() if self._conn else []
            except sqlite3.OperationalError:  # built before 0.8.15
                rows = []
            spellings.update(dict.fromkeys(upstream for (upstream,) in rows))
        return list(spellings)

    def _get_attribute_names(self, name: str) -> list[str]:
        """Get all possible attribute names for a given name (including aliases)."""
        return get_attribute_names(name)

    @_reads
    def mpns_containing(self, fragment: str, limit: int = 6) -> list[str]:
        """In-stock part numbers with the text anywhere in them, best-stocked first ("2812" is in
        WS2812B and XL-5050RGBC-2812B). A fragment found nowhere reads every part number, so they
        have a small table of their own, mpns_by_stock (from 0.12.4)."""
        self._ensure_db()
        if not self._conn or not fragment:
            return []
        table, order = ("mpns_by_stock", "position") if self._has_mpns_by_stock else ("components", "stock DESC")
        try:
            rows = self._conn.execute(
                f"SELECT mpn FROM {table} WHERE stock >= ? AND instr(upper(mpn), ?) > 0 "
                f"ORDER BY {order} LIMIT ?", (DEFAULT_MIN_STOCK, fragment.upper(), limit)).fetchall()
        except sqlite3.Error:
            logger.warning("Part-number fragment lookup failed", exc_info=True)
            return []
        return [mpn for (mpn,) in rows]

    @_reads
    def get_subcategory_name(self, subcategory_id: int) -> str | None:
        """Get subcategory name by ID."""
        self._ensure_db()
        return get_subcategory_name(subcategory_id, self._subcategories)

    @_reads
    def catalog_ids(self) -> tuple[dict[int, dict[str, Any]], dict[int, dict[str, Any]]]:
        """Every category and subcategory (id -> info), with or without parts in the snapshot."""
        self._ensure_db()
        return self._categories, self._subcategories

    @_reads
    def subcategory_name_map(self) -> dict[str, int]:
        """Every subcategory's lowercase name -> id, as jlc_search resolves names."""
        self._ensure_db()
        return self._subcategory_name_to_id

    @_reads
    def get_category_name(self, category_id: int) -> str | None:
        """Get category name by ID."""
        self._ensure_db()
        found = self._categories.get(category_id)
        return found["name"] if found else None

    @_reads
    def get_category_for_subcategory(self, subcategory_id: int) -> tuple[int, str] | None:
        """Get category (id, name) for a subcategory."""
        self._ensure_db()
        return get_category_for_subcategory(subcategory_id, self._subcategories)

    def attribute_subcategories(self) -> dict[str, frozenset[int]]:
        """The search engine's map of each attribute to the subcategories that list it."""
        return self._search_engine._attribute_subcategories if self._search_engine else {}

    @_reads
    def resolve_subcategory_name(self, name: str) -> int | None:
        """Resolve subcategory name to ID. Case-insensitive, supports partial match."""
        self._ensure_db()
        if self._search_engine:
            return self._search_engine.resolve_subcategory_name(name)
        return None

    @_reads
    def resolve_category_name(self, name: str) -> int | None:
        """Resolve category name to ID. Case-insensitive, supports partial match."""
        self._ensure_db()
        if self._search_engine:
            return self._search_engine.resolve_category_name(name)
        return None

    @_reads
    def _find_similar_categories(self, name: str, limit: int = 5) -> list[dict[str, Any]]:
        """Find categories similar to the given name (for error suggestions)."""
        self._ensure_db()
        if self._search_engine:
            return self._search_engine._find_similar_categories(name, limit)
        return []

    @_reads
    def _find_similar_subcategories(self, name: str, limit: int = 5) -> list[dict[str, Any]]:
        """Find subcategories similar to the given name (for error suggestions)."""
        self._ensure_db()
        if self._search_engine:
            return self._search_engine._find_similar_subcategories(name, limit)
        return []

    def _expand_package(self, package: str) -> list[str]:
        """Expand package name to include family variants."""
        return expand_package(package)

    @_reads
    def resolve_package_constraints(self, packages: list[str]) -> tuple[list[str], list[dict[str, str]]]:
        """Resolve package suffixes absent from the complete cached catalog."""
        self._ensure_db()
        if not self._search_engine:
            return packages, []
        return self._search_engine.resolve_package_constraints(packages)

    @_reads
    def packages_are_resettable_fuses(self, packages: list[str]) -> bool:
        """Check the cached fuse-package catalog without applying search ratings."""
        self._ensure_db()
        return bool(self._search_engine and self._search_engine.packages_are_resettable_fuses(packages))

    def _resolve_manufacturer(self, name: str) -> str:
        """Resolve manufacturer alias to canonical name."""
        return resolve_manufacturer(name)

    @_reads
    def search(
        self,
        query: str | None = None,
        subcategory_id: int | None = None,
        subcategory_name: str | None = None,
        category_id: int | None = None,
        category_name: str | None = None,
        spec_filters: list[SpecFilter] | None = None,
        library_type: str | None = None,
        prefer_no_fee: bool = True,
        min_stock: int = DEFAULT_MIN_STOCK,
        package: str | None = None,
        packages: list[str] | None = None,
        manufacturer: str | None = None,
        manufacturers: list[str] | None = None,
        mounting_type: str | None = None,
        match_all_terms: bool = True,
        sort_by: Literal["stock", "stock_asc", "price", "price_desc", "relevance"] = "stock",
        limit: int = 50,
        offset: int = 0,
        subcategory_ids: list[int] | None = None,
        part_number: str | None = None,
        connector_series: str | None = None,
        connector_manufacturer: str | None = None,
        preferred_specs: list[SpecFilter] | None = None,
        gate_drive_v: float | None = None,
        lcsc_codes: bool = False,
        count_unlisted: bool = False,
        pcba_type: str | None = None,
        spec_sort: SpecSort | None = None,
        capture_plan: bool = False,
    ) -> dict[str, Any]:
        """
        Search components with parametric filtering.

        Args:
            query: Text search (FTS) for lcsc, mpn, manufacturer, description
            subcategory_id: Filter by subcategory ID (takes precedence over subcategory_name)
            subcategory_name: Filter by subcategory name (case-insensitive, partial match)
            category_id: Filter by category ID (takes precedence over category_name)
            category_name: Filter by category name (case-insensitive, partial match)
            spec_filters: List of SpecFilter for attribute-based filtering
            library_type: Filter by library type - "basic", "preferred", or "extended"
            prefer_no_fee: Sort preference (default True)
            min_stock: Minimum stock quantity
            package: Package filter (exact match, single value)
            packages: Package filter (exact match, multiple values with OR logic)
            manufacturer: Manufacturer filter (exact match)
            manufacturers: More manufacturers (OR with manufacturer)
            mounting_type: Mounting type filter ("Through Hole" or "SMD")
            match_all_terms: FTS matching mode (default True)
            sort_by: "stock" (default), "price", or "relevance" (requires query)
            limit: Max results (default 50)
            offset: Pagination offset
            subcategory_ids: Several subcategories (OR), when neither subcategory_id nor
                subcategory_name is given (the smart parser's "inductor" covers four)
            part_number: Full token shortened by the smart parser; rank and label MPN matches
            connector_series: Prefer an exact Reference Series match without excluding other parts
            connector_manufacturer: Prefer this connector maker without excluding other parts
            preferred_specs: Ordered equality preferences for sparse PD role/output attributes
            gate_drive_v: Rank listed RDS(on) at or below this gate drive first; retain unknowns
            lcsc_codes: The caller's whole query is LCSC codes; match each exactly, not as a prefix
            count_unlisted: Count, per range filter, the parts it leaves out for not listing the
                attribute (reply key unlisted)

        Returns:
            Search results with metadata
        """
        self._ensure_db()
        if not self._search_engine:
            return {"error": "Database not available", "results": [], "total": 0}

        # Clamp min_stock to match database reality (database only has parts with stock >= DEFAULT_MIN_STOCK)
        # This prevents misleading searches where users think they can find 0-stock parts
        original_min_stock = min_stock
        min_stock = max(min_stock, DEFAULT_MIN_STOCK)

        result = self._search_engine.search(
            query=query,
            subcategory_id=subcategory_id,
            subcategory_name=subcategory_name,
            category_id=category_id,
            category_name=category_name,
            spec_filters=spec_filters,
            library_type=library_type,
            prefer_no_fee=prefer_no_fee,
            min_stock=min_stock,
            package=package,
            packages=packages,
            manufacturer=manufacturer,
            manufacturers=manufacturers,
            mounting_type=mounting_type,
            match_all_terms=match_all_terms,
            sort_by=sort_by,
            limit=limit,
            offset=offset,
            subcategory_ids=subcategory_ids,
            part_number=part_number,
            connector_series=connector_series,
            connector_manufacturer=connector_manufacturer,
            preferred_specs=preferred_specs,
            gate_drive_v=gate_drive_v,
            lcsc_codes=lcsc_codes,
            count_unlisted=count_unlisted,
            pcba_type=pcba_type,
            spec_sort=spec_sort,
            capture_plan=capture_plan,
        )

        self._snapshot_parts(result.get("results", []))

        # Add warning if min_stock was clamped
        if original_min_stock < DEFAULT_MIN_STOCK:
            result["warning"] = (
                f"Database only contains parts with stock >= {DEFAULT_MIN_STOCK}. "
                f"Requested min_stock={original_min_stock} was increased to {DEFAULT_MIN_STOCK}. "
                f"Use jlc_stock_check tool for low-stock or out-of-stock parts."
            )

        return result

    @_reads
    def attribute_share(self, subcategory_ids: list[int], names: list[str]) -> float:
        """Share of the parts in these subcategories (0-1) that state one of these attributes
        (not "-"). Cached: the data only changes with a new database."""
        self._ensure_db()
        key = (tuple(sorted(subcategory_ids)), tuple(sorted(names)))
        if key not in self._attribute_shares:
            if not self._conn or not subcategory_ids or not names:
                return 0.0
            stated_names = {}
            for subcategory_id in subcategory_ids:
                found = self._attribute_names.get(subcategory_id)
                if found is None:
                    found = frozenset(
                        name.casefold()
                        for row in self._conn.execute(
                            "SELECT attributes FROM components WHERE subcategory_id = ?", (subcategory_id,),
                        )
                        for name, value in json.loads(row[0] or "[]") if value != "-"
                    )
                    self._attribute_names[subcategory_id] = found  # whole, never changed after
                stated_names[subcategory_id] = found
            if not any(name.casefold() in stated_names[i] for i in subcategory_ids for name in names):
                return 0.0
            stated = " OR ".join("(attributes LIKE ? ESCAPE '\\' AND attributes NOT LIKE ? ESCAPE '\\')" for _ in names)
            params: list[Any] = []
            for name in names:
                params += [f'%"{like_text(name)}", "%', f'%"{like_text(name)}", "-"]%']
            row = self._conn.execute(
                f"SELECT COUNT(*), SUM(CASE WHEN {stated} THEN 1 ELSE 0 END) FROM components "
                f"WHERE subcategory_id IN ({','.join('?' * len(subcategory_ids))})",
                [*params, *subcategory_ids],
            ).fetchone()
            self._attribute_shares[key] = (row[1] or 0) / row[0] if row[0] else 0.0
        return self._attribute_shares[key]

    @_reads
    def subcategories_matching(self, text: str, min_stock: int = 0) -> dict[int, int]:
        """In-stock parts whose text matches, counted by subcategory id ({} if the text can't be searched)."""
        self._ensure_db()
        fts_sql, fts_params = build_fts_clause(text, True)
        if not self._conn or not fts_sql:
            return {}
        rows = self._conn.execute(
            f"SELECT subcategory_id, COUNT(*) FROM components WHERE stock >= ? {fts_sql} GROUP BY subcategory_id",
            [min_stock, *fts_params],
        ).fetchall()
        return {row[0]: row[1] for row in rows}

    def _snapshot_part(self, part):
        if part is not None:
            part["data_source"] = {"kind": "snapshot", "provider": "JLCPCB",
                                   "observed_at": self._scraped_at}
        return part

    def _snapshot_parts(self, parts):
        return [self._snapshot_part(part) for part in parts]

    @_reads
    def get_by_lcsc(self, lcsc: str) -> dict[str, Any] | None:
        """Get a single component by LCSC code."""
        self._ensure_db()
        if not self._conn:
            return None
        return self._snapshot_part(get_by_lcsc(self._conn, lcsc, self._subcategories))

    @_reads
    def get_part_snapshot(self, lcsc: str, *, gone: bool = False) -> dict[str, Any] | None:
        """jlc_get_part's answer from the database: the snapshot's part (get_by_lcsc's fields, prices
        after price with every price break when loaded: lookup.snapshot_prices), or, with gone and
        when the snapshot doesn't list it, the part kept after it left (lookup.sold_out_part's
        fields, its one prices tier, data_source.observed_at null); None when neither has it."""
        self._ensure_db()
        if not self._conn:
            return None
        part = get_by_lcsc(self._conn, lcsc, self._subcategories)
        if part is not None:
            return self._snapshot_part(add_snapshot_prices(self._conn, [part], self._price_tiers_as_of is not None)[0])
        if not gone or not self._has_sold_out:
            return None
        row = self._conn.execute("SELECT * FROM sold_out WHERE lcsc = ?", [lcsc.upper()]).fetchone()
        if row is None:
            return None
        kept = add_snapshot_prices(self._conn, [sold_out_part(row, self._subcategories)], False)[0]
        kept["data_source"] = {"kind": "snapshot", "provider": "JLCPCB", "observed_at": None}
        return kept

    @_reads
    def get_maker_datasheet(self, lcsc: str) -> str | None:
        """The maker's own datasheet link, where JLCPCB lists one besides its copy (which can be an old
        revision): refreshed weekly by the scrape. None for other parts and for an older database."""
        self._ensure_db()
        if not self._conn:
            return None
        try:
            row = self._conn.execute("SELECT url FROM maker_datasheets WHERE lcsc = ?", (lcsc.upper(),)).fetchone()
        except sqlite3.OperationalError:  # a DB built before 0.10.15 has no such table
            return None
        return row["url"] if row else None

    @_reads
    def get_easyeda_seed(self, lcsc: str) -> FootprintAnswer | None:
        """Seeded EasyEDA footprint answer for a part (data/easyeda/footprints.csv), or None."""
        self._ensure_db()
        if not self._conn:
            return None
        try:
            row = self._conn.execute(
                "SELECT has_footprint, symbol_uuid, footprint_uuid, checked_at FROM easyeda_footprints WHERE lcsc = ?",
                (lcsc,),
            ).fetchone()
        except sqlite3.OperationalError:  # a DB built before 0.6.0 has no seed table
            return None
        if row is None:
            return None
        return FootprintAnswer(bool(row["has_footprint"]), row["symbol_uuid"], row["footprint_uuid"], row["checked_at"])

    @_reads
    def get_easyeda_pads(self, footprint_uuid: str) -> tuple[list[dict[str, Any]], float] | None:
        """Seeded pads for a footprint (data/easyeda/pads.csv) and when they were fetched, or None."""
        self._ensure_db()
        if not self._conn:
            return None
        try:
            row = self._conn.execute(
                "SELECT pads, fetched_at FROM easyeda_pads WHERE footprint_uuid = ?", (footprint_uuid,)
            ).fetchone()
        except sqlite3.OperationalError:  # a DB built before 0.9.4 has no pads table
            return None
        if row is None:
            return None
        pads = unpack_pads(row["pads"])
        return None if pads is None else (pads, float(row["fetched_at"]))

    @_reads
    def pcba_type_loaded(self) -> bool:
        """Whether the catalog has JLCPCB's PCBA types (scraped since 0.8.4; older data has none)."""
        self._ensure_db()
        if not self._conn:
            return False
        if self._pcba_type_loaded is None:
            try:
                self._pcba_type_loaded = self._conn.execute(
                    "SELECT 1 FROM components WHERE pcba_type IS NOT NULL LIMIT 1").fetchone() is not None
            except sqlite3.OperationalError:  # a DB built before 0.8.4 has no column
                self._pcba_type_loaded = False
        return self._pcba_type_loaded

    @_reads
    def easyeda_seed_size(self) -> int:
        """Rows in the seeded EasyEDA footprint table (0 for a DB built before 0.6.0)."""
        self._ensure_db()
        if not self._conn:
            return 0
        try:
            return self._conn.execute("SELECT COUNT(*) FROM easyeda_footprints").fetchone()[0]
        except sqlite3.OperationalError:
            return 0

    @_reads
    def get_by_mpn(self, mpn: str, *, match_info: dict[str, Any] | None = None,
                   with_prices: bool = False, full_text: bool = True,
                   maker: Callable[[str | None], bool] | None = None) -> list[dict[str, Any]]:
        """Find components by manufacturer part number.

        Tries exact/separator/packing/alias matches, FTS, then annotated alternatives.
        with_prices adds each part's prices (lookup.snapshot_prices) after its price.
        full_text=False and maker: as lookup.get_by_mpn's.
        """
        self._ensure_db()
        if not self._conn:
            return []
        parts = get_by_mpn(self._conn, mpn, self._subcategories, match_info=match_info,
                           full_text=full_text, maker=maker)
        if with_prices:
            parts = add_snapshot_prices(self._conn, parts, self._price_tiers_as_of is not None)
        return self._snapshot_parts(parts)

    @_reads
    def get_sold_out_by_mpn(self, mpn: str, *, match_info: dict[str, Any] | None = None,
                            with_prices: bool = False,
                            maker: Callable[[str | None], bool] | None = None) -> list[dict[str, Any]]:
        """Parts kept after they left the snapshot (stock None, gone, gone_since, last_stock: lookup.sold_out_part)
        that match a part number by get_by_mpn's rules, without full-text matches. with_prices adds
        prices: the last 1-piece price the snapshot had. maker: as lookup.get_by_mpn's. [] for a
        database built before 0.10.0."""
        self._ensure_db()
        if match_info is not None:
            match_info.clear()
        if not self._conn or not self._has_sold_out:
            return []
        parts = get_by_mpn(self._conn, mpn, self._subcategories, match_info=match_info, sold_out=True, maker=maker)
        if with_prices:
            # No price breaks for them, ever: one tier (the last 1-piece price) or none. A BOM client
            # looks a result with one break or fewer up live by its lcsc for current stock, and a
            # gone part's stock is exactly what it needs to check (see its row in jlc_get_parts too)
            parts = add_snapshot_prices(self._conn, parts, False)
        # Not observed in this snapshot: what's kept is from before gone_since (last_stock from the
        # last scrape that listed it, price up to a week older), a time not kept, so observed_at is
        # null and gone_since dates it
        for part in parts:
            part["data_source"] = {"kind": "snapshot", "provider": "JLCPCB", "observed_at": None}
        return parts

    @_reads
    def get_sold_out_rows(self, lcsc_codes: list[str]) -> dict[str, dict[str, Any] | None]:
        """jlc_get_parts' rows for parts that left the snapshot (lookup.get_sold_out_rows), None for codes not kept."""
        self._ensure_db()
        if not self._conn or not self._has_sold_out:
            return {code.upper(): None for code in lcsc_codes}
        return get_sold_out_rows(self._conn, lcsc_codes, self._subcategories)

    @_reads
    def get_by_lcsc_batch(self, lcsc_codes: list[str]) -> dict[str, dict[str, Any] | None]:
        """Get multiple components by LCSC codes in a single query."""
        self._ensure_db()
        if not self._conn:
            return {}
        return {code: self._snapshot_part(part) for code, part in get_by_lcsc_batch(self._conn, lcsc_codes, self._subcategories).items()}

    @_reads
    def get_snapshot_rows(self, lcsc_codes: list[str]) -> dict[str, dict[str, Any] | None]:
        """jlc_get_parts' rows for LCSC codes in one query (lookup.snapshot_row), None when not listed.
        No data_source per row: the reply gives the snapshot's times once."""
        self._ensure_db()
        if not self._conn:
            return {code.upper(): None for code in lcsc_codes}
        return get_snapshot_rows(self._conn, lcsc_codes, self._subcategories,
                                 with_tiers=self._price_tiers_as_of is not None)

    @_reads
    def find_alternative_candidates(
        self,
        original: dict[str, Any],
        subcategory: str,
        subcategory_id: int,
        min_stock: int = DEFAULT_MIN_STOCK,
        library_type: str | None = None,
        accept: Callable[[dict[str, Any]], bool] | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """Parts that can meet the original's compatibility rules, no-fee first, then by stock.

        find_alternatives reports database errors separately from an empty retrieval.
        """
        self._ensure_db()
        if not self._conn:
            raise sqlite3.OperationalError("Component database unavailable")
        try:
            parts = find_alternative_candidates(
                conn=self._conn,
                subcategories=self._subcategories,
                original=original,
                subcategory=subcategory,
                subcategory_id=subcategory_id,
                min_stock=min_stock,
                library_type=library_type,
                accept=accept,
                limit=limit,
            )
            return CandidateBatch(self._snapshot_parts(parts), **getattr(parts, "retrieval", {}))
        except sqlite3.Error:
            logger.warning("Alternative candidates query failed for %s", original.get("lcsc"), exc_info=True)
            raise

    @_reads
    def subcategory_parts(
        self,
        subcategory_id: int,
        min_stock: int = DEFAULT_MIN_STOCK,
        library_type: str | None = None,
        limit: int = 500,
    ) -> list[dict[str, Any]]:
        """In-stock parts of a subcategory from any maker, no-fee first, then by stock (RF similar
        parts). Database errors propagate to the alternatives stage report."""
        self._ensure_db()
        if not self._conn:
            raise sqlite3.OperationalError("Component database unavailable")
        try:
            return self._snapshot_parts(subcategory_parts(
                conn=self._conn,
                subcategories=self._subcategories,
                subcategory_id=subcategory_id,
                min_stock=min_stock,
                library_type=library_type,
                limit=limit,
            ))
        except sqlite3.Error:
            logger.warning("Subcategory parts query failed for %s", subcategory_id, exc_info=True)
            raise

    def _row_to_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        """Convert a database row to a component dict."""
        return row_to_dict(row, self._subcategories)

    @_reads
    def get_categories_for_client(self) -> list[dict[str, Any]]:
        """Export categories in format expected by JLCPCBClient.set_categories()."""
        self._ensure_db()
        if not self._conn:
            return []
        return get_categories_for_client(self._conn, self._subcategories)

    @_reads
    def list_attributes(
        self,
        subcategory_id: int | None = None,
        subcategory_name: str | None = None,
        sample_size: int = 1000,
    ) -> dict[str, Any]:
        """List available filterable attributes for a subcategory."""
        self._ensure_db()
        if not self._conn:
            return {"error": "Database not available"}
        return list_attributes(
            conn=self._conn,
            subcategories=self._subcategories,
            subcategory_name_to_id=self._subcategory_name_to_id,
            subcategory_id=subcategory_id,
            subcategory_name=subcategory_name,
            sample_size=sample_size,
        )

    @_reads
    def get_stats(self) -> dict[str, Any]:
        """Get database statistics."""
        self._ensure_db()
        if not self._conn:
            return {"error": "Database not available"}
        return get_stats(self._conn, self._categories, self._subcategories)


# Global instance with thread safety
_db: ComponentDatabase | None = None
_db_lock = threading.Lock()


def get_db() -> ComponentDatabase:
    """Get or create the global database instance (thread-safe)."""
    global _db
    if _db is None:
        with _db_lock:
            # Double-check locking pattern
            if _db is None:
                _db = ComponentDatabase()
    return _db


def close_db() -> None:
    """Close the global database instance (thread-safe)."""
    global _db
    with _db_lock:
        if _db:
            _db.close()
            _db = None
