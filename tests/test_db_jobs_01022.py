"""0.10.22: database jobs by tool (db_jobs) and the lookup pool. Fake executors and clocks, no real delays.

Prod had database jobs wait up to 11 s for a worker with nothing saying which calls held the workers;
single-part reads (0.2 ms) waited behind broad searches in the same pool."""

import asyncio
import json
import threading

from pcbparts_mcp import config, db_worker, stats
from pcbparts_mcp.stats import UsageStats

from test_db_pressure import Executor
from test_usage_stats import Clock


def jobs(usage, day=0):
    return usage.summary()["days"][day]["db_jobs"]


def test_slow_and_waited_by_tool_pools_and_totals():
    clock = Clock()
    usage = UsageStats(clock=clock)
    assert config.DB_SLOW_SECONDS == 1.0
    usage.record_db_slow(0.999, "jlc_search")  # under the threshold: not slow
    usage.record_db_slow(1.0, "jlc_search")
    usage.record_db_slow(2.5, "jlc_search")
    usage.record_db_slow(1.2, None)  # outside a tool call
    usage.record_db_slow(1.5, "Not A Label")
    usage.record_db_wait(0.05, True, tool="jlc_get_part", pool="lookups")  # started without waiting
    usage.record_db_wait(0.3, True, tool="jlc_get_part", pool="lookups")
    usage.record_db_wait(4.0, True, tool="jlc_search", pool="components")
    usage.record_db_wait(0.2, False, tool=None, pool="boards")
    usage.record_db_wait(0.2, False, tool="board_get", pool="elsewhere")  # not a pool db_jobs names
    day = jobs(usage)
    assert day["slow"] == {"jlc_search": {"jobs": 2, "longest_ms": 2500}, "background": {"jobs": 1, "longest_ms": 1200},
                           "unknown": {"jobs": 1, "longest_ms": 1500}}
    assert day["slow_hours"] == [0] * 21 + [4, 0, 0]
    assert day["waited"] == {"jlc_get_part": {"jobs": 1, "longest_ms": 300}, "jlc_search": {"jobs": 1, "longest_ms": 4000},
                             "background": {"jobs": 1, "longest_ms": 200}, "board_get": {"jobs": 1, "longest_ms": 200}}
    assert day["pools"] == {"lookups": 2, "components": 1, "boards": 1}
    # db_waits keeps its shape; both component pools count as components
    assert usage.summary()["days"][0]["db_waits"]["components"]["jobs"] == 3
    clock.advance(86400)
    usage.record_db_slow(3.0, "jlc_search")
    usage.record_db_wait(0.0, True, tool="jlc_get_parts", pool="lookups")
    total = usage.summary()["totals"]["db_jobs"]
    assert total["slow"]["jlc_search"] == {"jobs": 3, "longest_ms": 3000}
    assert total["slow_hours"] == [0] * 21 + [5, 0, 0]
    assert total["pools"] == {"lookups": 3, "components": 1, "boards": 1}
    for text in ("db_jobs", "0.10.22", "1 s ", "slow_hours", "background", "lookups"):
        assert text in usage.summary()["about"]


def test_old_days_null_malformed_dropped_and_counts_survive_restart(tmp_path):
    path = tmp_path / "stats.json"
    path.write_text(json.dumps({"days": {
        "2026-10-16": {},
        "2026-10-17": {"db_jobs": {"slow": {"jlc_search": {"jobs": 2, "longest_ms": 1500}, "Bad Label": {"jobs": 9},
                                            "jlc_get_part": "nope"},
                                   "slow_hours": [1] * 24, "waited": [], "pools": {"lookups": 4, "nowhere": 3}}},
    }}), encoding="utf-8")
    usage = UsageStats(clock=Clock())
    usage.open(path)
    summary = usage.summary()
    old, today = summary["days"][1], summary["days"][0]
    assert old["db_jobs"] is None
    assert today["db_jobs"] == {"slow": {"jlc_search": {"jobs": 2, "longest_ms": 1500}}, "slow_hours": [1] * 24,
                                "waited": {}, "pools": {"lookups": 4}}
    usage.record_db_slow(1.25, "jlc_search")
    usage.save()
    again = UsageStats(clock=Clock())
    again.open(path)
    assert jobs(again)["slow"]["jlc_search"] == {"jobs": 3, "longest_ms": 1500}
    # a range of days none of which recorded db_jobs totals null
    before = tmp_path / "before.json"
    before.write_text(json.dumps({"days": {"2026-10-16": {}}}), encoding="utf-8")
    only_old = UsageStats(clock=Clock())
    only_old.open(before)
    assert only_old.summary()["totals"]["db_jobs"] is None


async def test_run_db_counts_a_slow_job_under_the_calling_tool(monkeypatch):
    clock, mono = Clock(), Clock(0)
    usage, pool = UsageStats(clock=clock), Executor()
    monkeypatch.setattr(stats, "usage", usage)
    monkeypatch.setattr(db_worker, "database_pressure", db_worker.DatabasePressure(mono))
    monkeypatch.setattr(db_worker, "COMPONENT_POOL", pool)
    seen = []

    def search():
        seen.append(stats.current_tool.get())  # the call's tool reaches the worker
        mono.advance(2.5)
        return "page"

    async def call():
        token = stats.current_tool.set("jlc_search")
        try:
            return await db_worker.run_db(pool, search)
        finally:
            stats.current_tool.reset(token)

    task = asyncio.create_task(call())
    await pool.submitted.wait()
    mono.advance(0.4)  # waited for a worker
    pool.run()
    assert await task == "page"
    await asyncio.sleep(0)  # the counting callbacks run on the loop
    assert seen == ["jlc_search"]
    day = jobs(usage)
    assert day["slow"] == {"jlc_search": {"jobs": 1, "longest_ms": 2500}}
    assert day["waited"] == {"jlc_search": {"jobs": 1, "longest_ms": 400}}
    assert day["pools"] == {"components": 1}


async def test_lookup_pool_counts_as_components(monkeypatch):
    usage, pool = UsageStats(clock=Clock()), Executor()
    monkeypatch.setattr(stats, "usage", usage)
    monkeypatch.setattr(db_worker, "database_pressure", db_worker.DatabasePressure(Clock(0)))
    monkeypatch.setattr(db_worker, "LOOKUP_POOL", pool)
    task = asyncio.create_task(db_worker.run_db(pool, lambda: "row"))
    await pool.submitted.wait()
    pool.run()
    assert await task == "row"
    await asyncio.sleep(0)
    summary = usage.summary()["days"][0]
    assert summary["db_waits"]["components"]["jobs"] == 1
    assert summary["db_jobs"]["pools"] == {"lookups": 1}
    assert summary["db_jobs"]["slow"] == {}  # a quick job isn't slow


async def test_single_part_reads_answer_while_every_search_worker_is_busy():
    """Every COMPONENT_POOL worker is held: a BOM check (jlc_get_parts, on LOOKUP_POOL) still answers."""
    import pcbparts_mcp.server as server

    workers = db_worker.COMPONENT_POOL._max_workers
    release = threading.Event()
    inside = threading.Semaphore(0)

    def held():
        inside.release()
        assert release.wait(timeout=30)

    tasks = [asyncio.ensure_future(db_worker.run_db(db_worker.COMPONENT_POOL, held)) for _ in range(workers + 2)]
    try:
        for _ in range(workers):
            await asyncio.to_thread(inside.acquire)
        reply = await asyncio.wait_for(server.jlc_get_parts(["C7950"]), timeout=30)
        assert isinstance(reply, dict) and not release.is_set()
    finally:
        release.set()
        await asyncio.gather(*tasks)


async def test_cse_get_kicad_code_lookup_counts_under_its_tool(monkeypatch):
    """cse_get_kicad(lcsc=...) reads the catalog in ArgumentAliasMiddleware, before UsageStatsMiddleware
    names the call: the read still counts under cse_get_kicad, and the name is gone afterwards."""
    import mcp.types as types
    from fastmcp.server.middleware import MiddlewareContext

    import pcbparts_mcp.server as server

    class Db:
        def get_by_lcsc(self, code):
            return {"model": "LM358DR2G"}

    seen = []

    async def run(pool, fn, *args):
        seen.append((pool, stats.current_tool.get()))
        return fn(*args)

    async def call_next(context):
        return context.message.arguments

    monkeypatch.setattr(server, "get_db", lambda: Db())
    monkeypatch.setattr(server, "run_db", run)
    context = MiddlewareContext(message=types.CallToolRequestParams(name="cse_get_kicad", arguments={"lcsc": "C7950"}))
    assert await server.ArgumentAliasMiddleware().on_call_tool(context, call_next) == {"query": "LM358DR2G"}
    assert seen == [(db_worker.LOOKUP_POOL, "cse_get_kicad")]
    assert stats.current_tool.get() is None
