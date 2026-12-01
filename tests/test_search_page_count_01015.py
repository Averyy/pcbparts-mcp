"""0.10.15: a search whose matches all fit on its first page counts them from that page instead of
running the same text match again (each search's costliest step; 63 at once held prod's database for
30 s on 2026-11-30). The counts must be the ones the count query gives. Catalog-backed, offline."""

import pytest

from pcbparts_mcp.db import get_db

QUERIES = [dict(query="LM358"), dict(query="ESP32-S3 module"), dict(query="1N4148", library_type="basic"),
           dict(query="10k 0603 resistor", library_type="no_fee"), dict(query="AMS1117-3.3"),
           dict(query="USB-C connector 16 pin"), dict(query="TPS54331DR")]


def search(args, limit, trace=None):
    db = get_db()
    db._ensure_db()
    if trace is not None:
        db.set_trace_callback(trace.append)
    try:
        return db.search(**{"min_stock": 10, "library_type": "all", **args, "limit": limit})
    finally:
        if trace is not None:
            db.set_trace_callback(None)


@pytest.mark.parametrize("args", QUERIES, ids=[q["query"] for q in QUERIES])
def test_counts_match_the_count_query(args):
    queries = []
    whole = search(args, 100, queries)
    if whole.get("error") or whole["total"] >= 100 or not whole["total"]:
        pytest.skip(f"{args['query']}: {whole.get('total')} matches, not a page that holds them all")
    counted = search(args, 1)  # one row a page: the count query runs
    for key in ("total", "library_type_counts", "no_fee_available", "mpn_matches"):
        assert whole.get(key) == counted.get(key), key
    assert not [q for q in queries if "COUNT(*)" in q and "GROUP BY library_type" in q]


def test_a_full_page_still_runs_the_count():
    queries = []
    result = search({"query": "resistor"}, 5, queries)
    assert result["total"] > 5 and any("GROUP BY library_type" in q for q in queries)


@pytest.mark.parametrize("number", ["TPS54331", "LM358DR", "AMS1117-3.3", "SS34", "NE555"])
def test_part_number_match_counts_too(number):
    """With a part number the count query also groups by how well each part matches it (mpn_matches)."""
    whole = search({"query": number, "part_number": number}, 100)
    if whole.get("error") or not whole["total"] or whole["total"] >= 100:
        pytest.skip(f"{number}: {whole.get('total')} matches")
    counted = search({"query": number, "part_number": number}, 1)
    assert whole["mpn_matches"] == counted["mpn_matches"] and whole["total"] == counted["total"]



async def test_why_empty_next_call_is_as_strict_as_the_search():
    """Fable advice on 0.10.15: a non-strict search drops query words it can't apply ("2BLY") and its
    library check found 2 TVS diodes, but the suggested call was strict and refused that word."""
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
    from search_baseline import offline
    import pcbparts_mcp.server as server
    with offline():
        reply = await server.jlc_search(query="ESDCAN01-2BLY SOT-3 TVS diode", library_type="basic", limit=5)
        blocking = (reply.get("why_empty") or {}).get("blocking") or []
        if reply.get("total") or not blocking or not blocking[0].get("next_call"):
            pytest.skip("the catalog no longer has this case")
        call = blocking[0]["next_call"]["arguments"]
        assert call["strict"] is False
        followed = await server.jlc_search(**call)
        assert not followed.get("error") and followed["total"] == blocking[0]["matches_without"]
        strict = await server.jlc_search(query="ESDCAN01 SOT-3 TVS diode", library_type="basic", strict=True, limit=5)
        for entry in (strict.get("why_empty") or {}).get("blocking") or []:
            assert entry["next_call"] is None or entry["next_call"]["arguments"]["strict"] is True


def test_count_only_searches_give_the_same_counts():
    """why_empty's checks only need counts (0.10.15): no page of parts is fetched."""
    db = get_db()
    db._ensure_db()
    engine = db._search_engine if hasattr(db, "_search_engine") else None
    if engine is None:
        pytest.skip("no shared search engine")
    args = {"query": "10k 0603 resistor", "min_stock": 10, "library_type": None, "limit": 1}
    normal = engine.search(**args)
    engine.count_only = True
    try:
        counted = engine.search(**args)
    finally:
        engine.count_only = False
    assert counted["results"] == [] and normal["results"]
    for key in ("total", "library_type_counts", "no_fee_available"):
        assert counted[key] == normal[key], key


async def test_why_empty_reuses_the_hints_library_search(monkeypatch):
    """The hint's search without the library limit is why_empty's library check: run once, not twice,
    and the no-fee tier's count comes from its counts (no search of its own)."""
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
    from search_baseline import offline
    import pcbparts_mcp.server as server
    from pcbparts_mcp.search.engine import SearchEngine
    db = get_db()
    db._ensure_db()
    checks, queries = [], []
    real = SearchEngine.search

    def recorded(self, *args, **kwargs):
        if self.count_only:
            checks.append(kwargs.get("library_type"))
        return real(self, *args, **kwargs)

    monkeypatch.setattr(SearchEngine, "search", recorded)
    with offline():
        db.set_trace_callback(queries.append)
        try:
            reply = await server.jlc_search(query="10uF 25V 0402 capacitor", library_type="basic", limit=3)
        finally:
            db.set_trace_callback(None)
    if reply.get("total") or "why_empty" not in reply:
        pytest.skip("the catalog no longer has this case")
    assert [t["constraint"] for t in reply["why_empty"]["tested"]][:1] == ["library_type"]
    assert None not in checks  # the library check wasn't searched again; the others only counted
    assert not [q for q in queries if "library_type = 'p'" in q]  # 0.10.14 searched the preferred tier apart


async def test_the_hint_never_counts_negative_extended_parts():
    """The no-fee tier's own search can retry the part number and find more than the all-tier count
    ("MMSZ5250B-T": 2 preferred of 1): it said "and -1 extended"."""
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
    from search_baseline import offline
    import pcbparts_mcp.server as server
    with offline():
        for number in ("MMSZ5250B-T", "B5819WS-T"):
            reply = await server.jlc_search(query=number, library_type="basic", limit=3)
            assert " -" not in reply.get("hint", "").split(";", 1)[-1].split(".")[0], reply.get("hint")
            assert "-1 extended" not in reply.get("hint", "")
            import re
            if found := re.search(r"(\d+) parts? does? in other library tiers: (\d+) (?:preferred|basic)", reply.get("hint", "")):
                assert int(found.group(1)) >= int(found.group(2)), reply["hint"]  # "1 part ... 2 preferred"
