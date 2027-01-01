"""Mouser lookups through an optional provider once the API's day is spent; no upstream requests."""

import asyncio
import logging
import sys
from types import SimpleNamespace

import httpx
import pytest
from _client import Client

from pcbparts_mcp import server, stats
from pcbparts_mcp.cache import AddressDailyQuota
from pcbparts_mcp.extensions import AddressCapReached, ExtFailed, ExtUnavailable
from pcbparts_mcp.lifecycle import Entry, LifecycleLookup
from pcbparts_mcp.mouser import MouserClient, MouserError, _cache_key, _normalize_part
from test_mouser_keys import DAILY_403, KEYS, MINUTE_403, MOUSER_RESET, Clock, FakeMouser, part, pool

CALLER = "203.0.113.7"


class FakeMouserExt:
    def __init__(self, *listed):
        self.listed = {mpn: _normalize_part(part(mpn)) for mpn in listed}
        self.substitutes = {}
        self.complete = True
        self.trouble = {}
        self.lookups = []
        self.prepared = 0
        self.started = self.closed = self.paused = False
        self.gate = None

    async def start(self):
        self.started = True

    async def close(self):
        self.closed = True

    def prepare(self):
        self.prepared += 1

    def can_answer_now(self):
        return not self.paused

    def status(self):
        return {"paused_until": "2026-11-19 01:00 UTC" if self.paused else None}

    def retry_after(self):
        return 300 if self.paused else 90

    async def lookup(self, number, sent=None, charge=None):
        if self.paused:
            raise ExtUnavailable(300, paused=True)
        if self.gate is not None:
            await self.gate.wait()
        if not charge(number):
            raise AddressCapReached()
        sent.add(number)
        self.lookups.append(number)
        if trouble := self.trouble.get(number):
            raise trouble
        hits = [result for mpn, result in self.listed.items() if mpn.startswith(number.upper())]
        return SimpleNamespace(results=hits + self.substitutes.get(number, []), complete=self.complete)


@pytest.fixture
async def hybrid(monkeypatch):
    made = []

    def create(*listed, api=(), limit=1000, n=1, address_limit=300, spent=True):
        clock = Clock()
        monkeypatch.setattr(stats, "usage", stats.UsageStats(clock=clock))
        quotas = pool(clock, n=n, limit=limit)
        quotas.address_daily = day = AddressDailyQuota(address_limit, key=lambda ip: ip, clock=clock)
        ext = FakeMouserExt(*listed)

        async def sleep(seconds):
            clock.advance(seconds)
            await asyncio.sleep(0)

        client = MouserClient(KEYS[0], quota=quotas, extra_keys=KEYS[1:n], clock=clock, sleep=sleep, ext=ext)
        fake = FakeMouser(*(part(mpn) for mpn in api))
        client._client = httpx.AsyncClient(transport=httpx.MockTransport(fake))
        if spent:
            for index, quota in enumerate(quotas.quotas):
                quota._count = quota._limit
                quotas.refuse_daily(index, quotas.sent(index), quota._count)
        made.append(client)
        return SimpleNamespace(client=client, pool=quotas, day=day, ext=ext, api=fake, clock=clock)

    yield create
    for client in made:
        await client.close()


def totals():
    return stats.usage.summary()["totals"]


async def test_api_until_every_key_is_spent_then_ext_until_the_mouser_reset(hybrid, caplog):
    h = hybrid("LM358P", "NE555P", api=("LM358P", "NE555P", "TPS54331DR"), n=2, spent=False)
    for key in KEYS[:2]:
        h.api.script(key, httpx.Response(403, json=DAILY_403))
    for quota in h.pool.quotas:
        quota._count = 900
    with caplog.at_level(logging.INFO, logger="pcbparts_mcp.mouser"):
        reply = await h.client.get_part("LM358P", caller=CALLER)
        assert [r["mfr_part_number"] for r in reply["results"]] == ["LM358P"]
        assert h.api.used == [1, 2] and h.ext.lookups == ["LM358P"]
        assert h.day.remaining(CALLER) == 299
        reply = await h.client.get_part("NE555P", caller=CALLER)
        assert h.api.used == [1, 2] and h.ext.lookups == ["LM358P", "NE555P"]
        assert h.client.ext_pause()["active"] is True
        h.clock.now = MOUSER_RESET + 61
        reply = await h.client.get_part("TPS54331DR", caller=CALLER)
        assert [r["mfr_part_number"] for r in reply["results"]] == ["TPS54331DR"]
        assert len(h.api.used) == 3 and len(h.ext.lookups) == 2
        assert h.client.ext_pause() == {"paused_until": None, "active": False, "active_since": None}
    moves = [r.message for r in caplog.records if r.message.startswith("Mouser lookups moved")]
    assert moves == ["Mouser lookups moved to ext (API day spent)", "Mouser lookups moved to the API"]


async def test_ext_is_asked_only_for_parts_without_an_older_answer(hybrid):
    h = hybrid("LM358P", "NE555P", api=("LM358P",), spent=False)
    first = await h.client.get_part("LM358P", caller=CALLER)
    h.clock.advance(8 * 86400)
    h.api.script(KEYS[0], httpx.Response(403, json=DAILY_403))
    assert await h.client.get_part("LM358P", caller=CALLER) == first
    assert await h.client.get_part("LM358P", caller=CALLER) == first and h.ext.lookups == []
    reply = await h.client.get_part("LM358P|NE555P", caller=CALLER)
    assert [r["mfr_part_number"] for r in reply["results"]] == ["LM358P", "NE555P"]
    assert reply["observed_at"] == first["observed_at"] and h.ext.lookups == ["NE555P"]
    assert totals()["distributors"]["mouser"]["rate_limited"] == 0


async def test_a_minute_pause_never_switches(hybrid):
    h = hybrid("LM358P", spent=False)
    h.api.script(KEYS[0], httpx.Response(403, json=MINUTE_403))
    for number in ("LM358P", "NE555P"):
        assert "per minute" in (await h.client.get_part(number, caller=CALLER))["error"]
    assert not h.ext.lookups


async def test_a_batch_keeps_the_reply_shape_and_spends_one_of_the_address_day(hybrid):
    h = hybrid("LM358P", "LM358PE4", "NE555P")
    reply = await h.client.get_part("LM358P|NE555P|ZZTOP1", caller=CALLER)
    assert [(r["mfr_part_number"], r["requested"], r["matched_by"]) for r in reply["results"]] == [
        ("LM358P", "LM358P", "exact"), ("LM358PE4", "LM358P", "prefix"), ("NE555P", "NE555P", "exact")]
    assert set(reply) == {"results", "total", "not_found", "observed_at"} and reply["not_found"] == ["ZZTOP1"]
    assert h.day.remaining(CALLER) == 299
    again = await h.client.get_part("zztop1|LM358P", caller=CALLER)
    assert again["not_found"] == ["zztop1"] and len(h.ext.lookups) == 3
    mouser = totals()["distributors"]["mouser"]
    assert mouser == {"sent": 3, "cached": 1, "rate_limited": 0, "ext_sent": 3}


async def test_another_makers_substitute_is_a_miss(hybrid):
    h = hybrid()
    h.ext.substitutes["MAX256ASA+T"] = [_normalize_part(part("SN6501DBVR"))]
    reply = await h.client.get_part("MAX256ASA+T", caller=CALLER)
    assert reply["results"] == [] and reply["not_found"] == ["MAX256ASA+T"]


async def test_a_miss_in_a_cut_list_is_not_kept(hybrid):
    h = hybrid()
    h.ext.complete = False
    for _ in range(2):
        assert (await h.client.get_part("ZZTOP1", caller=CALLER))["not_found"] == ["ZZTOP1"]
    assert h.ext.lookups == ["ZZTOP1"] * 2


async def test_one_number_failing_leaves_the_others_answered(hybrid):
    h = hybrid("LM358P")
    h.ext.trouble = {"NE555P": ExtFailed("x"), "TPS54331DR": ExtUnavailable(300, paused=True, sent=True, refused=True)}
    reply = await h.client.get_part("LM358P|NE555P|TPS54331DR", caller=CALLER)
    assert [r["mfr_part_number"] for r in reply["results"]] == ["LM358P"]
    assert reply["lookup_failed"] == ["NE555P"] and reply["not_checked"] == ["TPS54331DR"]
    assert reply["retry_after"] == 90
    with pytest.raises(MouserError):
        await h.client.get_part("NE555P", caller=CALLER)


async def test_paused_gives_the_daily_limit_reply(hybrid):
    h = hybrid("LM358P")
    h.ext.paused = True
    reply = await h.client.get_part("LM358P", caller=CALLER)
    assert set(reply) == {"error"} and reply["error"].startswith("Mouser daily quota exceeded")
    assert h.day.remaining(CALLER) == 300
    limits = totals()["distributor_limits"]["mouser"]
    assert limits["held_back"]["distributor_refused"] == limits["ext_held_back"]["distributor_refused"] == 1
    assert totals()["distributors"]["mouser"]["rate_limited"] == 1


async def test_the_address_day_still_holds(hybrid):
    h = hybrid("LM358P", "NE555P", address_limit=1)
    assert (await h.client.get_part("LM358P", caller=CALLER))["total"] == 1
    held = await h.client.get_part("NE555P", caller=CALLER)
    assert held["error"].startswith("This address has used its 1 ")
    assert (await h.client.get_part("NE555P", caller="203.0.113.8"))["total"] == 1
    assert totals()["distributor_limits"]["mouser"]["ext_held_back"]["address_daily"] == 1


async def test_two_callers_share_one_lookup_and_the_second_is_not_held_to_the_firsts_day(hybrid):
    h = hybrid("LM358P", address_limit=1)
    h.ext.gate = asyncio.Event()
    calls = [asyncio.create_task(h.client.get_part("LM358P", caller=ip)) for ip in (CALLER, "203.0.113.8")]
    await asyncio.sleep(0.01)
    h.day.record(CALLER)
    h.ext.gate.set()
    first, second = await asyncio.gather(*calls)
    assert first["error"].startswith("This address has used") and second["total"] == 1
    assert h.ext.lookups == ["LM358P"]


async def test_a_lookup_whose_caller_left_is_not_given_to_a_later_call(hybrid):
    h = hybrid("LM358P")
    h.ext.complete = False
    h.ext.gate = asyncio.Event()
    left = asyncio.create_task(h.client.get_part("NOPE1", caller=CALLER))
    await asyncio.sleep(0.01)
    left.cancel()
    await asyncio.gather(left, return_exceptions=True)
    h.ext.gate.set()
    await asyncio.gather(*h.client._tasks)
    await h.client.get_part("NOPE1", caller=CALLER)
    assert h.ext.lookups == ["NOPE1"] * 2


async def test_joining_a_refused_lookup_as_it_finishes_does_not_spin(hybrid):
    h = hybrid("LM358P")
    done = asyncio.get_running_loop().create_future()
    done.set_result(None)
    h.client._ext_inflight[_cache_key("LM358P")] = done
    assert (await h.client.get_part("LM358P", caller=CALLER))["total"] == 1


async def test_nothing_goes_out_after_stop(hybrid):
    h = hybrid("LM358P")
    await h.client.stop()
    with pytest.raises(MouserError):
        await h.client.get_part("LM358P", caller=CALLER)
    assert not h.ext.lookups


async def test_lifecycle_goes_on_to_digikey_after_a_cut_list_without_a_match(hybrid):
    h = hybrid()
    h.ext.complete = False
    (answer,) = (await h.client.lookup(["ZZTOP1"], caller=CALLER))[0].values()
    assert answer.cut and answer.problem is None
    lifecycle = LifecycleLookup(h.client._store, h.client)
    entry = Entry("ZZTOP1", mpn="ZZTOP1")
    (state,) = lifecycle._states([entry])
    await lifecycle._ask_mouser([state], CALLER)
    assert lifecycle._digikey_may_ask(state)
    (result,) = await lifecycle.answer([entry], caller=CALLER)
    assert result["retry_after"] == h.pool.retry_after() > 3600


async def test_prepares_only_near_the_end_of_the_last_day(hybrid):
    h = hybrid(api=("LM358P", "NE555P"), n=2, spent=False)
    await h.client.get_part("LM358P")
    assert h.ext.prepared == 0
    h.pool.quotas[0]._count = 900
    h.pool.refuse_daily(0, h.pool.sent(0), 900)
    h.pool.quotas[1]._count = 600
    await h.client.get_part("NE555P")
    assert h.ext.prepared >= 1 and not h.ext.lookups


async def test_lifecycle_reads_ext_answers(hybrid):
    h = hybrid("LM358P")
    h.ext.listed["LM358P"] = _normalize_part({**part("LM358P"), "LifecycleStatus": "Not Recommended for New Designs"})
    (result,) = await LifecycleLookup(h.client._store, h.client).answer([Entry("LM358P", mpn="LM358P")], caller=CALLER)
    assert (result["status"], result["source"]) == ("nrnd", "mouser")


@pytest.mark.parametrize("broken", [False, True], ids=["works", "broken"])
async def test_server_loads_closes_and_reports_the_provider(monkeypatch, caplog, broken):
    ext = FakeMouserExt("LM358P")
    if broken:
        async def start():
            raise RuntimeError("/private/path/detail")
        ext.start = start
    monkeypatch.setitem(sys.modules, "pcbparts_extensions", SimpleNamespace(mouser_ext=lambda context: ext))
    monkeypatch.setattr(server, "MOUSER_API_KEY", KEYS[0])
    monkeypatch.setattr(server, "MOUSER_EXTRA_API_KEYS", ())
    monkeypatch.setattr(server, "_mouser_client", None)
    async with Client(server.mcp):
        client = server._mouser_client
        assert client._ext is (None if broken else ext)
        status = server._distributor_quota_status()["mouser"]
        assert ("ext" in status) is not broken
        if not broken:
            assert status["ext"] == {"paused_until": None, "active": False, "active_since": None}
            assert client.callers in server._caller_tallies()
    assert ext.closed and "private" not in caplog.text
