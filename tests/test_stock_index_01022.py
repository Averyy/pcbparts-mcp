"""0.10.22: a minimum stock that nearly every part meets keeps searches off the stock index.

SQLite chose idx_stock for broad searches ("0603", "1%", "x5r") although the default minimum keeps all
but a handful of parts, and fetched their rows one by one across the table: 0.8-2 s each, holding
database workers that single-part lookups then waited behind. The rows are the same either way.
Catalog-backed tests compare replies, not part numbers, so the daily data can change under them."""
import pytest

import pcbparts_mcp.server as server
from pcbparts_mcp.search import engine
from pcbparts_mcp.search.query_builder import STOCK_INDEX_MIN, build_stock_clause


def test_clause_by_minimum():
    assert build_stock_clause(0) == ("", [])
    assert build_stock_clause(10) == ("AND +stock >= ?", [10])
    assert build_stock_clause(STOCK_INDEX_MIN - 1) == ("AND +stock >= ?", [STOCK_INDEX_MIN - 1])
    # a minimum few parts meet narrows the search enough for the index
    assert build_stock_clause(STOCK_INDEX_MIN) == ("AND stock >= ?", [STOCK_INDEX_MIN])
    # a query sorted by stock with a small LIMIT reads the index in order and stops early
    assert build_stock_clause(10, ordered_by_stock=True) == ("AND stock >= ?", [10])


async def _traced(**kwargs):
    db = server.get_db()
    db._ensure_db()
    queries = []
    db.set_trace_callback(queries.append)
    try:
        reply = await server.jlc_search(**kwargs)
    finally:
        db.set_trace_callback(None)
    assert "error" not in reply, reply.get("error")
    return reply, queries


async def test_search_page_and_count_skip_the_index():
    reply, queries = await _traced(query="0603", limit=5)
    if not reply["total"]:
        pytest.skip("no 0603 part is stocked")
    searches = [q for q in queries if "FROM components" in q and "stock >=" in q]
    assert searches, queries
    assert all("+stock >= " in q for q in searches if "LIMIT 3" not in q), searches


async def test_unlisted_examples_keep_the_index():
    """The examples of parts a range filter leaves out unlisted are the best-stocked few: that query
    reads idx_stock in order and stops, so it keeps the plain clause (5v searches got ~100 ms slower)."""
    reply, queries = await _traced(query="5v", limit=3)
    if not reply.get("unlisted"):
        pytest.skip("no part leaves Voltage Rating unlisted")
    examples = [q for q in queries if "ORDER BY stock DESC, lcsc LIMIT" in q]
    assert examples and all("+stock" not in q and "stock >= " in q for q in examples), examples
    page = [q for q in queries if q not in examples and "LIMIT" in q and "stock >=" in q]
    assert page and all("+stock >= " in q for q in page), page


@pytest.mark.parametrize("kwargs", [
    {"query": "0603"}, {"query": "1%"}, {"query": "x5r"}, {"query": "5v"}, {"query": "resistor", "min_stock": 1000},
    {"query": "0603", "min_stock": 50000}, {"query": "capacitor", "library_type": "basic"},
    {"subcategory_name": "MOSFETs", "spec_filters": [{"name": "Drain Source Voltage (Vdss)", "op": ">=", "value": "30V"}]},
], ids=["0603", "pct", "x5r", "5v", "res1k", "0603_50k", "basic", "mosfet"])
async def test_same_reply_as_the_indexed_clause(monkeypatch, kwargs):
    def indexed(min_stock, *, ordered_by_stock=False):
        return ("AND stock >= ?", [min_stock]) if min_stock > 0 else ("", [])

    def comparable(reply):
        assert "error" not in reply, reply.get("error")
        return {key: value for key, value in reply.items() if key not in ("elapsed_ms", "timing")}

    now = comparable(await server.jlc_search(limit=20, **kwargs))
    monkeypatch.setattr(engine, "build_stock_clause", indexed)
    before = comparable(await server.jlc_search(limit=20, **kwargs))
    assert now == before
