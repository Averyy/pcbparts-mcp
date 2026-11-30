"""0.10.15: how long JLCPCB requests waited for one of the client's shared slots (JLCPCB_CONCURRENT_LIMIT),
in /mcp/stats as jlcpcb_slot_waits (db_waits' shape) and upstream.jlcpcb.waited. Before, a slow JLCPCB
filling the slots showed only as timeouts. Fake clocks; no network or real delays."""

import asyncio
import json

import pytest

from pcbparts_mcp import stats
from pcbparts_mcp.client import JLCPCBClient
from pcbparts_mcp.stats import UsageStats

from test_usage_stats import Clock


def test_counts_like_db_waits():
    clock = Clock()
    usage = UsageStats(clock=clock)
    usage.record_jlcpcb_slot_wait(0)
    usage.record_jlcpcb_slot_wait(0.0999)
    usage.record_jlcpcb_slot_wait(12.5)
    clock.advance(3600)
    usage.record_jlcpcb_slot_wait(0.25)
    day = usage.summary()["days"][0]
    waits = day["jlcpcb_slot_waits"]
    assert waits["jobs"] == 4 and waits["waited"] == 2 and waits["longest_ms"] == 12500
    assert waits["waited_hours"] == [0] * 21 + [1, 1, 0] and waits["longest_ms_hours"] == [0] * 21 + [12500, 250, 0]
    assert set(waits) == {"jobs", "waited", "longest_ms", "waited_hours", "longest_ms_hours"}
    assert day["upstream"]["jlcpcb"]["waited"] == 2  # the dashboard's "waited for a free request slot" row
    clock.advance(86400)
    usage.record_jlcpcb_slot_wait(1)
    total = usage.summary()["totals"]["jlcpcb_slot_waits"]
    assert total["jobs"] == 5 and total["waited"] == 3 and total["longest_ms"] == 12500
    assert "jlcpcb_slot_waits (from 0.10.15" in usage.summary()["about"]


def test_kept_across_restarts_and_old_days(tmp_path):
    clock = Clock()
    path = tmp_path / "usage.json"
    usage = UsageStats(clock=clock)
    usage.open(path)
    usage.record_jlcpcb_slot_wait(3)
    usage.save()
    again = UsageStats(clock=clock)
    again.open(path)
    assert again.summary()["days"][0]["jlcpcb_slot_waits"]["longest_ms"] == 3000
    data = json.loads(path.read_text(encoding="utf-8"))
    for day in data["days"].values():
        day.pop("jlcpcb_slot_waits")  # a day saved before 0.10.15
    path.write_text(json.dumps(data), encoding="utf-8")
    older = UsageStats(clock=clock)
    older.open(path)
    assert older.summary()["days"][0]["jlcpcb_slot_waits"] is None  # not counted that day
    older.record_jlcpcb_slot_wait(0.5)
    assert older.summary()["days"][0]["jlcpcb_slot_waits"]["waited"] == 1


async def test_the_client_times_each_requests_wait(monkeypatch):
    """Three requests through one slot: the second and third wait while the first holds it."""
    import pcbparts_mcp.client as client_module
    monkeypatch.setattr(client_module, "JLCPCB_CONCURRENT_LIMIT", 1)
    usage = UsageStats(clock=Clock())
    monkeypatch.setattr(stats, "usage", usage)
    now = [100.0]
    client = JLCPCBClient()
    client._slot_clock = lambda: now[0]
    release = asyncio.Event()

    class Reply:
        status_code = 200
        retries = rotations = 0
        challenge_type = None

        def raise_for_status(self):
            pass

        def json(self):
            return {"code": 200, "data": {}}

    class Session:
        async def post(self, *args, **kwargs):
            await release.wait()
            now[0] += 4  # each request takes 4 s of the fake clock
            return Reply()

    client._jlcpcb_session = Session()
    tasks = [asyncio.ensure_future(client._request("https://jlcpcb.com", {"keyword": f"C{n}"})) for n in range(3)]
    for _ in range(5):
        await asyncio.sleep(0)
    release.set()
    await asyncio.gather(*tasks)
    waits = usage.summary()["days"][0]["jlcpcb_slot_waits"]
    assert waits["jobs"] == 3 and waits["waited"] == 2 and waits["longest_ms"] == 8000


async def test_a_wait_given_up_counts_too(monkeypatch):
    """Fable review: a lookup the 10 s fallback gives up while it waits for a slot left no trace, so
    the longest waits never reached the stat."""
    import pcbparts_mcp.client as client_module
    monkeypatch.setattr(client_module, "JLCPCB_CONCURRENT_LIMIT", 1)
    usage = UsageStats(clock=Clock())
    monkeypatch.setattr(stats, "usage", usage)
    now = [100.0]
    client = JLCPCBClient()
    client._slot_clock = lambda: now[0]
    hold = asyncio.Event()

    async def holder():
        async with client._jlcpcb_slot():
            await hold.wait()

    first = asyncio.ensure_future(holder())
    await asyncio.sleep(0)
    queued = asyncio.ensure_future(holder())
    await asyncio.sleep(0)
    now[0] += 12  # it waits 12 s, then the caller gives up
    queued.cancel()
    with pytest.raises(asyncio.CancelledError):
        await queued
    hold.set()
    await first
    waits = usage.summary()["days"][0]["jlcpcb_slot_waits"]
    assert waits["jobs"] == 2 and waits["waited"] == 1 and waits["longest_ms"] == 12000
