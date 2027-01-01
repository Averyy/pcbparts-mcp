"""Search engine for parametric component search."""

import json
import logging
import math
import re
import sqlite3
import time
from dataclasses import dataclass
from collections.abc import Callable
from typing import Any, Literal

from ..config import DEFAULT_MIN_STOCK
from ..mosfet import rds_gate_min_json, rds_on_at_drive
from ..alternatives import SPEC_PARSERS, DIMENSION_SPEC_FIELDS
from ..parsers import (
    RESISTANCE_MATCH_TOLERANCE, parse_dimensions_from_package, parse_esp32_module_memory, parse_frequency,
    parse_numeric_range, parse_resistance, parse_varistor_disc_mm, parse_voltage, parse_impedance_at_freq,
)
from ..subcategory_aliases import (
    CATEGORY_NOT_FOUND_HINT, SUBCATEGORY_NOT_FOUND_HINT,
    resolve_subcategory_name as _resolve_subcategory_name,
    find_similar_categories as _find_similar_categories,
    find_similar_subcategories as _find_similar_subcategories,
)
from .spec_filter import (
    CONNECTOR_COLUMN_NAMES, FUSE_ATTRIBUTE_MAP, NOMINAL_RANGE_SPECS, RANGE_SPECS, FuseFilter, PostFilterGroup, PostFilterMetadata, SpecFilter,
    connector_orientation, connector_value, dropout_at_load, dropout_at_load_json, dropout_loads,
    get_attribute_names, switch_circuit,
)
from .resolvers import expand_query_synonyms, expand_package, resolve_manufacturer
from .mpn import MPN_MATCH_NAMES, mpn_match_rank, normalize_mpn, looks_like_mpn
from .query_builder import (
    build_fts_clause,
    build_subcategory_clause,
    build_library_type_clause,
    build_stock_clause,
    build_package_clause,
    index_package_names,
    package_needs_catalog,
    package_has_constraints,
    resolve_package_constraints,
    build_manufacturer_clause,
    build_manufacturers_clause,
    build_mounting_type_clause,
    build_pcba_type_clause,
    build_spec_filter_clauses,
    build_sort_clause,
    listed_attribute_names,
    unlisted_clause,
)
from .result import row_to_dict
from .spec_sort import (
    SpecSort, dropout_sort_value, rds_on_at_drive_ohms, spec_sort_value_json, vf_at_current_json,
)

logger = logging.getLogger(__name__)


# Post-filtered searches check at most this many SQL matches (MOSFETs with a Vgs(th): ~29k, ~0.2s)
POST_FILTER_SCAN_ROWS = 50_000
# Parts named in each unlisted entry
_UNLISTED_EXAMPLES = 3

# A "±12V" output is a dual rail: two outputs with 24V across them, and a different pinout
_DUAL_RAIL_PREFIXES = ("±", "+/-", "+-")
_OUTPUT_VOLTAGE_NAMES = frozenset({"Output Voltage", "Vout"})


def _dual_rail(spec_filter: SpecFilter, attr_names_set: set[str]) -> bool | None:
    """For an output voltage filter, whether it asks for a dual rail ("±12V"); None for other specs
    (op amps list a dual supply as "±2.5V~±18V", which a single-supply filter still matches)."""
    if not attr_names_set & _OUTPUT_VOLTAGE_NAMES:
        return None
    return str(spec_filter.value).strip().startswith(_DUAL_RAIL_PREFIXES)


def _as_dual_rail(value: str, part_specs: dict[str, str]) -> str:
    """A rail pair LCSC writes as two outputs, as "±12V". "-12V、+12V" with the plus written is one
    (TRACO TMR 3-2422WI), and so is "-12V、12V" on an isolated module listing two outputs (TEN 8-4822).
    On a non-isolated regulator "-12V、12V" is one output wired either way (K7812-500R3; LCSC lists
    R-78E12-0.5 with two outputs), so it stays a 12V part."""
    items = [item.strip().replace(" ", "") for item in value.split("、")]
    if len(items) != 2 or any("~" in item for item in items):
        return value
    negative = [item for item in items if item.startswith("-")]
    positive = [item for item in items if not item.startswith("-")]
    if len(negative) != 1 or len(positive) != 1 or negative[0][1:] != positive[0].lstrip("+"):
        return value
    two_isolated = (part_specs.get("Number of Outputs", "").strip() == "2"
                    and any("isolation" in name.lower() for name in part_specs))
    return f"±{negative[0][1:]}" if positive[0].startswith("+") or two_isolated else value


def metric_thread_ok(text: str | None, thread: str) -> bool:
    """False when a part's text names only finer sizes of a metric thread: M2.5 for "M2"
    (SMTSO-M2.5-5.56-4-1.53), not M2 itself (SMTSO-M2-5.56-1.5-1.53, M2x5.56xL6.0)."""
    if not text:
        return True
    size = re.escape(thread)
    if not re.search(rf"{size}\.\d", text, re.IGNORECASE):
        return True
    return re.search(rf"(?<![A-Za-z0-9.]){size}(?![.\d])", text, re.IGNORECASE) is not None


def _signed_output(value: str, specs: dict[str, str]) -> str:
    value = _as_dual_rail(value, specs)
    if specs.get("Output Configuration", "").casefold() == "negative":
        return "、".join("~".join("-" + end.lstrip("+- ") for end in item.split("~"))
                        for item in value.split("、"))
    return value


def _impedance_passes(value: str, requested: str, operator: str) -> bool:
    observed = parse_impedance_at_freq(value)
    if observed is None:
        return False
    for target in requested.split("、"):
        pair = parse_impedance_at_freq(target)
        wanted = pair[0] if pair else parse_resistance(target)
        if wanted is None or ("@" in target and (pair is None or not math.isclose(observed[1], pair[1], rel_tol=0.02))):
            continue
        a, b = observed[0], wanted
        if ((operator == "=" and math.isclose(a, b, rel_tol=RESISTANCE_MATCH_TOLERANCE, abs_tol=1e-12))
                or (operator == ">=" and a >= b) or (operator == "<=" and a <= b)
                or (operator == ">" and a > b) or (operator == "<" and a < b)):
            return True
    return False


def _passes_post_filters(
    part_specs: dict[str, str],
    package: str | None,
    post_filter_metadata: list[PostFilterMetadata],
    subcategory_id: int | None = None,
) -> bool:
    """Whether a part's specs meet every filter SQL couldn't apply."""
    for index, item in enumerate(post_filter_metadata):
        if isinstance(item, PostFilterGroup):
            others = post_filter_metadata[:index] + post_filter_metadata[index + 1:]
            # Keep the other constraints in each alternative so range-window checks still
            # require the equality and inequalities to hold for the same listed item.
            return any(_passes_post_filters(part_specs, package, [*others, *metadata], subcategory_id)
                       for _, _, metadata in item.alternatives)

    # Several range filters on one attribute must hold for the same listed item: a dual supervisor's
    # "2.93V、4.55V" has no threshold in a 3.3-3.5V window, though 4.55 >= 3.3 and 2.93 <= 3.5
    windows: dict[frozenset[str], list[tuple[str, Any, float, bool | None]]] = {}
    for spec_filter, attr_names_set, parser, target_value in post_filter_metadata:
        if (attr_names_set & RANGE_SPECS and parser and target_value is not None and not isinstance(spec_filter, FuseFilter)
                and spec_filter.operator in (">=", "<=", ">", "<", "=")):
            windows.setdefault(frozenset(attr_names_set), []).append(
                (spec_filter.operator, parser, target_value, _dual_rail(spec_filter, attr_names_set)))
    for names, checks in windows.items():
        if len(checks) > 1 and not any(
                all(_range_passes(_signed_output(item, part_specs) if dual is not None else item, parser, op, target, dual) for op, parser, target, dual in checks)
                for name, value in part_specs.items() if name in names for item in re.split(r"[、;,]", value)):
            return False

    for spec_filter, attr_names_set, parser, target_value in post_filter_metadata:
        if (isinstance(spec_filter, FuseFilter) and spec_filter.subcategory_id is not None
                and spec_filter.subcategory_id != subcategory_id):
            continue
        if not parser or spec_filter.operator not in (">=", "<=", ">", "<", "=") or target_value is None:
            continue

        if "Impedance @ Frequency" in attr_names_set and "@" in spec_filter.value:
            if not any(_impedance_passes(value, spec_filter.value, spec_filter.operator)
                       for name, value in part_specs.items() if name in attr_names_set):
                return False
            continue
        if attr_names_set & RANGE_SPECS:
            dual = _dual_rail(spec_filter, attr_names_set)
            values = [v if dual is None else _signed_output(v, part_specs)
                      for name, v in part_specs.items() if name in attr_names_set]
            if not any(_range_passes(v, parser, spec_filter.operator, target_value, dual) for v in values):
                return False
            continue

        if spec_filter.name in NOMINAL_RANGE_SPECS:
            listed = [parse_numeric_range(value, parser) for name, value in part_specs.items() if name in attr_names_set]
            if not any(_range_passes(f"{(low + high) / 2}V", parser, spec_filter.operator, target_value)
                       for low, high in listed if low is not None and high is not None):
                return False
            continue

        part_value = None
        for attr_name, attr_value in part_specs.items():
            if attr_name in attr_names_set:
                part_value = parser(attr_value)
                if part_value is not None:
                    break

        if part_value is None and spec_filter.name in DIMENSION_SPEC_FIELDS:
            # Recover from package string when the spec field is "-" (null);
            # ~70% of null-height aluminum electrolytics encode dims here.
            diameter_mm, height_mm = parse_dimensions_from_package(package or "")
            part_value = diameter_mm if spec_filter.name == "Diameter" else height_mm

        if part_value is None:
            return False

        epsilon = abs(target_value) * 1e-9 if target_value != 0 else 1e-15

        # Frequency matching needs wider tolerance for RF components
        # Common bands like "2.4GHz WiFi" spans 2.4-2.5GHz, and databases
        # often store "2.45GHz" when users search "2.4GHz"
        is_frequency = any("frequency" in name.lower() for name in attr_names_set)
        if is_frequency:
            # Use 5% tolerance for frequency (allows 2.4GHz to match 2.45GHz)
            eq_epsilon = abs(target_value) * 0.05 if target_value != 0 else 1e-9
        elif parser is parse_resistance:
            eq_epsilon = abs(target_value) * RESISTANCE_MATCH_TOLERANCE if target_value != 0 else 1e-9
        else:
            # Use 1% tolerance for other specs
            eq_epsilon = abs(target_value) * 0.01 if target_value != 0 else 1e-9

        if spec_filter.operator == "=" and abs(part_value - target_value) > eq_epsilon:
            return False
        elif spec_filter.operator == ">=" and part_value < target_value - epsilon:
            return False
        elif spec_filter.operator == "<=" and part_value > target_value + epsilon:
            return False
        elif spec_filter.operator == ">" and part_value <= target_value + epsilon:
            return False
        elif spec_filter.operator == "<" and part_value >= target_value - epsilon:
            return False
    return True


def _signed(parser: Any, text: str) -> float | None:
    """parse_voltage("-15V") is 15; ranges need the sign ("-15V~-5V")."""
    value = parser(text)
    if value is not None and text.strip().startswith("-"):
        return -abs(value)
    return value


def _range_passes(value: str, parser: Any, operator: str, target: float, dual: bool | None = None) -> bool:
    """A range-valued spec ("2.7V~5.5V", "1.71V~1.89V、2.25V~5.5V", "3.3V") against a filter:
    = : the target is inside one range; >= / > : one range reaches it; <= / < : one goes down to it.
    1% slack, as other "=" filters have; none on a frequency's bound (a 1.57-1.58GHz window leaves out
    1.56GHz). A filter's centre frequency keeps 1% on "=", not a band-style Frequency's 5%: 433.92MHz isn't
    428MHz. With `dual` set (output voltages), only items of that kind count: a ±12V module doesn't meet
    "12V", nor a single 12V output "±12V"."""
    share = 1e-9 if parser is parse_frequency and operator != "=" else 0.01
    slack = abs(target) * share if target else 1e-9
    for item in re.split(r"[、;,]", value):
        if dual is not None and item.strip().startswith(_DUAL_RAIL_PREFIXES) != dual:
            continue
        # Parse each interval as the index does, without spanning gaps between listed ranges.
        # Keep runtime's signed scalar values (e.g. a -12V output) as well as signed endpoints.
        low, high = parse_numeric_range(item, lambda text: _signed(parser, text))
        if low is None or high is None:
            continue
        low, high = min(low, high), max(low, high)
        if ((operator == "=" and low - slack <= target <= high + slack)
                or (operator == ">=" and high >= target - slack) or (operator == ">" and high > target)
                or (operator == "<=" and low <= target + slack) or (operator == "<" and low < target)):
            return True
    return False


def _spec_preference_rank(attributes: str | None, name: str, target: str) -> int:
    """Rank listed PD role/output matches (or a connector orientation) first, keeping parts with
    missing attributes."""
    for attr_name, value in json.loads(attributes or "[]"):
        if attr_name != name:
            continue
        if name == "Output Voltage":
            voltage = parse_voltage(target)
            if voltage is not None:
                for item in value.split("、"):
                    output = parse_voltage(item) if "~" not in item else None
                    if output is not None and math.isclose(output, voltage, rel_tol=1e-9, abs_tol=1e-12):
                        return 0
        elif name == "Mounting Type":
            # "right angle JST ZH": orientation first; parts that don't say (Through Hole) still come
            if connector_orientation(value) == connector_orientation(target):
                return 0
        elif target.casefold() in (item.strip().casefold() for item in value.split("、")):
            return 0
    return 1


class PostFilterPredicate:
    """SQL branch eligibility and the exact Python predicate shared by pages and facets."""

    def __init__(self, metadata: list[PostFilterMetadata]):
        self.metadata = metadata
        alternatives = [branch for item in metadata if isinstance(item, PostFilterGroup)
                        for branch in item.alternatives]
        self.sql = "".join(f", ({sql})" for sql, _, _ in alternatives)
        self.params = [p for _, values, _ in alternatives for p in values]
        flat = [entry for item in metadata
                for entry in ([item] if not isinstance(item, PostFilterGroup)
                              else [entry for _, _, branch in item.alternatives for entry in branch])]
        self.module_memory = any(f.name in ("Module Flash", "Module PSRAM") for f, *_ in flat)
        self.disc = any(f.name == "Disc Diameter" for f, *_ in flat)

    def passes(self, attributes, package, mpn, subcategory, eligibility) -> bool:
        try:
            specs = {name: value for name, value in json.loads(attributes)} if attributes else {}
        except (json.JSONDecodeError, TypeError, ValueError):
            specs = {}
        if self.module_memory:
            flash, psram = parse_esp32_module_memory(mpn)
            if flash is not None:
                specs["Module Flash"] = f"{flash}MB"
            if psram is not None:
                specs["Module PSRAM"] = f"{psram}MB"
        if self.disc:
            size = parse_varistor_disc_mm(mpn)
            specs["Disc Diameter"] = f"{size:g}mm" if size else specs.get("Diameter (φD)", "-")
        eligible = iter(eligibility)
        metadata = [PostFilterGroup([branch for branch in item.alternatives if next(eligible)])
                    if isinstance(item, PostFilterGroup) else item for item in self.metadata]
        return _passes_post_filters(specs, package, metadata, subcategory)


@dataclass
class CompiledSearch:
    """Resolved membership predicates, without ordering or pagination."""

    where_sql: str
    params: list[Any]
    post_filters: list[PostFilterMetadata]
    mpn_predicate: Callable[[str], bool] | None = None


# The SQL functions searches call. sqlite3 registers functions per connection, so every
# connection a search can run on needs them (register_search_functions).
SEARCH_FUNCTIONS: tuple[tuple[str, int, Callable[..., Any]], ...] = (
    ("mpn_match_rank", 3, mpn_match_rank),
    ("connector_value", 2, connector_value),
    ("spec_preference_rank", 3, _spec_preference_rank),
    ("rds_gate_min", 1, rds_gate_min_json),
    ("metric_thread_ok", 2, metric_thread_ok),
    ("switch_circuit", 1, switch_circuit),
    ("dropout_at_load", 2, dropout_at_load_json),
    ("rds_on_at_drive_ohms", 2, rds_on_at_drive_ohms),
    ("vf_at_current", 2, vf_at_current_json),
    ("dropout_sort_value", 2, dropout_sort_value),
    ("spec_sort_value", 2, spec_sort_value_json),
)


def register_search_functions(conn: sqlite3.Connection) -> None:
    """Give a connection the SQL functions searches call (again is harmless: each replaces itself)."""
    for name, arguments, function in SEARCH_FUNCTIONS:
        conn.create_function(name, arguments, function, deterministic=True)


class SearchEngine:
    """Search engine for parametric component queries.

    Handles SQL query building, execution, and result transformation.
    Instantiated once by ComponentDatabase after caches are loaded, and shared by its threads: each
    query runs on the calling thread's own connection (connection=), and the caches filled during
    searches (package catalog, fuse packages, spec-sort part types) are computed whole, then
    assigned, never changed in place, so two threads filling one at once only repeat the work.
    """

    def __init__(
        self,
        conn: sqlite3.Connection,
        subcategories: dict[int, dict[str, Any]],
        categories: dict[int, dict[str, Any]],
        subcategory_name_to_id: dict[str, int],
        category_name_to_id: dict[str, int],
        category_to_subcategories: dict[int, list[int]] | None = None,
        connection: Callable[[], sqlite3.Connection] | None = None,
        attribute_subcategories: dict[str, frozenset[int]] | None = None,
    ):
        """Initialize the search engine.

        Args:
            conn: SQLite connection (must have row_factory set); given the search functions
            subcategories: Dict mapping subcategory IDs to info
            categories: Dict mapping category IDs to info
            subcategory_name_to_id: Lowercase name -> ID mapping
            category_name_to_id: Lowercase name -> ID mapping
            category_to_subcategories: Pre-built category_id -> [subcategory_ids] mapping
            connection: Returns the connection the calling thread queries on, each with the
                search functions (ComponentDatabase: one per thread); default: always conn
            attribute_subcategories: Another engine's map for the same database; default: read from conn
        """
        register_search_functions(conn)
        self._connection = connection if connection is not None else (lambda: conn)
        # Counts only (why_empty's checks): no page of parts is fetched, so results stay empty
        self.count_only = False
        self._package_names: dict[str, list[str]] | None = None
        self._fuse_package_types: dict[str, frozenset[int]] = {}
        columns = {
            row[1] for row in conn.execute("PRAGMA table_info(components)")
        }
        self._connector_columns = CONNECTOR_COLUMN_NAMES <= columns
        self._mosfet_gate_column = "rds_gate_min_v" in columns
        self._mounting_column = "mounting" in columns
        self._temperature_columns = {"temp_min_c", "temp_max_c"} <= columns
        self._attribute_subcategories = (attribute_subcategories if attribute_subcategories is not None
                                         else self._read_attribute_subcategories(conn))
        self._sort_spec_subcategories: dict[str, tuple[dict[str, Any], ...]] = {}
        self._subcategories = subcategories
        self._categories = categories
        self._subcategory_name_to_id = subcategory_name_to_id
        self._category_name_to_id = category_name_to_id
        self._category_to_subcategories = category_to_subcategories or {}

    @property
    def _conn(self) -> sqlite3.Connection:
        """The connection this thread queries on."""
        return self._connection()

    @staticmethod
    def _read_attribute_subcategories(conn: sqlite3.Connection) -> dict[str, frozenset[int]]:
        """Attribute name -> the subcategories with parts that list it; empty for an older database."""
        found: dict[str, set[int]] = {}
        try:
            for name, subcategory_id in conn.execute("SELECT name, subcategory_id FROM attribute_subcategories"):
                found.setdefault(name, set()).add(subcategory_id)
        except sqlite3.OperationalError:
            return {}
        return {name: frozenset(ids) for name, ids in found.items()}

    def _listing_clause(self, spec_filters: list[SpecFilter], ignored: list[dict[str, str]],
                        use_index: bool) -> tuple[str, list[int]]:
        """Keep to the subcategories that list every filtered attribute, so a spec searched without a
        part type doesn't read every part's attributes. Leaves out no match."""
        unapplied = {entry["filter"] for entry in ignored}
        listing: frozenset[int] | None = None
        for spec_filter in spec_filters:
            if f"{spec_filter.name} {spec_filter.operator} {spec_filter.value}" in unapplied:
                continue
            if (names := listed_attribute_names(spec_filter)) is None:
                continue
            ids = frozenset().union(*(self._attribute_subcategories.get(name.lower(), ()) for name in names))
            listing = ids if listing is None else listing & ids
        if listing is None:
            return "", []
        column = "subcategory_id" if use_index else "+subcategory_id"
        return f"AND {column} IN ({','.join('?' * len(listing))})", sorted(listing)

    def _get_package_names(self) -> dict[str, list[str]]:
        names = self._package_names
        if names is None:
            names = index_package_names([
                row[0] for row in self._conn.execute("SELECT DISTINCT package FROM components WHERE package IS NOT NULL")
            ])
            self._package_names = names  # whole, never changed after
        return names

    def resolve_package_constraints(self, packages: list[str]) -> tuple[list[str], list[dict[str, str]]]:
        """Resolve unavailable suffixes using the catalog across all subcategories."""
        if not any(package_has_constraints(pkg) for pkg in packages):
            return packages, []
        return resolve_package_constraints(packages, self._get_package_names())

    def packages_are_resettable_fuses(self, packages: list[str]) -> bool:
        """Whether every requested package has resettable but no disposable fuses."""
        resettable = self.resolve_subcategory_name("Resettable Fuses")
        disposable = self.resolve_subcategory_name("Disposable fuses")
        if not packages or not resettable or not disposable:
            return False
        for package in packages:
            key = package.upper()
            types = self._fuse_package_types.get(key)
            if types is None:
                expanded = [package, *expand_package(package)]
                catalog = self._get_package_names() if any(package_needs_catalog(p) for p in expanded) else None
                clause, params = build_package_clause(expanded, catalog)
                types = frozenset(
                    row[0] for row in self._conn.execute(
                        "SELECT DISTINCT subcategory_id FROM components "
                        "WHERE subcategory_id IN (?, ?) AND stock >= ? " + clause,
                        [resettable, disposable, DEFAULT_MIN_STOCK, *params],
                    )
                )
                self._fuse_package_types[key] = types
            if types != {resettable}:
                return False
        return True

    def resolve_subcategory_name(self, name: str) -> int | None:
        """Resolve subcategory name to ID. Case-insensitive, supports partial match.

        Matching priority:
        Same order as subcategory_aliases.resolve_subcategory_name: alias, exact name, a plural's
        singular alias, shortest containing name, then the same words in another order.

        Returns:
            Subcategory ID if found, None otherwise.
        """
        return _resolve_subcategory_name(name, self._subcategory_name_to_id)

    def resolve_category_name(self, name: str) -> int | None:
        """Resolve category name to ID. Case-insensitive, supports partial match.

        Matching priority:
        1. Exact match
        2. Shortest containing match (most specific)

        Returns:
            Category ID if found, None otherwise.
        """
        name_lower = name.lower()

        # Exact match first
        if name_lower in self._category_name_to_id:
            return self._category_name_to_id[name_lower]

        # Collect all partial matches
        matches: list[tuple[str, int]] = []
        for cat_name_lower, cat_id in self._category_name_to_id.items():
            if name_lower in cat_name_lower:
                matches.append((cat_name_lower, cat_id))

        if not matches:
            return None

        # Return shortest match (most specific)
        matches.sort(key=lambda x: len(x[0]))
        return matches[0][1]

    def _find_similar_categories(self, name: str, limit: int = 5) -> list[dict[str, Any]]:
        """Categories closest to an unknown name (error suggestions)."""
        return _find_similar_categories(name, self._category_name_to_id, self._categories, limit)

    def _find_similar_subcategories(self, name: str, limit: int = 5) -> list[dict[str, Any]]:
        """Find subcategories similar to the given name (for error suggestions)."""
        return _find_similar_subcategories(
            name, self._subcategory_name_to_id, self._subcategories, limit
        )

    def _execute_search(
        self,
        query: str | None,
        subcategory_id: int | None,
        category_id: int | None,
        spec_filters: list[SpecFilter] | None,
        library_type: str | None,
        min_stock: int,
        expanded_packages: list[str],
        manufacturer: str | list[str] | None,
        mounting_type: str | None,
        match_all_terms: bool,
        sort_by: Literal["stock", "stock_asc", "price", "price_desc", "relevance"],
        prefer_no_fee: bool,
        limit: int,
        offset: int,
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
        """Execute a search query with pre-resolved parameters.

        This is the core search execution method. It builds SQL, executes queries,
        performs post-filtering, and returns results. Does NOT do parameter resolution
        or validation - callers must handle that.

        Args:
            query: FTS search query (already validated/expanded)
            subcategory_id: Resolved subcategory ID
            category_id: Resolved category ID
            spec_filters: List of SpecFilter objects
            library_type: Library type filter
            min_stock: Minimum stock threshold
            expanded_packages: Pre-expanded package list
            manufacturer: Manufacturer name (already resolved)
            mounting_type: Mounting type filter
            match_all_terms: FTS AND/OR mode
            sort_by: Sort order
            prefer_no_fee: Whether to prefer basic/preferred parts
            limit: Maximum results to return
            offset: Pagination offset

        Returns:
            Dict with results, total, library_type_counts, no_fee_available
        """
        sql_parts = ["SELECT * FROM components WHERE 1=1"]
        count_parts = ["SELECT COUNT(*) FROM components WHERE 1=1"]
        params: list[Any] = []
        count_params: list[Any] = []

        # FTS clause
        if query:
            fts_sql, fts_params = build_fts_clause(query, match_all_terms, lcsc_codes)
            if fts_sql:
                sql_parts.append(fts_sql)
                count_parts.append(fts_sql)
                params.extend(fts_params)
                count_params.extend(fts_params)

        # Subcategory/category filter
        subcat_sql, subcat_params = build_subcategory_clause(
            subcategory_id, category_id, self._subcategories,
            self._category_to_subcategories, subcategory_ids,
        )
        if subcat_sql:
            sql_parts.append(subcat_sql)
            count_parts.append(subcat_sql)
            params.extend(subcat_params)
            count_params.extend(subcat_params)

        # Library type filter
        lib_type_sql = build_library_type_clause(library_type)
        if lib_type_sql:
            sql_parts.append(lib_type_sql)
            count_parts.append(lib_type_sql)
        if pcba_sql := build_pcba_type_clause(pcba_type):
            sql_parts.append(pcba_sql)
            count_parts.append(pcba_sql)

        # Stock filter
        stock_sql, stock_params = build_stock_clause(min_stock)
        stock_at = len(count_parts)  # its place in count_parts, for the unlisted counts below
        if stock_sql:
            sql_parts.append(stock_sql)
            count_parts.append(stock_sql)
            params.extend(stock_params)
            count_params.extend(stock_params)

        # Package filter
        package_names = self._package_names
        if package_names is None and any(package_needs_catalog(pkg) for pkg in expanded_packages):
            package_names = self._get_package_names()
        pkg_sql, pkg_params = build_package_clause(expanded_packages, package_names)
        if pkg_sql:
            sql_parts.append(pkg_sql)
            count_parts.append(pkg_sql)
            params.extend(pkg_params)
            count_params.extend(pkg_params)

        # Manufacturer filter
        if manufacturer:
            names = [manufacturer] if isinstance(manufacturer, str) else manufacturer
            mfr_sql, mfr_params = build_manufacturers_clause([resolve_manufacturer(name) for name in names])
            sql_parts.append(mfr_sql)
            count_parts.append(mfr_sql)
            params.extend(mfr_params)
            count_params.extend(mfr_params)

        # Mounting type filter
        if mounting_type:
            mount_sql, mount_params = build_mounting_type_clause(mounting_type, self._mounting_column)
            if mount_sql:
                sql_parts.append(mount_sql)
                count_parts.append(mount_sql)
                params.extend(mount_params)
                count_params.extend(mount_params)

        # Everything but the spec filters, for counting parts a filter leaves out unlisted. Its
        # examples are sorted by stock with a small LIMIT, so its stock filter keeps the index
        base_count_parts, base_count_params = list(count_parts), list(count_params)
        if stock_sql:
            base_count_parts[stock_at] = build_stock_clause(min_stock, ordered_by_stock=True)[0]

        # Spec filters
        post_filter_metadata: list[PostFilterMetadata] = []
        ignored_filters: list[dict[str, str]] = []
        if spec_filters:
            spec_sqls, spec_params_list, post_filter_metadata, ignored_filters = build_spec_filter_clauses(
                spec_filters, connector_columns=self._connector_columns,
                temperature_columns=self._temperature_columns,
            )
            if self._attribute_subcategories and not query and not subcat_sql:
                listing_sql, listing_ids = self._listing_clause(
                    spec_filters, ignored_filters, use_index=not (pkg_sql or manufacturer))
                spec_sqls = [listing_sql, *spec_sqls] if listing_sql else spec_sqls
                spec_params_list = [*listing_ids, *spec_params_list]
            for spec_sql in spec_sqls:
                sql_parts.append(spec_sql)
                count_parts.append(spec_sql)
            params.extend(spec_params_list)
            count_params.extend(spec_params_list)

        compiled = CompiledSearch(" ".join(count_parts).replace("SELECT COUNT(*) FROM components", "", 1),
                                  list(count_params), post_filter_metadata) if capture_plan else None

        # Sorting. A spec sort orders by the spec first (missing values last); library tier and stock
        # break ties. Its parameters go before the ranks', as its term goes before theirs.
        if spec_sort is not None:
            spec_sort = spec_sort.with_condition(spec_filters, gate_drive_v)
            spec_order, spec_order_params = spec_sort.order_sql()
            params.extend(spec_order_params)
        sort_clause = build_sort_clause(sort_by, prefer_no_fee, bool(query))
        ranks = []
        if part_number:
            ranks.append("mpn_match_rank(mpn, ?, manufacturer)")
            params.append(part_number)
        words = [w for w in dict.fromkeys((query or "").lower().split()) if len(w) > 1] \
            if not match_all_terms and sort_by not in ("price", "price_desc") and spec_sort is None else []
        if len(words) > 1:
            # Any-word searches: parts with more of the words first, then the usual order ("mPCIe card
            # latch standoff nut" led with an op-amp that matched one word on stock)
            text = "lower(coalesce(mpn, '') || ' ' || coalesce(manufacturer, '') || ' ' || coalesce(description, ''))"
            ranks.append("-(" + " + ".join(f"(instr({text}, ?) > 0)" for _ in words) + ")")
            params.extend(words)
        if gate_drive_v is not None:
            gate = "rds_gate_min_v" if self._mosfet_gate_column else "rds_gate_min(components.attributes)"
            ranks.append(f"CASE WHEN {gate} <= ? THEN 0 ELSE 1 END")
            params.append(gate_drive_v)
        # A connector's orientation sets its footprint, so it ranks before the maker and series
        # preferences ("JST ZH ... right angle" listed JST's vertical ZH before right-angle copies)
        orientation = [p for p in preferred_specs or [] if p.name == "Mounting Type"]
        for preference in orientation:
            ranks.append("spec_preference_rank(components.attributes, ?, ?)")
            params.extend([preference.name, preference.value])
        if connector_manufacturer:
            ranks.append("CASE WHEN manufacturer = ? THEN 0 ELSE 1 END")
            params.append(connector_manufacturer)
        if connector_series:
            if self._connector_columns:
                ranks.append("CASE WHEN upper(trim(reference_series)) = upper(?) THEN 0 ELSE 1 END")
            else:
                ranks.append(
                    "CASE WHEN EXISTS (SELECT 1 FROM json_each(components.attributes) j "
                    "WHERE json_extract(j.value, '$[0]') = 'Reference Series' "
                    "AND upper(trim(json_extract(j.value, '$[1]'))) = upper(?)) THEN 0 ELSE 1 END"
                )
            params.append(connector_series)
        for preference in (p for p in preferred_specs or [] if p.name != "Mounting Type"):
            ranks.append("spec_preference_rank(components.attributes, ?, ?)")
            params.extend([preference.name, preference.value])
        if ranks:
            sort_clause = sort_clause.replace("ORDER BY ", "ORDER BY " + ", ".join(ranks) + ", ", 1)
        if spec_sort is not None:
            sort_clause = sort_clause.replace("ORDER BY ", f"ORDER BY {spec_order}, ", 1)
        sql_parts.append(sort_clause)

        base_params = list(params)

        # Execute queries (post-filtered searches fetch their page in _post_filtered_page)
        sql = " ".join(sql_parts) + " LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        count_sql = " ".join(count_parts)

        # Combined count + library type distribution query
        lib_count_sql = count_sql.replace("SELECT COUNT(*)", "SELECT library_type, COUNT(*)")
        lib_count_sql += " GROUP BY library_type"
        mpn_counts = {"part_number": part_number, **dict.fromkeys(MPN_MATCH_NAMES, 0)} if part_number else None
        if part_number and not post_filter_metadata:
            lib_count_sql = count_sql.replace(
                "SELECT COUNT(*)", "SELECT library_type, COUNT(*), mpn_match_rank(mpn, ?, manufacturer) AS mpn_rank"
            ) + " GROUP BY library_type, mpn_rank"
            count_params.insert(0, part_number)

        # Defense-in-depth: list-param caps at the tool boundary keep real queries far from
        # SQLite's limits, but if a statement is still rejected (e.g. too many bound
        # variables), return a clean error dict rather than leak an unhandled exception.
        try:
            rows = [] if post_filter_metadata or self.count_only else self._conn.execute(sql, params).fetchall()
            if not post_filter_metadata and not self.count_only and offset == 0 and len(rows) < limit:
                # Every match is on this page: count it here, not with a second pass over the same match
                # (63 searches at once held prod's database for 30 s on 2026-11-30)
                lib_rows = self._page_counts(rows, part_number)
            else:
                lib_rows = self._conn.execute(lib_count_sql, count_params).fetchall()
        except sqlite3.OperationalError as exc:
            # A why_empty diagnostic search runs under a step/time budget; running out is expected,
            # and diagnostics reports it as budget_exhausted_or_busy. Logged as an error with a
            # traceback, it looked like a failed search (10 per 3,164-query corpus run).
            if hasattr(self, "diagnostic_deadline") and "interrupt" in str(exc).lower():
                raise
            logger.error("Search SQL execution failed", exc_info=True)
            return {
                "error": "Search failed: query too complex. Reduce the number of filters.",
                "results": [],
                "total": 0,
                "library_type_counts": {"basic": 0, "preferred": 0, "extended": 0},
                "no_fee_available": False,
            }

        lib_type_map = {"b": "basic", "p": "preferred", "e": "extended"}
        library_type_counts = {"basic": 0, "preferred": 0, "extended": 0}
        total = 0
        for row in lib_rows:
            lib_name = lib_type_map.get(row[0], row[0])
            count = row[1]
            if lib_name in library_type_counts:
                library_type_counts[lib_name] += count
            if mpn_counts is not None and not post_filter_metadata:
                mpn_counts[MPN_MATCH_NAMES[row[2]]] += count
            total += count

        if post_filter_metadata:
            # SQL can't apply these, so every candidate is checked: the page comes from the parts
            # that pass, and total counts them (the SQL count also had the ones that fail)
            results, library_type_counts, complete = self._post_filtered_page(
                sql_parts, base_params, post_filter_metadata, limit, offset, mpn_counts
            )
            total = sum(library_type_counts.values())
        else:
            results = [row_to_dict(row, self._subcategories) for row in rows]

        if part_number:
            for part in results:
                part["mpn_match"] = MPN_MATCH_NAMES[mpn_match_rank(part["model"], part_number, part["manufacturer"])]
        if gate_drive_v is not None:
            for part in results:
                part["rds_on_at_drive"] = rds_on_at_drive(part["specs"].get("RDS(on)", ""), gate_drive_v)
        if loads := dropout_loads(spec_filters):
            for part in results:
                if found := dropout_at_load(part["specs"].get("Voltage Dropout"), loads[0]):
                    volts, listed, scaled = found
                    part["dropout_at_load"] = {"load": f"{loads[0] * 1000:g}mA", "dropout": f"{volts * 1000:.0f}mV",
                                               "from": listed + (", scaled linearly" if scaled else "")}

        if spec_sort is not None:
            for part in results:
                part["sort_value"] = spec_sort.value_text(part["specs"])

        no_fee_available = library_type_counts["basic"] > 0 or library_type_counts["preferred"] > 0

        result = {
            "results": results,
            "total": total,
            "library_type_counts": library_type_counts,
            "no_fee_available": no_fee_available,
            "ignored_filters": ignored_filters,
        }
        if compiled is not None:
            result["_facet_plan"] = compiled
        if post_filter_metadata and not complete:
            result["counts_complete"] = False
        if spec_sort is not None:
            result["sort"] = spec_sort.summary(prefer_no_fee)
            # Missing values come last, so a first result without one means none of the matches list it
            if results and offset == 0 and results[0].get("sort_value") is None:
                result["sort"]["note"] = self._sort_unlisted_note(spec_sort, total, results[0].get("category"))
        if mpn_counts is not None:
            result["mpn_matches"] = mpn_counts
        if count_unlisted and spec_filters and not part_number:
            unlisted = self._unlisted_counts(base_count_parts, base_count_params, spec_filters)
            if unlisted:
                result["unlisted"] = unlisted
        return result

    @staticmethod
    def _page_counts(rows: list[sqlite3.Row], part_number: str | None) -> list[tuple]:
        """The count query's rows ((library type, count), or (library type, count, MPN match rank)
        with a part number) for a page that holds every match."""
        counts: dict[tuple, int] = {}
        for row in rows:
            key = (row["library_type"],) if not part_number else (
                row["library_type"], mpn_match_rank(row["mpn"], part_number, row["manufacturer"]))
            counts[key] = counts.get(key, 0) + 1
        return [(key[0], count, *key[1:]) for key, count in counts.items()]

    def _sort_unlisted_note(self, spec_sort: SpecSort, total: int, category: str | None) -> str:
        """Why a spec sort changed nothing: no match lists the spec (at its condition), and the part
        types that do list it, those in the matches' own category first."""
        label, parts = spec_sort.spec.label, f"{total} match{'es' if total != 1 else ''}"
        if spec_sort.at is not None:
            return f"None of the {parts} list {label} at that condition, so they're in the usual order."
        found = self._sort_spec_subcategories.get(label)
        if found is None:
            names = spec_sort.spec.names
            listed = " OR ".join("instr(attributes, ?) > 0" for _ in names)
            try:
                rows = self._conn.execute(
                    f"SELECT subcategory_id, COUNT(*) FROM components WHERE {spec_sort.spec.column} IS NOT NULL "
                    f"AND ({listed}) GROUP BY subcategory_id ORDER BY 2 DESC",
                    [json.dumps(name) for name in names]).fetchall()
            except sqlite3.OperationalError:
                rows = []
            found = tuple(self._subcategories[i] for i, _ in rows if i in self._subcategories)
            self._sort_spec_subcategories[label] = found
        where = [s["name"] for s in sorted(found, key=lambda s: s.get("category_name") != category)[:3]]
        return (f"None of the {parts} list {label}, so they're in the usual order"
                + (f"; parts in {', '.join(where)} list it." if where else "."))

    def _unlisted_counts(
        self, base_parts: list[str], base_params: list[Any], spec_filters: list[SpecFilter],
    ) -> list[dict[str, Any]]:
        """Per range filter, the parts that meet every other constraint but don't list its attribute,
        so the filter leaves them out unseen: a -40°C filter dropped AO3401A, one of the most-used
        Basic P-FETs, because LCSC lists its operating temperature as "-"."""
        found = []
        for spec_filter in spec_filters:
            clause = unlisted_clause(spec_filter, self._temperature_columns)
            if clause is None:
                continue
            others = [f for f in spec_filters if f is not spec_filter]
            sqls, other_params, metadata, _ = build_spec_filter_clauses(
                others, connector_columns=self._connector_columns, temperature_columns=self._temperature_columns,
            ) if others else ([], [], [], [])
            parts, params = [*base_parts, *sqls, clause[0]], [*base_params, *other_params, *clause[1]]
            # The best-stocked of them by name, to check by hand: several WS2812 variants list no
            # specs, and a supply filter left them out with only a count
            try:
                if metadata:
                    page, counts, _ = self._post_filtered_page(
                        ["SELECT * FROM components WHERE 1=1", *parts[1:], "ORDER BY stock DESC, lcsc"],
                        params, metadata, _UNLISTED_EXAMPLES, 0)
                    examples = [(p["lcsc"], p["model"]) for p in page]
                else:
                    sql = " ".join(parts).replace("SELECT COUNT(*)", "SELECT library_type, COUNT(*)", 1)
                    names = {"b": "basic", "p": "preferred", "e": "extended"}
                    counts = {names.get(lib, lib): n for lib, n in
                              self._conn.execute(sql + " GROUP BY library_type", params).fetchall()}
                    examples = self._conn.execute(
                        " ".join(parts).replace("SELECT COUNT(*)", "SELECT lcsc, mpn", 1)
                        + " ORDER BY stock DESC, lcsc LIMIT ?", [*params, _UNLISTED_EXAMPLES]).fetchall() \
                        if sum(counts.values()) else []
            except sqlite3.OperationalError:
                logger.warning("Unlisted count failed", exc_info=True)
                continue
            total = sum(counts.values())
            if total:
                found.append({"filter": f"{spec_filter.name} {spec_filter.operator} {spec_filter.value}",
                              "parts": total, "basic_preferred": counts.get("basic", 0) + counts.get("preferred", 0),
                              "most_stocked": [f"{lcsc} {model}" for lcsc, model in examples]})
        return found

    def _post_filtered_page(
        self,
        sql_parts: list[str],
        params: list[Any],
        post_filter_metadata: list[PostFilterMetadata],
        limit: int,
        offset: int,
        mpn_counts: dict[str, Any] | None = None,
    ) -> tuple[list[dict[str, Any]], dict[str, int], bool]:
        """Check SQL matches against post-filters. Returns the page, library counts of passing
        matches, and whether every match was checked (at most POST_FILTER_SCAN_ROWS are)."""
        # A branch's SQL and Python checks must both pass. Project SQL eligibility so an
        # SQL-only alternative (or a signed output's SQL guard) cannot pass another branch.
        predicate = PostFilterPredicate(post_filter_metadata)
        scan_sql = " ".join(sql_parts).replace(
            "SELECT * FROM components", f"SELECT rowid, attributes, package, mpn, library_type, subcategory_id, manufacturer{predicate.sql} FROM components", 1
        ) + " LIMIT ?"
        passed = 0
        library_counts = {"basic": 0, "preferred": 0, "extended": 0}
        library_names = {"b": "basic", "p": "preferred", "e": "extended"}
        scanned = 0
        page_ids: list[int] = []
        for row in self._conn.execute(scan_sql, [*predicate.params, *params, POST_FILTER_SCAN_ROWS]):
            rowid, attributes, package, mpn, library, subcategory, manufacturer = row[:7]
            if hasattr(self, 'diagnostic_deadline'):
                self.diagnostic_rows_remaining -= 1
                if self.diagnostic_rows_remaining < 0 or time.monotonic() >= self.diagnostic_deadline:
                    raise sqlite3.OperationalError('interrupted')
            scanned += 1
            if predicate.passes(attributes, package, mpn, subcategory, row[7:]):
                passed += 1
                if mpn_counts is not None:
                    mpn_counts[MPN_MATCH_NAMES[mpn_match_rank(mpn, mpn_counts["part_number"], manufacturer)]] += 1
                name = library_names.get(library, library)
                if name in library_counts:
                    library_counts[name] += 1
                if offset < passed <= offset + limit:
                    page_ids.append(rowid)
        results: list[dict[str, Any]] = []
        if page_ids:
            by_id = {
                row["rowid"]: row for row in self._conn.execute(
                    f"SELECT rowid, * FROM components WHERE rowid IN ({','.join('?' * len(page_ids))})", page_ids
                )
            }
            results = [row_to_dict(by_id[i], self._subcategories) for i in page_ids if i in by_id]
        return results, library_counts, scanned < POST_FILTER_SCAN_ROWS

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
        """Search components with parametric filtering.

        Args:
            query: Text search (FTS) for lcsc, mpn, manufacturer, description
            subcategory_id: Filter by subcategory ID
            subcategory_name: Filter by subcategory name
            category_id: Filter by category ID
            category_name: Filter by category name
            spec_filters: List of SpecFilter for attribute-based filtering
            library_type: Filter by library type
            prefer_no_fee: Sort preference for basic/preferred first
            min_stock: Minimum stock quantity
            package: Single package filter
            packages: Multiple package filter (OR logic)
            manufacturer: Manufacturer filter
            manufacturers: Several manufacturers (OR); replaces manufacturer
            mounting_type: Filter by mounting type ("Through Hole" or "SMD")
            match_all_terms: FTS matching mode
            sort_by: Sort order
            limit: Max results
            offset: Pagination offset
            subcategory_ids: Several subcategories (OR), used when no subcategory_id is given
            part_number: Full token shortened by the parser; rank and label MPN matches
            preferred_specs: Ordered equality preferences for sparse PD role/output attributes
            gate_drive_v: Rank listed RDS(on) at or below this gate drive first; retain unknowns
            lcsc_codes: The caller's whole query is LCSC codes; match each exactly, not as a prefix

        Returns:
            Search results with metadata
        """
        # Expand query synonyms
        if query:
            query = expand_query_synonyms(query)

        # Resolve subcategory_name to ID
        resolved_subcategory_id = subcategory_id
        resolved_subcategory_display_name: str | None = None
        if subcategory_name and not subcategory_id:
            resolved_subcategory_id = self.resolve_subcategory_name(subcategory_name)
            if resolved_subcategory_id is None:
                similar = self._find_similar_subcategories(subcategory_name, limit=5)
                return {
                    "error": f"Subcategory not found: '{subcategory_name}'",
                    "hint": SUBCATEGORY_NOT_FOUND_HINT,
                    "similar_subcategories": similar,
                    "results": [],
                    "total": 0,
                    "library_type_counts": {"basic": 0, "preferred": 0, "extended": 0},
                    "no_fee_available": False,
                }
            resolved_subcategory_display_name = self._subcategories[resolved_subcategory_id]["name"]

        # Resolve category_name to ID
        resolved_category_id = category_id
        resolved_category_display_name: str | None = None
        if category_name and not category_id:
            resolved_category_id = self.resolve_category_name(category_name)
            if resolved_category_id is None:
                return {
                    "error": f"Category not found: '{category_name}'",
                    "hint": CATEGORY_NOT_FOUND_HINT,
                    "similar_categories": self._find_similar_categories(category_name, limit=5),
                    "results": [],
                    "total": 0,
                    "library_type_counts": {"basic": 0, "preferred": 0, "extended": 0},
                    "no_fee_available": False,
                }
            resolved_category_display_name = self._categories[resolved_category_id]["name"]

        # Validate query
        if query:
            if len(query) > 500:
                return {
                    "error": "Query too long (max 500 characters)",
                    "results": [],
                    "total": 0,
                    "library_type_counts": {"basic": 0, "preferred": 0, "extended": 0},
                    "no_fee_available": False,
                }
            if any(ord(c) < 32 and c not in '\t\n\r' for c in query) or '\x00' in query:
                return {
                    "error": "Query contains invalid characters",
                    "results": [],
                    "total": 0,
                    "library_type_counts": {"basic": 0, "preferred": 0, "extended": 0},
                    "no_fee_available": False,
                }

            # Validate FTS will have searchable terms
            fts_sql, _ = build_fts_clause(query, match_all_terms)
            if not fts_sql:
                return {
                    "error": "Query contains no searchable terms",
                    "results": [],
                    "total": 0,
                    "library_type_counts": {"basic": 0, "preferred": 0, "extended": 0},
                    "no_fee_available": False,
                }

        # Expand packages
        expanded_packages: list[str] = []
        if packages:
            for pkg in packages:
                expanded_packages.extend(expand_package(pkg))
        elif package:
            expanded_packages = expand_package(package)

        searched = [resolved_subcategory_id] if resolved_subcategory_id else subcategory_ids
        if searched and all(self._subcategories.get(i, {}).get("name", "").lower() in FUSE_ATTRIBUTE_MAP for i in searched):
            # A fuse's literal 2016 package must survive the crystal SMD2016 expansion.
            expanded_packages = list(dict.fromkeys([*expanded_packages, *(packages or ([package] if package else []))]))

        # Automatic fuse ratings follow the searched family, including cross-family retries.
        # In a broad search each mapping applies only to its own subcategory.
        if spec_filters and any(isinstance(f, FuseFilter) for f in spec_filters):
            fuse_ids = [i for i in (searched or self._subcategories)
                        if self._subcategories[i]["name"].lower() in FUSE_ATTRIBUTE_MAP]
            mapped_filters = []
            for f in spec_filters:
                if not isinstance(f, FuseFilter) or not fuse_ids:
                    mapped_filters.append(f)
                    continue
                for i in fuse_ids:
                    mapped_filters.append(f.for_subcategory(
                        self._subcategories[i]["name"], None if searched and len(searched) == 1 else i,
                    ))
            spec_filters = mapped_filters

        # The list replaces the single name, as packages replaces package here and in jlc_stock_check
        maker_filter = manufacturers or manufacturer or None
        # Execute the search
        search_result = self._execute_search(
            query=query,
            subcategory_id=resolved_subcategory_id,
            category_id=resolved_category_id,
            spec_filters=spec_filters,
            library_type=library_type,
            min_stock=min_stock,
            expanded_packages=expanded_packages,
            manufacturer=maker_filter,
            mounting_type=mounting_type,
            match_all_terms=match_all_terms,
            sort_by=sort_by,
            prefer_no_fee=prefer_no_fee,
            limit=limit,
            offset=offset,
            subcategory_ids=None if resolved_subcategory_id else subcategory_ids,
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

        results = search_result["results"]
        total = search_result["total"]
        library_type_counts = search_result["library_type_counts"]
        no_fee_available = search_result["no_fee_available"]

        # MPN retry: If no results and query looks like a part number, try normalized variants
        mpn_retry_query: str | None = None
        if total == 0 and query and looks_like_mpn(query):
            variants = normalize_mpn(query)
            # Try each variant (skip first which is original)
            for variant in variants[1:]:
                retry_result = self._execute_search(
                    query=variant,
                    subcategory_id=resolved_subcategory_id,
                    category_id=resolved_category_id,
                    spec_filters=spec_filters,
                    library_type=library_type,
                    min_stock=min_stock,
                    expanded_packages=expanded_packages,
                    manufacturer=maker_filter,
                    mounting_type=mounting_type,
                    match_all_terms=match_all_terms,
                    sort_by=sort_by,
                    prefer_no_fee=prefer_no_fee,
                    limit=limit,
                    offset=offset,
                    subcategory_ids=None if resolved_subcategory_id else subcategory_ids,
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
                if retry_result["total"] > 0:
                    # Found results with normalized query
                    mpn_retry_query = variant
                    results = retry_result["results"]
                    total = retry_result["total"]
                    library_type_counts = retry_result["library_type_counts"]
                    no_fee_available = retry_result["no_fee_available"]
                    search_result = retry_result
                    break

        response: dict[str, Any] = {
            "results": results,
            "total": total,
            "page_info": {
                "limit": limit,
                "offset": offset,
                "returned": len(results),
            },
            "filters_applied": {
                "query": query,
                "subcategory_id": resolved_subcategory_id,
                "subcategory_name": subcategory_name,
                "subcategory_resolved": resolved_subcategory_display_name,
                "subcategory_ids": None if resolved_subcategory_id else subcategory_ids,
                "category_id": resolved_category_id,
                "category_name": category_name,
                "category_resolved": resolved_category_display_name,
                "spec_filters": [f.to_dict() for f in (spec_filters or [])],
                "library_type": library_type,
                **({"pcba_type": pcba_type} if pcba_type else {}),
                "prefer_no_fee": prefer_no_fee,
                "min_stock": min_stock,
                "package": package,
                "packages": packages,
                "manufacturer": manufacturer,
                "manufacturers": manufacturers,
                "match_all_terms": match_all_terms,
            },
            "library_type_counts": library_type_counts,
            "no_fee_available": no_fee_available,
        }
        if "_facet_plan" in search_result:
            response["_facet_plan"] = search_result["_facet_plan"]
        if "counts_complete" in search_result:
            response["counts_complete"] = search_result["counts_complete"]
        if "mpn_matches" in search_result:
            response["mpn_matches"] = search_result["mpn_matches"]
        if "sort" in search_result:
            response["sort"] = search_result["sort"]
        if search_result.get("ignored_filters"):
            response["ignored_filters"] = search_result["ignored_filters"]
        if search_result.get("unlisted"):
            response["unlisted"] = search_result["unlisted"]
        # A failed SQL execution returns only the error and empty counts.
        if search_result.get("error"):
            response["error"] = search_result["error"]

        # Add MPN retry info if we found results via normalization
        if mpn_retry_query:
            response["mpn_normalized"] = {
                "original_query": query,
                "matched_query": mpn_retry_query,
                "note": "Original query had no results; found matches using normalized MPN variant",
            }

        return response
