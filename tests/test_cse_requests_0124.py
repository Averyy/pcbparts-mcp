"""0.12.4: where a slow SamacSys call's time goes, in /mcp/stats as cse_requests: each request's own run
time, its wait for one of the client's shared slots, and searches asked again because the first
answer's status wasn't Success. Fake clocks; no network or real delays."""

import asyncio
import json

import httpx
import pytest

import pcbparts_mcp.cse as cse_module
from pcbparts_mcp import stats
from pcbparts_mcp.cse import CSEClient
from pcbparts_mcp.stats import UsageStats

from test_cse_retry import Fake, model
from test_usage_stats import Clock

EMPTY = {"requests": 0, "total_ms": 0, "longest_ms": 0}


def counts() -> dict:
    return stats.usage.summary()["days"][0]["cse_requests"]


@pytest.fixture
def usage(monkeypatch):
    usage = UsageStats(clock=Clock())
    monkeypatch.setattr(stats, "usage", usage)
    monkeypatch.setattr(cse_module, "CSE_RATE_LIMIT", 0)
    return usage


async def test_searches_are_timed_and_a_repeated_one_counted(usage):
    now = [100.0]

    async def sleep(seconds):
        now[0] += seconds

    replies = [(15, httpx.Response(200, json={"status": "F0R0", "parts": []})),
               (14, httpx.Response(200, json={"status": "Success", "partCount": 0, "parts": []})),
               (40, httpx.ReadTimeout("slow"))]

    def answer(request):
        seconds, reply = replies.pop(0)
        now[0] += seconds
        if isinstance(reply, Exception):
            raise reply
        return reply

    client = CSEClient(sleep=sleep, monotonic=lambda: now[0])
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    try:
        await client.search("P1")
        with pytest.raises(ValueError):
            await client.search("P2")
    finally:
        await client.close()
    day = counts()
    assert day["searches"] == {"requests": 3, "total_ms": 69000, "longest_ms": 40000}
    assert day["asked_again"] == 1 and day["downloads"] == EMPTY
    assert day["slot_waits"] == {"requests": 3, "total_ms": 0, "longest_ms": 0}


async def test_a_model_download_is_timed_as_one(usage, monkeypatch):
    monkeypatch.setattr(cse_module, "CSE_USER", "user")
    monkeypatch.setattr(cse_module, "CSE_PASS", "pass")
    fake = Fake((12, model()))
    try:
        assert "error" not in await fake.client.get_kicad(part_id=7)
    finally:
        await fake.client.close()
    assert counts()["downloads"] == {"requests": 1, "total_ms": 12000, "longest_ms": 12000}
    assert counts()["searches"] == EMPTY


async def test_a_search_an_outage_stops_was_not_asked_again(usage):
    fake = Fake(httpx.Response(200, json={"status": "F0R0", "parts": []}))

    async def sleep(seconds):
        fake.client._outage_since, fake.client._outage_until = fake.now, fake.now + 300

    fake.client._sleep = sleep
    try:
        with pytest.raises(ValueError):
            await fake.client.search("P1")
    finally:
        await fake.client.close()
    assert len(fake.requests) == 1 and counts()["asked_again"] == 0


async def test_the_wait_for_a_slot_is_counted_apart(usage, monkeypatch):
    monkeypatch.setattr(cse_module, "CSE_CONCURRENT_LIMIT", 1)
    now = [100.0]
    asked, release = asyncio.Event(), asyncio.Event()

    async def answer(request):
        asked.set()
        await release.wait()
        return httpx.Response(200, json={"status": "Success", "partCount": 0, "parts": []})

    client = CSEClient(monotonic=lambda: now[0])
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    try:
        first = asyncio.create_task(client.search("P1"))
        await asked.wait()
        second = asyncio.create_task(client.search("P2"))
        for _ in range(1000):
            if client._get_semaphore()._waiters:
                break
            await asyncio.sleep(0)
        now[0] += 20
        release.set()
        await asyncio.gather(first, second)
    finally:
        await client.close()
    day = counts()
    assert day["searches"] == {"requests": 2, "total_ms": 20000, "longest_ms": 20000}
    assert day["slot_waits"] == {"requests": 2, "total_ms": 20000, "longest_ms": 20000}
    assert usage.summary()["days"][0]["upstream"]["cse"]["waited"] == 1


def test_kept_across_restarts_added_up_and_null_before(tmp_path):
    clock = Clock()
    path = tmp_path / "usage.json"
    usage = UsageStats(clock=clock)
    usage.open(path)
    usage.record_cse_time("downloads", 2.5)
    usage.save()
    data = json.loads(path.read_text(encoding="utf-8"))
    again = UsageStats(clock=clock)
    again.open(path)
    clock.advance(86400)
    again.record_cse_time("downloads", 4)
    again.record_cse_asked_again()
    total = again.summary()["totals"]["cse_requests"]
    assert total["downloads"] == {"requests": 2, "total_ms": 6500, "longest_ms": 4000} and total["asked_again"] == 1
    for day in data["days"].values():
        day.pop("cse_requests")
    path.write_text(json.dumps(data), encoding="utf-8")
    older = UsageStats(clock=Clock())
    older.open(path)
    assert older.summary()["days"][0]["cse_requests"] is None and older.summary()["totals"]["cse_requests"] is None
    older.record_cse_time("searches", 1)
    assert older.summary()["days"][0]["cse_requests"]["searches"]["requests"] == 1
