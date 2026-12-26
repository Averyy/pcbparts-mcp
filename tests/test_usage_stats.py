"""Anonymous usage counts for /mcp/stats, DigiKey request spacing, and cached DigiKey "not found" answers
(0.6.3); outcome columns and error sorting (0.6.4). No network: httpx.MockTransport and fake clocks."""

import ast
import asyncio
import datetime
import json
from pathlib import Path

import httpx
import pytest

from pcbparts_mcp import stats
from pcbparts_mcp.cache import DailyQuota, Pacer, TTLCache
from pcbparts_mcp.config import DIGIKEY_CACHE_TTL, DIGIKEY_NOT_FOUND_TTL
from pcbparts_mcp.digikey import DigiKeyClient
from pcbparts_mcp.mouser import MouserClient
from pcbparts_mcp.stats import KEEP_DAYS, MAX_APPS, UsageStats

UTC = datetime.timezone.utc
NOW = datetime.datetime(2026, 10, 17, 21, 15, tzinfo=UTC).timestamp()

PRODUCT = {"ExactMatches": [{"ManufacturerProductNumber": "LM358P", "ProductVariations": [], "Parameters": []}]}


class Clock:
    def __init__(self, now: float = NOW):
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FakeDigiKey:
    def __init__(self, *responses: httpx.Response):
        self.responses = list(responses)
        self.product_requests = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if "oauth2/token" in str(request.url):
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 599})
        self.product_requests += 1
        return self.responses.pop(0)


def digikey(fake: FakeDigiKey, quota: DailyQuota | None = None, clock=None) -> DigiKeyClient:
    client = DigiKeyClient(client_id="id", client_secret="secret", quota=quota, **({"clock": clock} if clock else {}))
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(fake))
    return client


class TestPacer:
    async def test_a_burst_waits_its_turn(self):
        clock, slept = Clock(), []

        async def sleep(seconds):
            slept.append(round(seconds, 6))
            clock.advance(seconds)

        pacer = Pacer(5, clock=clock, sleep=sleep)
        for _ in range(3):
            await pacer.wait()
        assert slept == [0.2, 0.2]  # the first goes at once, then one every 0.2 s

    async def test_concurrent_callers_leave_one_interval_apart(self):
        clock, slept, left = Clock(), [], []

        async def sleep(seconds):
            slept.append(round(seconds, 6))
            clock.advance(seconds)
            await asyncio.sleep(0)  # let the others in while this one waits

        pacer = Pacer(5, clock=clock, sleep=sleep)

        async def go():
            await pacer.wait()
            left.append(clock())

        await asyncio.gather(*(go() for _ in range(4)))
        assert slept == [0.2, 0.2, 0.2]
        assert [round(b - a, 6) for a, b in zip(left, left[1:])] == [0.2, 0.2, 0.2]

    async def test_a_stall_does_not_release_a_burst(self):
        # Review finding: booked slots all fell due together after an event-loop stall. Spacing
        # now counts from when the previous caller actually left.
        clock, left, stalled = Clock(), [], []

        async def sleep(seconds):
            clock.advance(seconds if stalled else 5)  # the first sleep stalls for 5 s
            stalled.append(True)
            await asyncio.sleep(0)

        pacer = Pacer(5, clock=clock, sleep=sleep)

        async def go():
            await pacer.wait()
            left.append(clock())

        await asyncio.gather(*(go() for _ in range(5)))
        assert stalled and len(left) == 5
        assert all(round(b - a, 6) >= 0.2 for a, b in zip(left, left[1:])), left

    async def test_no_wait_once_the_gap_has_passed(self):
        clock, slept = Clock(), []

        async def sleep(seconds):
            slept.append(seconds)

        pacer = Pacer(5, clock=clock, sleep=sleep)
        await pacer.wait()
        clock.advance(0.5)
        await pacer.wait()
        assert slept == []

    async def test_digikey_requests_are_spaced(self):
        clock, slept = Clock(), []

        async def sleep(seconds):
            slept.append(round(seconds, 6))
            clock.advance(seconds)

        fake = FakeDigiKey(*(httpx.Response(200, json=PRODUCT) for _ in range(3)))
        client = digikey(fake)
        client._pacer = Pacer(5, clock=clock, sleep=sleep)
        for number in ("PA1", "PA2", "PA3"):
            await client.get_part(number)
        assert fake.product_requests == 3
        # The token request goes first and takes a slot too; then each request waits 0.2 s
        assert slept == [0.2, 0.2, 0.2]


class TestDigiKeyNotFound:
    async def test_404_is_a_cached_not_found(self):
        quota = DailyQuota("DigiKey", 1000)
        fake = FakeDigiKey(httpx.Response(404, json={"title": "Not Found", "status": 404}))
        client = digikey(fake, quota)
        first = await client.get_part("LM358")
        assert first == {"error": "Part not found: LM358", "hint": "DigiKey has no exact match for this number. If you have it, try the DigiKey part number (usually ending in -ND)."}
        assert await client.get_part(" LM358 ") == first
        assert fake.product_requests == 1  # the repeat cost no request
        assert quota.status()["used_today"] == 1

    async def test_mpn_miss_points_to_the_digikey_number(self):
        fake = FakeDigiKey(httpx.Response(200, json={"Products": [], "ExactMatches": []}))
        first = await digikey(fake).get_part("209")
        assert first["error"] == "Part not found: 209"
        assert "-ND" in first["hint"]

    @pytest.mark.parametrize("number, body, ttl", [("NOPE1", None, DIGIKEY_NOT_FOUND_TTL),
                                                    ("LM358P", PRODUCT, DIGIKEY_CACHE_TTL)], ids=["not_found", "found"])
    async def test_kept_for_its_lifetime(self, number, body, ttl):
        """0.10.0 kept these in the store (they were 10 minutes and an hour, in memory); a miss and a
        found part are each kept their lifetime (3 days both), then asked again."""
        clock = Clock()
        fake = FakeDigiKey(*(httpx.Response(404) if body is None else httpx.Response(200, json=body) for _ in range(2)))
        client = digikey(fake, clock=clock)
        first = await client.get_part(number)
        assert ("error" in first, "results" in first) == (body is None, body is not None)
        clock.advance(ttl - 1)
        assert await client.get_part(number) == first and fake.product_requests == 1
        clock.advance(1)
        again = await client.get_part(number)  # asked again
        assert fake.product_requests == 2 and ("error" in again) == (body is None)

    async def test_empty_product_is_a_cached_not_found(self):
        fake = FakeDigiKey(httpx.Response(200, json={"ExactMatches": []}))
        client = digikey(fake)
        assert (await client.get_part("XYZ"))["error"] == "Part not found: XYZ"
        assert (await client.get_part("XYZ"))["error"] == "Part not found: XYZ"
        assert fake.product_requests == 1

    async def test_blank_number_sends_nothing(self):
        quota = DailyQuota("DigiKey", 1000)
        fake = FakeDigiKey()
        result = await digikey(fake, quota).get_part("   ")
        assert result == {"error": "Give a DigiKey or manufacturer part number."}
        assert fake.product_requests == 0 and quota.status()["used_today"] == 0


class TestTTLCacheTtl:
    def test_per_entry_ttl(self, monkeypatch):
        now = [1000.0]
        monkeypatch.setattr("pcbparts_mcp.cache.time.time", lambda: now[0])
        cache = TTLCache(ttl=3600)
        cache.set("long", 1)
        cache.set("short", 2, ttl=600)
        now[0] += 601
        assert cache.get("short") is None and cache.get("long") == 1
        now[0] += 3000
        assert cache.get("long") is None


class TestUsageStats:
    def test_counts_calls_by_outcome(self):
        usage = UsageStats(clock=Clock())
        for outcome, ms in (("ok", 40), ("not_found", 20), ("bad_request", 30), ("rate_limited", 10), ("failed", 50)):
            usage.record_call("jlc_search", outcome, ms)
        usage.record_call("board_get", "something new", 5)  # not an outcome: counts as failed
        day = usage.summary()["days"][0]
        assert day["date"] == "2026-10-17" and day["calls"] == 6
        assert day["tools"]["jlc_search"] == {"calls": 5, "ok": 1, "similar_only": 0, "not_found": 1, "bad_request": 1,
                                              "rate_limited": 1, "failed": 1, "client_left": 0, "avg_ms": 30}
        assert day["tools"]["board_get"]["failed"] == 1
        assert list(day["tools"]) == ["jlc_search", "board_get"]  # busiest first
        for counts in day["tools"].values():  # the outcomes add up to the calls
            assert sum(counts[key] for key in stats.OUTCOMES) == counts["calls"]

    def test_0_6_3_counts_are_converted(self, tmp_path):
        """0.6.3 saved errors/failed/empty and distributor "limited"; error replies can't be sorted
        after the fact, so they stay as unsorted on those days."""
        path = tmp_path / "usage.json"
        path.write_text(json.dumps({"days": {"2026-10-17": {
            "tools": {"jlc_search": {"calls": 9, "errors": 1, "failed": 0, "empty": 4, "ms": 900},
                      "board_get": {"calls": 2, "errors": 0, "failed": 2, "empty": 0, "ms": 4}},
            "apps": {"cursor": 1}, "callers": 3,
            "distributors": {"mouser": {"sent": 1, "cached": 0, "limited": 2}}}}}), encoding="utf-8")
        usage = UsageStats(clock=Clock())
        usage.open(path)
        usage.record_call("jlc_search", "ok", 100)
        day = usage.summary()["days"][0]
        assert day["tools"]["jlc_search"] == {"calls": 10, "ok": 5, "similar_only": 0, "not_found": 4, "bad_request": 0,
                                              "rate_limited": 0, "failed": 0, "client_left": 0, "unsorted": 1, "avg_ms": 100}
        assert day["tools"]["board_get"]["bad_request"] == 2 and "unsorted" not in day["tools"]["board_get"]
        assert "plus unsorted where shown" in usage.summary()["about"]
        assert day["distributors"]["mouser"] == {"sent": 1, "cached": 0, "rate_limited": 2}
        usage.save()  # saved in the new form, and read back the same
        again = UsageStats(clock=Clock())
        again.open(path)
        assert again.summary()["days"][0]["tools"] == day["tools"]

    def test_totals_add_up_the_days_shown(self):
        clock = Clock()
        usage = UsageStats(clock=clock)
        for day, (calls, app) in enumerate(((2, "cursor"), (3, "claude-code"), (4, "cursor"))):
            for _ in range(calls):
                usage.record_call("jlc_search", "ok", 10 * (day + 1), caller=f"203.0.113.{day}")
            usage.record_call("board_get", "not_found", 1)
            usage.record_app(app)
            usage.record_distributor("mouser", "sent")
            clock.advance(86400)
        summary = usage.summary()
        totals = summary["totals"]
        assert (totals["from"], totals["to"], totals["days"]) == ("2026-10-17", "2026-10-19", 3)
        assert totals["calls"] == 12 == sum(d["calls"] for d in summary["days"])
        assert totals["tools"]["jlc_search"] == {"calls": 9, "ok": 9, "similar_only": 0, "not_found": 0, "bad_request": 0,
                                                 "rate_limited": 0, "failed": 0, "client_left": 0, "avg_ms": 22}  # (20+60+120)/9
        assert totals["tools"]["board_get"]["not_found"] == 3
        assert totals["apps"] == {"cursor": 2, "claude-code": 1}
        assert totals["distributors"] == {"mouser": {"sent": 3, "cached": 0, "rate_limited": 0}}
        assert "callers" not in totals
        assert usage.summary(days=1)["totals"]["calls"] == 5  # only the newest day
        assert totals["hours"][21] == 12 and sum(totals["hours"]) == 12  # all at 21:xx UTC
        assert UsageStats(clock=clock).summary()["totals"] == {
            "from": None, "to": None, "days": 0, "calls": 0, "hours": [0] * 24, "tools": {}, "apps": {},
            **dict.fromkeys(stats.SINCE_0_10_5),
            "distributors": {}, "reasons": {}, "why_empty": {},
            "upstream": {}, "parts_asked": {}, "per_ip_refusals": {"total": 0, "everyone_else": 0, "platform_ranges": 0, "server_busy": 0, "too_many_clients": 0},
            "lcsc_lookups": {}, "distributor_apps": {}, "distributor_limits": {},
            "datasheet_links": dict.fromkeys(stats.DATASHEET_LINK_EVENTS, 0),
            "website": dict.fromkeys(stats.WEBSITE_EVENTS, 0),
            "server_calls": dict.fromkeys(stats.SERVERS, 0),
            "lifecycle_inputs": dict.fromkeys(stats.LIFECYCLE_INPUT_FORMS, 0),
            "db_waits": {"jobs": 0, "waited": 0, "longest_ms": 0, "waited_hours": [0] * 24,
                         "longest_ms_hours": [0] * 24,
                         "components": {"jobs": 0, "waited": 0, "longest_ms": 0,
                                        "waited_hours": [0] * 24, "longest_ms_hours": [0] * 24}},
            "jlcpcb_slot_waits": {"jobs": 0, "waited": 0, "longest_ms": 0, "waited_hours": [0] * 24,
                                  "longest_ms_hours": [0] * 24},
            "db_jobs": None,  # from 0.10.22: null until a listed day has it
            "cse_requests": None}

    def test_calls_per_utc_hour(self, tmp_path):
        clock = Clock(datetime.datetime(2026, 10, 18, 0, 30, tzinfo=UTC).timestamp())
        usage = UsageStats(clock=clock)
        usage.open(tmp_path / "usage.json")
        for hours_later in (0, 0, 1, 23):
            clock.now = datetime.datetime(2026, 10, 18, 0, 30, tzinfo=UTC).timestamp() + hours_later * 3600
            usage.record_call("jlc_search", "ok", 1)
        day = usage.summary()["days"][0]
        assert day["hours"][:2] == [2, 1] and day["hours"][23] == 1 and sum(day["hours"]) == day["calls"] == 4
        usage.save()
        again = UsageStats(clock=clock)
        again.open(tmp_path / "usage.json")
        assert again.summary()["days"][0]["hours"] == day["hours"]

    def test_hours_before_the_upgrade_are_unknown(self, tmp_path):
        """A day saved by 0.6.3 has no hours: the ones before the first call after the upgrade are
        null, not 0, so a graph doesn't show a false dip."""
        path = tmp_path / "usage.json"
        path.write_text(json.dumps({"days": {"2026-10-17": {
            "tools": {"jlc_search": {"calls": 9, "errors": 1, "failed": 0, "empty": 4, "ms": 900}}}}}), encoding="utf-8")
        usage = UsageStats(clock=Clock())  # 21:15 UTC
        usage.open(path)
        assert usage.summary()["days"][0]["hours"] is None
        usage.record_call("jlc_search", "ok", 1)
        hours = usage.summary()["days"][0]["hours"]
        assert hours[:21] == [None] * 21 and hours[21] == 1 and hours[22:] == [0, 0]
        assert usage.summary()["totals"]["hours"][21] == 1 and sum(usage.summary()["totals"]["hours"]) == 1

    def test_failed_calls_and_refusals_per_utc_hour(self, tmp_path):
        """0.10.1: failed tool calls and limiter refusals (every group) in each UTC hour, beside hours."""
        start = datetime.datetime(2026, 10, 18, 0, 30, tzinfo=UTC).timestamp()
        clock = Clock(start)
        usage = UsageStats(clock=clock)
        usage.open(tmp_path / "usage.json")
        for hours_later, outcome in ((0, "failed"), (0, "failed"), (0, "ok"), (1, "not_found"), (1, "exploded"),
                                     (23, "failed")):
            clock.now = start + hours_later * 3600
            usage.record_call("jlc_search", outcome, 1, reason="jlcpcb_unavailable" if outcome == "failed" else None)
        for hours_later, group in ((0, "everyone_else"), (5, "everyone_else"), (5, "too_many_clients"),
                                   (23, "platform_ranges")):
            clock.now = start + hours_later * 3600
            usage.record_refusal(group)
        day = usage.summary()["days"][0]
        assert day["failed_hours"] == [2, 1] + [0] * 21 + [1]  # "exploded" isn't an outcome: it counts as failed
        assert sum(day["failed_hours"]) == day["tools"]["jlc_search"]["failed"] == 4
        assert day["refused_hours"] == [1] + [0] * 4 + [2] + [0] * 17 + [1]
        assert sum(day["refused_hours"]) == day["per_ip_refusals"]["total"] == 4
        assert day["hours"][:2] == [3, 2]  # hours still counts every call
        totals = usage.summary()["totals"]
        assert "failed_hours" not in totals and "refused_hours" not in totals  # per day only
        about = usage.summary()["about"]
        assert "failed_hours" in about and "refused_hours" in about
        # Saved and read back the same; counts only (no IPs, part numbers or queries to keep)
        usage.save()
        saved = json.loads((tmp_path / "usage.json").read_text(encoding="utf-8"))["days"]["2026-10-18"]
        assert (saved["failed_hours"], saved["refused_hours"]) == (day["failed_hours"], day["refused_hours"])
        again = UsageStats(clock=clock)
        again.open(tmp_path / "usage.json")
        reloaded = again.summary()["days"][0]
        assert (reloaded["failed_hours"], reloaded["refused_hours"]) == (day["failed_hours"], day["refused_hours"])
        again.record_call("jlc_search", "failed", 1)  # counting goes on from the saved counts (23:30)
        again.record_refusal()
        assert again.summary()["days"][0]["failed_hours"][23] == 2
        assert again.summary()["days"][0]["refused_hours"][23] == 2

    def test_failed_and_refused_hours_before_0_10_1(self, tmp_path):
        """A day saved before 0.10.1 has neither: earlier days show null, not 0. On the upgrade day
        the server's start begins the counting, and the hours before it stay null (as hours did
        after 0.6.3), through saves too."""
        path = tmp_path / "usage.json"
        old_day = {"tools": {"jlc_search": {"calls": 9, "ok": 4, "failed": 5, "ms": 90}}, "hours": [0] * 20 + [9, 0, 0, 0],
                   "apps": {}, "callers": 2, "distributors": {}, "reasons": {}, "why_empty": {}, "upstream": {},
                   "parts_asked": {}, "per_ip_refusals": {"server_busy": 21}, "restarts": 1}
        path.write_text(json.dumps({"days": {"2026-10-16": old_day, "2026-10-17": old_day}}), encoding="utf-8")
        clock = Clock()  # 2026-10-17 21:15 UTC, the deploy
        usage = UsageStats(clock=clock)
        usage.open(path)
        for day in usage.summary()["days"]:
            assert day["failed_hours"] is None and day["refused_hours"] is None
            assert day["tools"]["jlc_search"]["failed"] == 5 and day["per_ip_refusals"]["server_busy"] == 21
        usage.record_start()  # as the server does at startup: counted from this hour on
        unknown_then_zero = [None] * 21 + [0, 0, 0]
        today, yesterday = usage.summary()["days"]
        assert today["failed_hours"] == unknown_then_zero == today["refused_hours"]
        assert yesterday["failed_hours"] is None and yesterday["refused_hours"] is None
        clock.advance(3600)  # 22:15: the first failure and refusal since the deploy
        usage.record_call("jlc_search", "failed", 1)
        usage.record_refusal("too_many_clients")
        today = usage.summary()["days"][0]
        assert today["failed_hours"] == [None] * 21 + [0, 1, 0] == today["refused_hours"]
        assert today["tools"]["jlc_search"]["failed"] == 6  # the day's totals still include the hours before
        usage.save()
        saved = json.loads(path.read_text(encoding="utf-8"))["days"]
        assert saved["2026-10-16"]["failed_hours"] is None and saved["2026-10-16"]["refused_hours"] is None
        assert saved["2026-10-17"]["failed_hours"] == [None] * 21 + [0, 1, 0]
        again = UsageStats(clock=clock)
        again.open(path)
        today, yesterday = again.summary()["days"]
        assert today["failed_hours"] == [None] * 21 + [0, 1, 0] == today["refused_hours"]
        assert yesterday["failed_hours"] is None and yesterday["refused_hours"] is None

    def test_malformed_failed_and_refused_hours(self, tmp_path):
        path = tmp_path / "usage.json"
        path.write_text(json.dumps({"days": {"2026-10-17": {
            "failed_hours": [1] * 23, "refused_hours": ["x", True, None, 1e309] + [2] * 20}}}), encoding="utf-8")
        usage = UsageStats(clock=Clock())
        usage.open(path)
        day = usage.summary()["days"][0]
        assert day["failed_hours"] is None  # not 24 hours: not recorded
        assert day["refused_hours"] == [0, 0, None, 0] + [2] * 20

    def test_names_that_arent_tools_count_as_unknown(self):
        usage = UsageStats(clock=Clock())
        usage.tools = {"jlc_search"}
        usage.record_call("jlc_search", "ok", 1)
        usage.record_call("<script>", "failed", 1)
        assert set(usage.summary()["days"][0]["tools"]) == {"jlc_search", "unknown"}

    def test_distinct_callers_without_keeping_ips(self, tmp_path):
        clock = Clock()
        usage = UsageStats(clock=clock)
        usage.open(tmp_path / "usage.json")
        for ip in ("203.0.113.7", "203.0.113.7", "198.51.100.2", None):
            usage.record_call("jlc_search", "ok", 1, caller=ip)
        assert usage.summary()["days"][0]["callers"] == 2
        usage.save()
        text = (tmp_path / "usage.json").read_text(encoding="utf-8")
        assert "203.0.113" not in text and "198.51.100" not in text
        clock.advance(86400)  # a new day counts afresh
        usage.record_call("jlc_search", "ok", 1, caller="203.0.113.7")
        assert [d["callers"] for d in usage.summary()["days"]] == [1, 2]

    def test_app_names_are_cleaned_and_capped(self):
        usage = UsageStats(clock=Clock())
        usage.record_app("claude-code")
        usage.record_app("claude-code")
        usage.record_app('<img src=x onerror="alert(1)">' + "x" * 100)
        usage.record_app(None)
        apps = usage.summary()["days"][0]["apps"]
        assert apps["claude-code"] == 2 and apps["unknown"] == 1
        odd = next(name for name in apps if name.startswith("img"))
        assert len(odd) <= 40 and "<" not in odd and '"' not in odd
        for i in range(MAX_APPS):
            usage.record_app(f"app{i}")
        assert usage.summary()["days"][0]["apps"]["other"] > 0

    def test_distributor_events(self):
        usage = UsageStats(clock=Clock())
        for event in ("sent", "sent", "cached", "rate_limited"):
            usage.record_distributor("digikey", event)
        assert usage.summary()["days"][0]["distributors"] == {"digikey": {"sent": 2, "cached": 1, "rate_limited": 1,
                                                                           "ext_sent": 0}}

    def test_counts_survive_a_restart(self, tmp_path):
        path, clock = tmp_path / "usage.json", Clock()
        usage = UsageStats(clock=clock)
        usage.open(path)
        usage.record_call("jlc_search", "ok", 10, caller="203.0.113.7")
        usage.record_app("cursor")
        usage.save()
        restarted = UsageStats(clock=clock)
        restarted.open(path)
        restarted.record_call("jlc_search", "ok", 30, caller="198.51.100.2")
        day = restarted.summary()["days"][0]
        assert day["tools"]["jlc_search"]["calls"] == 2 and day["tools"]["jlc_search"]["avg_ms"] == 20
        assert day["apps"] == {"cursor": 1} and day["callers"] == 2
        assert restarted.summary()["kept_across_restarts"] is True

    def test_unreadable_or_malformed_file_starts_from_zero(self, tmp_path):
        bad = tmp_path / "bad.json"
        bad.write_text("{not json", encoding="utf-8")
        usage = UsageStats(clock=Clock())
        usage.open(bad)
        assert usage.summary()["days"] == []
        odd = tmp_path / "odd.json"
        odd.write_text(json.dumps({"days": {"2026-10-17": {"tools": ["x"], "apps": {"a": "1"},
                                                          "distributors": {"mouser": {"sent": "2"}}}}}),
                       encoding="utf-8")
        usage = UsageStats(clock=Clock())
        usage.open(odd)
        usage.record_call("jlc_search", "ok", 1)  # counting still works on top of the cleaned day
        usage.record_distributor("mouser", "sent")
        day = usage.summary()["days"][0]
        assert day["tools"]["jlc_search"]["calls"] == 1 and day["distributors"]["mouser"]["sent"] == 1

    @pytest.mark.parametrize("content", [b"{not json", b"\xff\xfe", b"[" * 100_000, b'{"other": 1}', b"[]"],
                             ids=["json", "utf8", "nested", "nodays", "list"])
    def test_unreadable_file_is_moved_aside_not_overwritten(self, tmp_path, content):
        """A file that can't be read is kept as usage.json.corrupt (one kept) before counting starts
        from 0, so the next save can't overwrite a year of counts."""
        path, aside = tmp_path / "usage.json", tmp_path / "usage.json.corrupt"
        aside.write_bytes(b"an older one")
        path.write_bytes(content)
        usage = UsageStats(clock=Clock())
        usage.open(path)
        assert usage.summary()["days"] == []
        assert aside.read_bytes() == content and not path.exists()
        usage.record_call("jlc_search", "ok", 1)
        usage.save()
        assert json.loads(path.read_text(encoding="utf-8"))["days"] and aside.read_bytes() == content
        assert usage.summary()["kept_across_restarts"] is True

    def test_counts_too_large_or_not_finite_are_dropped(self, tmp_path):
        """JSON reads 1e309 as infinity: int() raised OverflowError outside open()'s recovery and
        stopped the server starting. A huge count broke summary()'s average time the same way."""
        path = tmp_path / "usage.json"
        tools = '{"jlc_search": {"calls": 4, "ok": NaN, "not_found": 2, "ms": 1' + "0" * 400 + '}}'
        day = '{"callers": 1e309, "apps": {"a": -1e309, "b": 2}, "tools": ' + tools + '}'
        path.write_text('{"days": {"2026-10-17": ' + day + '}}', encoding="utf-8")
        usage = UsageStats(clock=Clock())
        usage.open(path)
        day = usage.summary()["days"][0]
        assert (day["callers"], day["apps"]) == (0, {"a": 0, "b": 2})
        assert day["tools"]["jlc_search"]["calls"] == 4 and day["tools"]["jlc_search"]["not_found"] == 2
        assert day["tools"]["jlc_search"]["avg_ms"] == 0
        assert path.exists() and not (tmp_path / "usage.json.corrupt").exists()  # the rest is kept

    def test_a_day_that_fails_to_clean_is_moved_aside(self, tmp_path, monkeypatch):
        path = tmp_path / "usage.json"
        path.write_text(json.dumps({"days": {"2026-10-17": {"callers": 1}}}), encoding="utf-8")

        def broken(day):
            raise OverflowError("cannot convert float infinity to integer")

        monkeypatch.setattr(stats, "_clean_day", broken)
        usage = UsageStats(clock=Clock())
        usage.open(path)  # doesn't raise
        assert usage.summary()["days"] == [] and (tmp_path / "usage.json.corrupt").exists()

    def test_unknown_day_fields_survive_a_save(self, tmp_path):
        """A newer version's fields are kept through this version's saves, so a rollback and a
        redeploy don't erase them."""
        path = tmp_path / "usage.json"
        day = {"tools": {"jlc_search": {"calls": 1, "ok": 1, "ms": 5}}, "hours": [0] * 24, "callers": 1,
               "future_counts": {"x": [1, 2]}, "per_ip_refusals": {"everyone_else": 1}}
        path.write_text(json.dumps({"days": {"2026-10-17": day}}), encoding="utf-8")
        usage = UsageStats(clock=Clock())
        usage.open(path)
        usage.record_call("jlc_search", "ok", 1)
        usage.save()
        saved = json.loads(path.read_text(encoding="utf-8"))["days"]["2026-10-17"]
        assert saved["future_counts"] == {"x": [1, 2]} and saved["tools"]["jlc_search"]["calls"] == 2
        assert "future_counts" not in usage.summary()["days"][0]  # kept, not shown

    def test_save_syncs_before_replacing(self, tmp_path, monkeypatch):
        events = []
        real_fsync, real_replace = stats.os.fsync, stats.os.replace
        monkeypatch.setattr(stats.os, "fsync", lambda fd: (events.append("fsync"), real_fsync(fd))[1])
        monkeypatch.setattr(stats.os, "replace", lambda a, b: (events.append("replace"), real_replace(a, b))[1])
        usage = UsageStats(clock=Clock())
        usage.open(tmp_path / "usage.json")
        usage.record_call("jlc_search", "ok", 1)
        usage.save()
        assert events == ["fsync", "replace"]

    def test_restarts_per_day(self, tmp_path):
        """Each start counts on its UTC day, beside the callers and distinct part numbers it can
        double; days saved before 0.10.0 show null."""
        path, clock = tmp_path / "usage.json", Clock()
        path.write_text(json.dumps({"days": {"2026-10-16": {"callers": 3}}}), encoding="utf-8")
        for _ in range(2):
            usage = UsageStats(clock=clock)
            usage.open(path)
            usage.record_start()
            usage.record_call("jlc_search", "ok", 1, caller="203.0.113.7")
            usage.save()
        today, before = usage.summary()["days"]
        assert (today["restarts"], today["callers"]) == (2, 2)  # one caller, counted on each side
        assert before["restarts"] is None
        clock.advance(86400)
        usage.record_call("jlc_search", "ok", 1)
        assert usage.summary()["days"][0]["restarts"] == 0  # running since yesterday
        assert "restarts" in usage.summary()["about"]

    def test_unwritable_file_keeps_counting_in_memory(self, tmp_path):
        blocker = tmp_path / "file"
        blocker.write_text("", encoding="utf-8")
        usage = UsageStats(clock=Clock())
        usage.open(blocker / "usage.json")  # its parent is a file, so writes fail
        usage.record_call("jlc_search", "ok", 1)
        usage.save()
        assert usage.ok is False and usage.summary()["kept_across_restarts"] is False
        assert usage.summary()["days"][0]["calls"] == 1

    def test_keeps_only_recent_days(self):
        clock = Clock()
        usage = UsageStats(clock=clock)
        for _ in range(KEEP_DAYS + 5):
            clock.advance(86400)
            usage.record_call("jlc_search", "ok", 1)
        dates = [d["date"] for d in usage.summary(days=1000)["days"]]
        assert len(dates) == KEEP_DAYS and dates == sorted(dates, reverse=True)
        assert len(usage.summary(days=7)["days"]) == 7


class TestDistributorEvents:
    async def test_digikey_sent_cached_rate_limited(self):
        usage = stats.usage
        fake = FakeDigiKey(httpx.Response(200, json=PRODUCT))
        client = digikey(fake, DailyQuota("DigiKey", 1))
        await client.get_part("LM358P")
        await client.get_part("LM358P")
        await client.get_part("NE555P")  # over the daily limit of 1
        assert usage.summary()["days"][0]["distributors"]["digikey"] == {"sent": 1, "cached": 1, "rate_limited": 1,
                                                                         "ext_sent": 0}

    async def test_mouser_sent_and_cached(self):
        body = {"Errors": [], "SearchResults": {"NumberOfResult": 0, "Parts": []}}
        client = MouserClient(api_key="k")
        client._client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(200, json=body)))
        await client.get_part("LM358P")
        await client.get_part("LM358P")
        assert stats.usage.summary()["days"][0]["distributors"]["mouser"] == {"sent": 1, "cached": 1, "rate_limited": 0}


class TestServerWiring:
    async def test_tool_calls_and_apps_are_counted(self):
        from _client import Client
        from pcbparts_mcp.mcpkit import ToolError
        from pcbparts_mcp import server
        async with Client(server.mcp) as client:
            await client.call_tool("get_design_rules", {"topic": "ldo"})
            await client.call_tool("digikey_get_part", {"part_number": "LM358P"})  # unconfigured: error reply
            with pytest.raises(ToolError):
                await client.call_tool("board_get", {"slug": 5, "nope": True})
            with pytest.raises(ToolError):
                await client.call_tool("not_a_tool", {})
            assert len(stats.usage.tools) == 17
        day = stats.usage.summary()["days"][0]
        assert day["tools"]["get_design_rules"]["ok"] == 1
        assert day["tools"]["digikey_get_part"]["failed"] == 1  # not configured: this server can't do it
        assert day["tools"]["board_get"]["bad_request"] == 1  # bad arguments
        assert day["tools"]["unknown"]["bad_request"] == 1  # no such tool
        assert sum(day["apps"].values()) == 1

    async def test_outcomes_through_the_server(self, monkeypatch):
        from _client import Client
        from pcbparts_mcp.mcpkit import ToolError
        from pcbparts_mcp import server
        async with Client(server.mcp) as client:
            await client.call_tool("sensor_recommend", {"query": "zzzzqqqq nonexistent"})  # nothing found
            await client.call_tool("jlc_search", {"subcategory_name": "Flux Capacitors"})  # invalid filter
            await client.call_tool("board_get", {"slug": "no-such-board"})  # valid request, no such board

            def crash(*args, **kwargs):
                raise RuntimeError("boom")

            monkeypatch.setattr(server, "_get_design_rules", crash)
            with pytest.raises(ToolError):
                await client.call_tool("get_design_rules", {"topic": "ldo"})
        day = stats.usage.summary()["days"][0]
        tools = day["tools"]
        assert tools["sensor_recommend"]["not_found"] == 1
        assert tools["jlc_search"]["bad_request"] == 1
        assert tools["board_get"]["not_found"] == 1
        assert tools["get_design_rules"]["failed"] == 1  # a crash in our code
        assert sum(day["failed_hours"]) == 1  # in its UTC hour

    @pytest.mark.parametrize(("content", "outcome"), [
        ({"alternatives": [{"lcsc": "C1"}], "similar_parts": []}, "ok"),
        ({"alternatives": [], "similar_parts": [{"lcsc": "C1"}]}, "similar_only"),
        ({"alternatives": [], "similar_parts": []}, "not_found"),
        ({"alternatives": [], "unverified_alternatives": [{"lcsc": "C1"}]}, "similar_only"),
        ({"alternatives": [{"lcsc": "C2"}], "unverified_alternatives": [{"lcsc": "C1"}]}, "ok"),
        ({"alternatives": [], "similar_parts": [{"lcsc": "C1"}],
          "error": "Board retrieval failed"}, "failed"),
    ])
    def test_alternatives_outcomes(self, content, outcome):
        from mcp_types import CallToolResult
        from pcbparts_mcp.server import _call_outcome

        assert _call_outcome(CallToolResult(content=[], structured_content=content)) == outcome

    def test_similar_only_counts_survive_restart_without_reclassifying_history(self, tmp_path):
        path = tmp_path / "usage.json"
        path.write_text(json.dumps({"days": {"2026-10-17": {
            "tools": {"jlc_find_alternatives": {"calls": 3, "not_found": 3, "ms": 30}},
        }}}), encoding="utf-8")
        usage = UsageStats(clock=Clock())
        usage.open(path)
        usage.record_call("jlc_find_alternatives", "similar_only", 10)
        usage.save()
        again = UsageStats(clock=Clock())
        again.open(path)
        counts = again.summary()["totals"]["tools"]["jlc_find_alternatives"]
        assert counts["calls"] == 4
        assert counts["not_found"] == 3
        assert counts["similar_only"] == 1
        assert sum(counts[key] for key in stats.OUTCOMES) == counts["calls"]
        assert "2026-10-26" in again.summary()["about"]
        assert "similar-parts-only replies as not found" in again.summary()["about"]

    async def test_over_http(self, stats_headers):
        """The real ASGI app: callers come from the rightmost X-Forwarded-For, apps from initialize,
        and the counts are served at /mcp/stats (the proxy forwards only /mcp* and /health)."""
        from pcbparts_mcp import server
        headers = {"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-06-18"}

        async def rpc(c, method, params, ip):
            return await c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
                                headers={**headers, "X-Forwarded-For": ip})

        app = server.app
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as c:
                await rpc(c, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                            "clientInfo": {"name": "probe <b>app</b>", "version": "1"}}, "203.0.113.9")
                call = {"name": "get_design_rules", "arguments": {"topic": "usb"}}
                for ip in ("203.0.113.9", "198.51.100.1, 203.0.113.9", "198.51.100.1"):
                    assert (await rpc(c, "tools/call", call, ip)).status_code == 200
                response = await c.get("/mcp/stats?days=abc", headers=stats_headers)
                assert response.headers["cache-control"] == "private, no-store"
                body = response.json()
                assert len((await c.get("/mcp/stats?days=0", headers=stats_headers)).json()["days"]) == 1
                assert (await c.get("/mcp/stats?days=1000", headers=stats_headers)).status_code == 200
        day = body["days"][0]
        assert day["tools"]["get_design_rules"]["calls"] == 3
        assert day["callers"] == 2
        assert day["apps"] == {"probe bapp/b": 1}
        assert "keep no IPs" in body["about"]
        assert "similar_only" in body["about"]
        assert "Cutover 2026-10-26" in body["about"]

    async def test_failed_and_refused_hours_over_http(self, monkeypatch, stats_headers):
        """0.10.1: each day in /mcp/stats has failed_hours and refused_hours beside hours (24 counts,
        or null on days before 0.10.1); totals don't."""
        from pcbparts_mcp import server
        old_day = {"tools": {"jlc_search": {"calls": 1, "failed": 1, "ms": 5}}, "hours": [0] * 24}
        usage = UsageStats(clock=Clock())  # 2026-10-17 21:15 UTC
        usage._days["2026-10-16"] = stats._clean_day(old_day)  # as a 0.10.0 file reads
        monkeypatch.setattr(stats, "usage", usage)
        usage.record_call("jlc_search", "failed", 5, reason="jlcpcb_unavailable")
        usage.record_call("jlc_search", "ok", 5)
        usage.record_refusal("too_many_clients")
        app = server.create_app()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as c:
            body = (await c.get("/mcp/stats", headers=stats_headers)).json()
        today, yesterday = body["days"]
        assert list(today)[:5] == ["date", "calls", "hours", "failed_hours", "refused_hours"]
        assert today["failed_hours"] == [0] * 21 + [1, 0, 0] == today["refused_hours"]
        assert today["hours"][21] == 2
        assert yesterday["failed_hours"] is None and yesterday["refused_hours"] is None
        assert set(body["totals"]) & {"failed_hours", "refused_hours"} == set()
        assert "failed_hours" in body["about"] and "refused_hours" in body["about"]

    async def test_private_stats_defaults_to_30_days_and_can_show_the_year(self, tmp_path, monkeypatch, stats_headers):
        from starlette.requests import Request
        from pcbparts_mcp import server
        clock = Clock()
        usage = UsageStats(clock=clock)
        usage.open(tmp_path / "usage.json")
        monkeypatch.setattr(stats, "usage", usage)
        for _ in range(400):
            clock.advance(86400)
            usage.record_call("jlc_search", "ok", 1)
        usage.save()
        headers = [(key.lower().encode(), value.encode()) for key, value in stats_headers.items()]
        for query, expected in [(b"", 30), (b"days=abc", 30), (b"days=0", 1), (b"days=1", 1),
                                (b"days=365", 365), (b"days=1000", 365)]:
            request = Request({"type": "http", "query_string": query, "headers": headers})
            response = await server.usage_stats(request)
            assert response.status_code == 200
            assert len(json.loads(response.body)["days"]) == expected
        assert len(json.loads((tmp_path / "usage.json").read_text(encoding="utf-8"))["days"]) == KEEP_DAYS
        assert KEEP_DAYS == 365

    async def test_shutdown_saves_the_counts(self, tmp_path, monkeypatch):
        from _client import Client
        from pcbparts_mcp import server
        path = tmp_path / "usage.json"
        monkeypatch.setattr(server, "USAGE_STATS_PATH", str(path))
        async with Client(server.mcp) as client:
            await client.call_tool("get_design_rules", {"topic": "usb"})
        saved = json.loads(path.read_text(encoding="utf-8"))["days"]
        assert next(iter(saved.values()))["tools"]["get_design_rules"]["calls"] == 1
        assert saved[max(saved)]["restarts"] >= 1  # the lifespan counts its start


class TestStatsAuth:
    async def test_foreign_origin_is_refused_even_with_valid_token(self, stats_headers):
        from pcbparts_mcp import server
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.create_app()),
                                     base_url="http://localhost") as client:
            response = await client.get("/mcp/stats", headers={**stats_headers, "Origin": "https://other.example"})
        assert response.status_code == 403
        assert "distributor_quota" not in response.text
        assert "access-control-allow-origin" not in response.headers

    @pytest.mark.parametrize("authorization", [None, "Bearer wrong-token", "Basic test-stats-token",
                                               "test-stats-token", "Bearer", "Bearer ",
                                               "Bearer  test-stats-token", "Bearer test-stats-token ",
                                               b"Bearer \xff"],
                             ids=["missing", "wrong", "basic", "bare", "scheme", "empty", "space", "trailing", "bytes"])
    async def test_rejects_missing_or_wrong_header(self, stats_headers, authorization, caplog):
        from pcbparts_mcp import server
        headers = {} if authorization is None else {"Authorization": authorization}
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.create_app()),
                                     base_url="http://localhost") as client:
            response = await client.get("/mcp/stats", headers=headers)
        assert response.status_code == 401
        assert response.json() == {"error": "Unauthorized"}
        assert response.headers["www-authenticate"] == "Bearer"
        assert response.headers["cache-control"] == "private, no-store"
        assert "test-stats-token" not in caplog.text and "Authorization" not in caplog.text

    async def test_accepts_only_the_header_with_a_byte_comparison(self, stats_headers, monkeypatch, caplog):
        from types import SimpleNamespace
        from pcbparts_mcp import server
        compared = []
        original = server.hmac.compare_digest

        def compare(left, right):
            assert isinstance(left, bytes) and isinstance(right, bytes)
            compared.append((left, right))
            return original(left, right)

        monkeypatch.setattr(server, "hmac", SimpleNamespace(compare_digest=compare))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.create_app()),
                                     base_url="http://localhost") as client:
            response = await client.get("/mcp/stats?token=wrong", headers=stats_headers)
        assert response.status_code == 200 and "totals" in response.json()
        assert response.headers["cache-control"] == "private, no-store"
        assert "www-authenticate" not in response.headers
        assert len(compared) == 1
        assert "test-stats-token" not in response.text + caplog.text

    async def test_unset_token_refuses_even_a_bearer_header(self):
        from pcbparts_mcp import server
        assert server.STATS_TOKEN == ""  # the shared fixture isolates any shell secret
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.create_app()),
                                     base_url="http://localhost") as client:
            for authorization in ("Bearer test-stats-token", "Bearer "):
                response = await client.get("/mcp/stats", headers={"Authorization": authorization})
                assert response.status_code == 401 and response.json() == {"error": "Unauthorized"}
                assert response.headers["www-authenticate"] == "Bearer"
                assert response.headers["cache-control"] == "private, no-store"

    @pytest.mark.parametrize("parameter", ["token", "STATS_TOKEN", "access_token"])
    async def test_query_string_token_is_ignored(self, stats_headers, parameter):
        from pcbparts_mcp import server
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.create_app()),
                                     base_url="http://localhost") as client:
            response = await client.get("/mcp/stats", params={parameter: "test-stats-token"})
        assert response.status_code == 401 and response.json() == {"error": "Unauthorized"}

    @pytest.mark.parametrize("authorized", [False, True], ids=["refused", "accepted"])
    async def test_head_requires_auth_and_is_not_cached(self, stats_headers, authorized):
        from pcbparts_mcp import server
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.create_app()),
                                     base_url="http://localhost") as client:
            response = await client.head("/mcp/stats", headers=stats_headers if authorized else {})
        assert response.status_code == (200 if authorized else 401)
        assert response.content == b""
        assert response.headers["cache-control"] == "private, no-store"
        assert response.headers.get("www-authenticate") == (None if authorized else "Bearer")

    @pytest.mark.parametrize("token", ["", "test-stats-token"], ids=["unset", "set"])
    async def test_startup_warns_once_when_unset(self, monkeypatch, caplog, token):
        from _client import Client
        from pcbparts_mcp import server
        monkeypatch.setattr(server, "STATS_TOKEN", token)
        async with Client(server.mcp):
            pass
        warnings = [record for record in caplog.records if "/mcp/stats refuses every request" in record.message]
        assert len(warnings) == (0 if token else 1)
        assert all(record.levelname == "WARNING" for record in warnings)
        assert "test-stats-token" not in caplog.text

    def test_config_reads_token_as_a_string_secret(self, monkeypatch):
        import runpy
        from pcbparts_mcp import config
        monkeypatch.delenv("STATS_TOKEN", raising=False)
        assert runpy.run_path(config.__file__)["STATS_TOKEN"] == ""
        monkeypatch.setenv("STATS_TOKEN", "test-stats-token")
        assert runpy.run_path(config.__file__)["STATS_TOKEN"] == "test-stats-token"


# --- Error sorting: every error message in the code, and the kind it counts as ---

SRC = Path(__file__).parent.parent / "src" / "pcbparts_mcp"

# {"error": ...} replies, by their text with formatted parts as {}
ERROR_REPLIES = {
    "lcsc must be a nonempty list of up to 50 LCSC C-codes": "bad_request",
    "Invalid days: use an integer from 1 to 366": "bad_request",
    "Stock history is not available on this server": "failed",
    "Part-number exclusions are not supported: {}. Search positively and exclude that identity during review.": "bad_request",
    "Invalid {}: {}": "bad_request",
    "Strict search cannot apply every constraint; see ignored_filters and parsed.adjusted_filters and use jlc_search_help(subcategory=...) for supported attributes": "bad_request",
    "lcsc must be an LCSC C-code (e.g., C6186); use jlc_get_part(mpn=...) to find the code for an MPN": "bad_request",
    "board_quantity and placements_per_board must be positive integers": "bad_request",
    "board_quantity and placements_per_board must be at most {} each": "bad_request",
    "Unsupported library_type: '{}'": "bad_request",
    "Unsupported pcba_type: '{}'": "bad_request",
    'Give a sort_spec only with sort_by="spec" or no sort_by (sort_by="{}" sorts by something else)': "bad_request",
    'Give a sort_spec with sort_by="spec": the spec to sort on, such as "RDS(on)", "Iq" or "Dropout@500mA"': "bad_request",
    "This catalog doesn't have PCBA types yet (they come with the next daily parts update); search without pcba_type and check pcba_type with jlc_get_part.": "failed",
    "Unsupported value for {}: '{}'": "bad_request",
    "Unsupported tag: '{}'": "bad_request",
    "Boards database not available": "failed",
    "Sensor database not available": "failed",
    "Database not available": "failed",
    "Design rules are not available.": "failed",
    "Categories not loaded": "failed",
    "Categories not loaded. Server may still be starting up.": "failed",
    "CSE client not initialized": "failed",
    "CSE credentials not configured. Set CSEARCH_USER and CSEARCH_PASS in environment.": "failed",
    "CSE authentication failed. Check CSEARCH_USER and CSEARCH_PASS.": "failed",
    "CSE model download failed (HTTP {})": "failed",
    "CSE model download failed (network/connection error)": "failed",
    "CSE model download too large ({} bytes, max {})": "failed",
    "CSE returned invalid zip file": "failed",
    "CSE refused the model download for part {}: {}": "failed",
    "SamacSys's daily model download limit for this shared server is used up; the KiCad model couldn't be downloaded. {} KiCad files pcbparts already has stored still work.": "rate_limited",
    "CSE search failed. Check server logs for details.": "failed",
    "CSE get_kicad failed. Check server logs for details.": "failed",
    # 0.10.16: SamacSys down (reason cse_down); before, "CSE search failed: SamacSys isn't answering, ..."
    "CSE is down, sorry: SamacSys isn't answering, so this server has paused its requests to it. Try again in {}.": "failed",
    "CSE is down, sorry: {} Try again in {}.": "failed",
    "CSE is down, sorry: SamacSys's model download couldn't be reached (connection failed). Try again in {}.": "failed",
    "CSE is down, sorry: SamacSys's model download returned HTTP {}. Try again in {}.": "failed",
    "Mouser API key not configured. Set MOUSER_API_KEY in environment.": "failed",
    "DigiKey API credentials not configured. Set DIGIKEY_CLIENT_ID and DIGIKEY_CLIENT_SECRET in environment.": "failed",
    "Mouser part lookup failed: {}": "failed",
    "Mouser part lookup failed. Check server logs for details.": "failed",
    "DigiKey part lookup failed: {}": "failed",
    "DigiKey part lookup failed. Check server logs for details.": "failed",
    "Failed to fetch EasyEDA data. Check server logs for details.": "failed",
    "Invalid EasyEDA response for {}": "failed",
    "Invalid EasyEDA response - missing pin data": "failed",
    "Search failed: query too complex. Reduce the number of filters.": "failed",
    "Board search failed": "failed",
    "Board retrieval failed": "failed",
    "{} daily quota exceeded ({} requests/day on this shared server). It resets at {}.{}": "rate_limited",
    "{} daily quota exceeded ({}). It resets at {}.{}": "rate_limited",
    "{} daily quota exceeded on this shared server. It resets at {}.{}": "rate_limited",
    "This address has used its {} Mouser and DigiKey lookups for today on this shared server; the count resets at 00:00 UTC. Answers pcbparts already has stored still work.{}": "rate_limited",
    "Live Mouser and DigiKey lookups are turned off for this address on this shared server. Answers pcbparts already has stored still work.{}": "rate_limited",
    "{} daily quota exceeded (counted by {}). This server tries again at {}.{}": "rate_limited",
    "{} lookups are limited to {} a minute on this shared server. Try again in {} s.{}": "rate_limited",
    "{} is limiting requests per minute. Try again in {} s.{}": "rate_limited",
    "{} refused this server's requests (HTTP 403). Try again in {} s.{}": "rate_limited",
    "DigiKey lookups are paused on this shared server. Try again in {} s. To skip the shared limits, run "
    "pcbparts-mcp with your own {}: {}. Meanwhile use jlc_search.": "rate_limited",
    "DigiKey lookups are busy on this shared server. Try again in {} s.": "rate_limited",
    "Couldn't check EasyEDA for {}'s symbol right now (lookup failed or EasyEDA is rate-limiting). Try again in a few minutes.": "rate_limited",
    "Subcategory not found: '{}'": "bad_request",
    "Category not found: '{}'": "bad_request",
    "Subcategory ID {} not found": "bad_request",
    "Category ID {} not found": "bad_request",
    "Invalid subcategory: '{}' is in {}, not {}; give a subcategory of that category, or only one of them": "bad_request",
    "Must provide subcategory_id or subcategory_name": "bad_request",
    "Must provide either query or part_id": "bad_request",
    "Must provide either lcsc or mpn": "bad_request",
    "Must provide either lcsc or uuid": "bad_request",
    "Query too long (max 500 characters)": "bad_request",
    "Query too long (max {} characters)": "bad_request",
    "Component too long (max 200 characters)": "bad_request",
    "Org too long (max 200 characters)": "bad_request",
    "Focus too long (max 200 characters)": "bad_request",
    "MPN too long (max 100 characters)": "bad_request",
    "Part number too long (max 500 characters)": "bad_request",
    "Too many {} (max {}, got {})": "bad_request",
    "Query contains invalid characters": "bad_request",
    "Query contains no searchable terms": "bad_request",
    "Invalid slug": "bad_request",
    "Give a DigiKey or manufacturer part number.": "bad_request",
    "Give at least one Mouser or manufacturer part number.": "bad_request",
    "Mouser takes up to {} part numbers per call, separated by |; got {}. Split the batch.": "bad_request",
    "Each Mouser part number must be 3-40 characters: {}": "bad_request",
    # part_lifecycle (0.10.0): per-part errors in results, and the call's own
    "Mouser API key not configured, nor DigiKey API credentials. Set MOUSER_API_KEY, or DIGIKEY_CLIENT_ID and DIGIKEY_CLIENT_SECRET, in environment.": "failed",
    'Give at least one part: an MPN, an LCSC code or {"mpn": ..., "manufacturer": ...}': "bad_request",
    'Invalid part: give an MPN, an LCSC code or {"mpn": ..., "manufacturer": ...}': "bad_request",
    "Invalid part: '{}' is a BOM placeholder (not fitted or not chosen), not a part number": "bad_request",
    "Invalid part: an MPN can't contain '|' (give each part on its own)": "bad_request",
    "Invalid part: control characters (a NUL, tab or line break) can't be in a part number, maker or LCSC code": "bad_request",
    "Invalid part: unpaired surrogate escapes (such as \\ud800) aren't text and can't be in a part number, maker or LCSC code": "bad_request",
    "lcsc must be an LCSC C-code (e.g., C6186), or give mpn instead": "bad_request",
    "Give a part number or an LCSC code": "bad_request",
    "Manufacturer too long (max 100 characters)": "bad_request",
    "Part not found: {}": "not_found",
    "Part {} not found": "not_found",
    "Board '{}' not found": "not_found",
    "No part found in the local snapshot for MPN '{}'": "not_found",
    "No parts found for '{}'": "not_found",
    "No ECAD model available for '{}'": "not_found",
    "No ECAD model available for '{}'{} matching that part number. Pass a candidate's cse_part_id as part_id to choose it explicitly.": "not_found",
    "No ECAD model available for part {}": "not_found",
    "No KiCad files found in model archive for part {}": "not_found",
    "No EasyEDA symbol available for {}": "not_found",
    "No EasyEDA symbol UUID for {}": "not_found",
}
NOT_TOOL_REPLIES = {"Unauthorized", "Rate limit exceeded", "Request body too large",  # HTTP answers
                    "Server is starting; try again in a moment", "No datasheet PDF found for {}",  # /mcp/datasheet
                    "The datasheet source didn't answer; try again later",
                    "Check the search filters and try again.", "Catalog unavailable. Try again later.",
                    "Enter one LCSC code.", "Code not in this catalog.", "Catalog history unavailable.",
                    "Usage unavailable."}

# Exception messages the tools pass on as {"error": str(e)}
EXCEPTION_MESSAGES = {
    "JLCPCB blocked request with WAF challenge — try again later": "failed",
    "JLCPCB rate limited — try again later": "rate_limited",
    "JLCPCB returned empty response — try again later": "failed",
    "JLCPCB connection failed — try again later": "failed",
    "JLCPCB request timed out — try again later": "failed",
    "JLCPCB returned HTTP {} — try again later": "failed",
    "JLCPCB API error: {}": "failed",
    "JLCPCB returned an unreadable response — try again later": "failed",
    "UUID is required": "bad_request",
    "Invalid UUID format": "bad_request",
    "EasyEDA has no symbol {}": "not_found",
    "Failed to fetch component data from EasyEDA": "failed",
    "Invalid EasyEDA response - missing dataStr": "failed",
    "DigiKey is limiting requests (HTTP 429). Try again later.": "rate_limited",
    "Mouser is limiting requests ({}). Try again later.": "rate_limited",
}


def _text(node) -> str:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "{}" for v in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _text(node.left) + _text(node.right)
    return "{}"


def _render(template: str) -> str:
    return template.replace("{}", "7")


class TestErrorSorting:
    def test_every_error_reply_in_the_code_is_sorted(self):
        """A new or reworded error message must be added to ERROR_REPLIES with its kind, so it can't
        count as "failed" by accident."""
        from pcbparts_mcp.server import _error_kind
        found = set()
        for path in SRC.rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Dict):
                    for key, value in zip(node.keys, node.values):
                        if isinstance(key, ast.Constant) and key.value == "error":
                            text = _text(value)
                            if text != "{}" and text not in NOT_TOOL_REPLIES:  # "{}": str(e), below
                                found.add(text)
        assert found - set(ERROR_REPLIES) == set(), "classify these in ERROR_REPLIES"
        assert set(ERROR_REPLIES) - found == set(), "no longer in the code: remove from ERROR_REPLIES"
        wrong = {t: (_error_kind(_render(t)), kind) for t, kind in ERROR_REPLIES.items() if _error_kind(_render(t)) != kind}
        assert wrong == {}

    def test_exception_messages_passed_on(self):
        from pcbparts_mcp.server import _error_kind
        client = (SRC / "client.py").read_text(encoding="utf-8")
        raised = {_text(node.args[0]) for node in ast.walk(ast.parse(client))
                  if isinstance(node, ast.Call)
                  and getattr(node.func, "id", "") in ("ValueError", "EasyEDAComponentNotFound", "JLCPCBUnavailable")
                  and node.args}
        assert raised - set(EXCEPTION_MESSAGES) == set(), "classify these in EXCEPTION_MESSAGES"
        wrong = {t: _error_kind(_render(t)) for t, kind in EXCEPTION_MESSAGES.items() if _error_kind(_render(t)) != kind}
        assert wrong == {}

    def test_real_limit_messages(self):
        """The messages DailyQuota really produces, in each state."""
        from pcbparts_mcp.server import _error_kind
        clock = Clock()
        quota = DailyQuota("DigiKey", 1, clock=clock, per_minute=1, own_key="DigiKey API credentials")
        assert quota.check() is None
        messages = [quota.check()["error"]]  # daily limit
        for reason in ("daily", "daily_unknown", "refused", "burst"):
            quota.pause(clock() + 1000 * (len(messages) + 1), reason)
            messages.append(quota.paused_error()["error"])
        minute = DailyQuota("Mouser", 10, clock=clock, per_minute=1, day_start_hour=6)
        minute.check()
        messages.append(minute.check()["error"])  # per-minute cap
        assert {_error_kind(m) for m in messages} == {"rate_limited"}, messages

    def test_user_text_cant_change_the_kind(self):
        """Messages are matched from their start, so what a user typed can't move them."""
        from pcbparts_mcp.server import _error_kind
        assert _error_kind("Part not found: Query too long (max 5 characters)") == "not_found"
        assert _error_kind("No JLCPCB parts found for MPN 'daily quota exceeded '") == "not_found"
        assert _error_kind("Something nobody expected") == "failed"

    def test_exceptions(self):
        from pcbparts_mcp.mcpkit import NotFoundError, ToolError, ValidationError
        from pcbparts_mcp.server import _exception_outcome
        assert _exception_outcome(ValidationError("bad args")) == "bad_request"
        assert _exception_outcome(NotFoundError("Unknown tool")) == "bad_request"
        assert _exception_outcome(ToolError("Error calling tool")) == "failed"
        assert _exception_outcome(RuntimeError("boom")) == "failed"
