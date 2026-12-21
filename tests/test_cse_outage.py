"""SamacSys requests paused after failures in a row: calls fail at once with no request, one probe
after the pause, stored answers still served. HTTP mock transports, a fake clock and fake sleeps."""

import asyncio
import base64
import io
import logging
import sqlite3
import zipfile
from contextlib import asynccontextmanager

import httpx
import pytest
from _client import Client

import pcbparts_mcp.server as server
from pcbparts_mcp import cse as cse_module, stats
from pcbparts_mcp.cse import CSEClient, CSEUnavailable, wait_text
from pcbparts_mcp.cse_store import CSEStore

NOW = 1_793_546_220.0  # 2026-11-01T15:17:00Z
SUCCESS = {"status": "Success", "partCount": 1,
           "parts": [{"PartNo": "P1", "Manuf": "TI", "PartID": 1, "ECAD_M": "x", "Quality": 3}]}
# 0.10.16: both tools say SamacSys is down (they said "CSE search failed: ..." / "CSE get_kicad failed: ...")
PAUSED = "CSE is down, sorry: SamacSys isn't answering, so this server has paused its requests to it. Try again in {}."
SEARCH = KICAD = PAUSED
PAUSE_LOG = ("CSE requests paused for 300 s after server errors on 2 calls in a row; calls fail at once "
             "until SamacSys answers a probe")
LOGINS = [("first-user", "first-pass"), ("second-user", "second-pass")]


def kicad_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("P1/KiCad/P1.kicad_sym", "(kicad_symbol_lib)")
        zf.writestr("P1/KiCad/P1.kicad_mod", "(module P1)")
    return buf.getvalue()


def ok():
    return httpx.Response(200, json=SUCCESS)


def files():
    return httpx.Response(200, content=kicad_zip(), headers={"content-type": "application/zip"})


def quota():
    return httpx.Response(200, content=b"Error: Daily part download quota exceeded",
                          headers={"content-type": "text/plain"})


class Hold:
    """A reply that waits for its event first: a request still out."""

    def __init__(self, reply):
        self.event, self.reply = asyncio.Event(), reply


class Fake:
    """A CSEClient answering every request from a list (a response, an exception to raise, or a Hold),
    with the fake clock its sleeps move. users: the login each request went out with (downloads)."""

    def __init__(self, replies, store_path=None):
        self.replies = list(replies)
        self.requests: list[httpx.Request] = []
        self.sent = asyncio.Event()  # set by the first request
        self.now = NOW

        async def sleep(seconds):
            self.now += seconds

        self.client = CSEClient(store_path, clock=lambda: self.now, sleep=sleep, monotonic=lambda: self.now)
        self.client._http = httpx.AsyncClient(transport=httpx.MockTransport(self.answer))

    async def answer(self, request):
        self.requests.append(request)
        self.sent.set()
        reply = self.replies.pop(0)
        if isinstance(reply, Hold):
            await reply.event.wait()
            reply = reply.reply
        if isinstance(reply, Exception):
            raise reply
        return reply

    @property
    def users(self) -> list[str]:
        return [base64.b64decode(r.headers["authorization"].split()[1]).decode("utf-8").split(":")[0]
                for r in self.requests if "authorization" in r.headers]

    async def trip(self):
        """Server errors on two calls (a search and its retry, then a second search, not retried: retries
        are off): requests paused from now for 300 s. Three requests."""
        self.replies[:0] = [httpx.Response(503), httpx.Response(503), httpx.Response(503)]
        for query in ("TRIP1", "TRIP2"):
            with pytest.raises(ValueError, match="HTTP 503"):
                await self.client.search(query)
        return self.now


@pytest.fixture
async def make(monkeypatch):
    monkeypatch.setattr(cse_module, "CSE_RATE_LIMIT", 0)
    monkeypatch.setattr(cse_module, "CSE_USER", LOGINS[0][0])
    monkeypatch.setattr(cse_module, "CSE_PASS", LOGINS[0][1])
    made = []

    def create(*replies, store_path=None):
        made.append(Fake(replies, store_path))
        return made[-1]

    yield create
    for item in made:
        await item.client.close()


def sent() -> int:
    return stats.usage.summary()["totals"]["upstream"]["cse"]["sent"]


async def test_trip_fails_fast(make, caplog):
    caplog.set_level(logging.INFO, logger="pcbparts_mcp.cse")
    f = make()
    await f.trip()
    assert len(f.requests) == 3
    with pytest.raises(CSEUnavailable) as raised:
        await f.client.search("P2")
    assert raised.value.wait == "5 min"
    assert await f.client.get_kicad(part_id=7) == {"error": KICAD.format("5 min")}
    assert await f.client.get_kicad(query="P3") == {"error": KICAD.format("5 min")}
    f.now += 299
    assert await f.client.get_kicad(part_id=8) == {"error": KICAD.format("1 s")}
    assert len(f.requests) == 3 and sent() == 3
    assert caplog.messages.count(PAUSE_LOG) == 1
    assert not any("sending it again" in m for m in caplog.messages[caplog.messages.index(PAUSE_LOG):])


async def test_probe_cycle(make, caplog):
    """Each failed probe starts a longer pause: 5 min, then 30, then an hour, hourly until an answer."""
    caplog.set_level(logging.INFO, logger="pcbparts_mcp.cse")
    f = make()
    started = await f.trip()
    f.now = started + 300  # the pause is over: one request goes out, not retried
    for pause in (1800, 3600, 3600):
        sent_before = len(f.requests)
        f.replies.append(httpx.Response(503))
        with pytest.raises(ValueError, match="HTTP 503") as failed:
            await f.client.search("P1")
        assert failed.value.error == {"error": "CSE is down, sorry: SamacSys's search returned HTTP 503. "
                                               f"Try again in {wait_text(pause)}."}
        assert len(f.requests) == sent_before + 1
        with pytest.raises(CSEUnavailable) as raised:  # failed: a longer pause starts
            await f.client.search("P1")
        assert raised.value.retry_in == pause and len(f.requests) == sent_before + 1
        f.now += pause - 1  # still paused a second before its end
        assert await f.client.get_kicad(part_id=7) == {"error": KICAD.format("1 s")}
        f.now += 1
    assert caplog.messages.count("CSE requests paused for 3600 s more: the probe after the pause got a server "
                                 "error; paused since 2026-11-01T15:17:03Z") == 2
    f.replies.append(ok())
    assert (await f.client.search("P1"))["total"] == 1
    assert ("CSE requests resumed at 2026-11-01T17:52:03Z: SamacSys answered; paused since "
            "2026-11-01T15:17:03Z") in caplog.messages
    f.replies += [httpx.Response(503), ok()]  # as usual again: a failure is retried
    assert (await f.client.search("P2"))["total"] == 1
    assert len(f.requests) == 9 and caplog.messages.count(PAUSE_LOG) == 1
    await f.trip()  # a new outage starts with the short pause again
    with pytest.raises(CSEUnavailable) as raised:
        await f.client.search("P3")
    assert raised.value.retry_in == 300 and caplog.messages.count(PAUSE_LOG) == 2


async def test_straggler_keeps_the_short_pause(make):
    """A request sent before the pause that fails during the probe's turn isn't the probe: it restarts
    the current pause, as any server error does, but doesn't move to a longer one."""
    f = make()
    started = await f.trip()
    f.now = started + 300
    f.client._record(transient=True, outcome="outage", call=object())  # another call's late failure
    with pytest.raises(CSEUnavailable) as raised:
        await f.client.search("P1")
    assert raised.value.retry_in == 300 and f.client._outage_pauses == 0


async def test_calls_during_probe(make):
    f = make()
    started = await f.trip()
    f.now = started + 300
    held = Hold(ok())
    f.replies.append(held)
    probe = asyncio.create_task(f.client.search("P1"))
    while len(f.requests) < 4:
        await asyncio.sleep(0)
    probe_wait = wait_text(cse_module.CSE_REQUEST_TIMEOUT)
    with pytest.raises(CSEUnavailable) as raised:
        await f.client.search("P2")
    assert raised.value.wait == probe_wait
    assert await f.client.get_kicad(part_id=7) == {"error": KICAD.format(probe_wait)}
    assert len(f.requests) == 4  # no pile-up behind the probe
    held.event.set()
    assert (await probe)["total"] == 1
    f.replies.append(files())
    assert "error" not in await f.client.get_kicad(part_id=7)


async def test_a_probe_whose_caller_left_still_ends_the_outage(make):
    f = make()
    started = await f.trip()
    f.now = started + 300
    held = Hold(ok())
    f.replies.append(held)
    probe = asyncio.create_task(f.client.search("P1"))
    while len(f.requests) < 4:
        await asyncio.sleep(0)
    probe.cancel()
    with pytest.raises(asyncio.CancelledError):
        await probe
    held.event.set()
    await asyncio.gather(*f.client._requests._tasks)
    assert (await f.client.search("P1"))["total"] == 1
    assert len(f.requests) == 4  # the probe's own answer
    f.replies.append(ok())
    assert (await f.client.search("P2"))["total"] == 1


@pytest.mark.parametrize("stored", ["memory", "store"])
async def test_stored_answers(make, tmp_path, stored):
    f = make(store_path=str(tmp_path / "cse.db") if stored == "store" else None)
    await f.trip()
    row = cse_module._normalize_part(SUCCESS["parts"][0])
    result, kicad = {"results": [row], "total": 1}, {"kicad_symbol": "sym", "kicad_footprint": "mod"}
    if stored == "memory":
        f.client._cache.set("cse:p1:0", result)
        f.client._kicad_cache.set("kicad:1", kicad)
    else:
        f.client._store.put_search("P1", 0, result)
        f.client._store.put_kicad(1, kicad)
    assert await f.client.search("P1") == result
    assert await f.client.get_kicad(query="P1") == {"part_id": 1, **row, **kicad}
    assert await f.client.get_kicad(part_id=1) == {"part_id": 1, **kicad}
    assert len(f.requests) == 3


async def test_quota_does_not_trip(make, monkeypatch):
    monkeypatch.setattr(cse_module, "CSE_EXTRA_LOGINS", LOGINS[1:])
    f = make(quota(), quota(), ok())
    for part_id in (7, 8):
        reply = await f.client.get_kicad(part_id=part_id)
        assert "daily model download limit" in reply["error"]
    assert f.client._outage_since is None and f.client._guard.failures_in_a_row == 0
    assert (await f.client.search("P1"))["total"] == 1
    assert len(f.requests) == 3  # the second download: both logins paused, nothing sent


async def test_no_login_rotation(make, monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger="pcbparts_mcp.cse")
    monkeypatch.setattr(cse_module, "CSE_EXTRA_LOGINS", LOGINS[1:])
    f = make(httpx.Response(503), httpx.ReadTimeout("slow"), httpx.Response(503))
    assert await f.client.get_kicad(part_id=7) == {"error": "CSE model download failed (network/connection error)"}
    # a second call's server error (not retried: two failures in a row) starts the pause
    assert await f.client.get_kicad(part_id=8) == {  # it started the pause: its wait
        "error": "CSE is down, sorry: SamacSys's model download returned HTTP 503. Try again in 5 min."}
    assert await f.client.get_kicad(part_id=9) == {"error": KICAD.format("5 min")}
    states = f.client._states()
    assert all(s.paused_until == 0.0 and s.refused_since is None and not s.auth_failed for s in states)
    assert f.client._current == 0 and "moved to login" not in caplog.text
    f.now += 300
    f.replies.append(files())
    assert "error" not in await f.client.get_kicad(part_id=8)
    assert f.users == ["first-user"] * 4


async def test_one_failure_does_not_trip(make):
    f = make(httpx.Response(503), ok(), httpx.ReadTimeout("slow"), ok())
    assert (await f.client.search("P1"))["total"] == 1
    with pytest.raises(ValueError):
        await f.client.search("P2")
    assert (await f.client.search("P3"))["total"] == 1
    assert f.client._outage_since is None and len(f.requests) == 4


async def test_pause_off(make, monkeypatch):
    monkeypatch.setattr(cse_module, "CSE_OUTAGE_PAUSE_SECONDS", 0)
    f = make(httpx.Response(503))
    await f.trip()
    with pytest.raises(ValueError, match="HTTP 503"):  # sent, not retried (retries are off)
        await f.client.search("P1")
    assert len(f.requests) == 4 and f.client._outage_since is None


async def test_tool_replies(make, monkeypatch, caplog):
    f = make()
    await f.trip()

    @asynccontextmanager
    async def lifespan(app):
        yield {}

    monkeypatch.setattr(server.mcp._lowlevel_server, "lifespan", lifespan)
    monkeypatch.setattr(server, "_cse_client", f.client)
    with caplog.at_level(logging.INFO):
        async with Client(server.mcp) as mcp:
            search = await mcp.call_tool("cse_search", {"query": "P2"})
            kicad = await mcp.call_tool("cse_get_kicad", {"query": "P3"})
    assert search.is_error is False and search.structured_content == {"error": SEARCH.format("5 min")}
    assert kicad.is_error is False and kicad.structured_content == {"error": KICAD.format("5 min")}
    assert not any(r.levelno >= logging.ERROR for r in caplog.records)  # no line per call
    day = stats.usage.summary()["days"][0]
    assert day["tools"]["cse_search"]["failed"] == 1 and day["tools"]["cse_get_kicad"]["failed"] == 1
    assert day["reasons"] == {"cse_search": {"cse_down": 1}, "cse_get_kicad": {"cse_down": 1}}
    assert len(f.requests) == 3
    assert not any(part in caplog.text for login in LOGINS for part in login)


@pytest.mark.parametrize("failure,cause", [
    (lambda: httpx.Response(503), "SamacSys's search returned HTTP 503."),
    (lambda: httpx.ConnectError("refused"), "SamacSys's search couldn't be reached (connection failed)."),
])
async def test_tool_replies_down(make, monkeypatch, caplog, failure, cause):
    """A search SamacSys didn't answer (before any pause) says CSE is down, counted as cse_down; a
    timeout or another unexpected failure keeps the old reply and reason. 0.10.17: SamacSys's outage
    is logged at WARNING (each was an ERROR line), this server's own failures at ERROR."""
    f = make(httpx.ReadTimeout("slow"), failure(), failure())

    @asynccontextmanager
    async def lifespan(app):
        yield {}

    monkeypatch.setattr(server.mcp._lowlevel_server, "lifespan", lifespan)
    monkeypatch.setattr(server, "_cse_client", f.client)
    with caplog.at_level(logging.INFO, logger="pcbparts_mcp.server"):
        async with Client(server.mcp) as mcp:
            slow = await mcp.call_tool("cse_search", {"query": "P4"})  # then retries are off: one request each
            search = await mcp.call_tool("cse_search", {"query": "P2"})
            kicad = await mcp.call_tool("cse_get_kicad", {"query": "P3"})
    assert len(f.requests) == 3
    failed = [(r.levelno, r.getMessage().split(":")[0]) for r in caplog.records if " failed: " in r.getMessage()]
    assert failed == [(logging.ERROR, "CSE search failed"), (logging.WARNING, "CSE search failed"),
                      (logging.WARNING, "CSE get_kicad failed")]
    # the second call's failure starts the pause: its reply gives the pause's wait
    assert search.structured_content == {"error": f"CSE is down, sorry: {cause} Try again in a few minutes."}
    assert kicad.structured_content == {"error": f"CSE is down, sorry: {cause} Try again in 5 min."}
    assert slow.structured_content == {"error": "CSE search failed. Check server logs for details."}
    day = stats.usage.summary()["days"][0]
    assert day["reasons"] == {"cse_search": {"cse_down": 1, "cse_lookup_failed": 1}, "cse_get_kicad": {"cse_down": 1}}


@pytest.mark.parametrize("seconds,text", [(0, "1 s"), (0.2, "1 s"), (45, "45 s"), (59.5, "1 min"),
                                          (60, "1 min"), (61, "2 min"), (300, "5 min"), (1800, "30 min")])
def test_wait_text(seconds, text):
    assert wait_text(seconds) == text



async def test_one_call_never_pauses_everyone(make):
    """Fable review of 0.10.15: one bad archive, with its retry, paused every SamacSys call for 5 minutes."""
    not_zip = httpx.Response(200, content=b"<html>busy</html>", headers={"content-type": "text/html"})
    f = make(not_zip, not_zip, ok())
    assert await f.client.get_kicad(part_id=7) == {"error": "CSE returned invalid zip file"}
    assert (await f.client.search("P1"))["total"] == 1 and f.client._outage_since is None


async def test_an_unreadable_search_and_its_retry_dont_pause(make):
    unreadable = httpx.Response(200, content=b"<html>", headers={"content-type": "text/html"})
    f = make(unreadable, unreadable, ok())
    with pytest.raises(ValueError, match="unreadable reply"):
        await f.client.search("odd%query")
    assert (await f.client.search("P1"))["total"] == 1 and f.client._outage_since is None


async def test_one_calls_server_error_and_retry_dont_pause(make):
    f = make(httpx.Response(503), httpx.Response(503), ok())
    with pytest.raises(ValueError, match="HTTP 503"):
        await f.client.search("P1")
    assert (await f.client.search("P2"))["total"] == 1 and len(f.requests) == 3


async def test_timeouts_dont_pause(make):
    """Healthy calls can take a minute: two timeouts, even close together, aren't an outage."""
    f = make(httpx.ReadTimeout("slow"), httpx.ReadTimeout("slow"), ok())
    for query in ("A", "B"):
        with pytest.raises(ValueError):
            await f.client.search(query)
    assert (await f.client.search("P1"))["total"] == 1 and f.client._outage_since is None


async def test_server_errors_hours_apart_dont_pause(make):
    f = make(httpx.Response(503), httpx.Response(503), ok())
    with pytest.raises(ValueError, match="HTTP 503"):
        await f.client.search("A")  # retried: two requests, one call
    f.now += 6 * 3600
    f.replies[:0] = [httpx.Response(503)]
    with pytest.raises(ValueError, match="HTTP 503"):
        await f.client.search("B")
    assert f.client._outage_since is None  # the first is outside the 5-minute window
    assert (await f.client.search("C"))["total"] == 1


async def restarted(make, f, *replies):
    """The same store opened by a new client at f's time: a restart (close() writes the pause)."""
    store_path = str(f.client._store.path)
    await f.client.close()
    again = make(*replies, store_path=store_path)
    again.now = f.now
    return again


async def test_pause_survives_a_restart(make, tmp_path, caplog):
    """0.10.17: the daily data deploy restarted the server mid-outage, and its first calls waited on
    SamacSys to fail again before pausing."""
    caplog.set_level(logging.INFO, logger="pcbparts_mcp.cse")
    f = make(store_path=str(tmp_path / "cse.db"))
    started = await f.trip()
    f.now += 60
    g = await restarted(make, f)
    with pytest.raises(CSEUnavailable) as raised:
        await g.client.search("P1")
    assert raised.value.retry_in == 240 and g.requests == []
    assert ("CSE requests still paused after a restart: SamacSys stopped answering at 2026-11-01T15:17:03Z; "
            "next try at 2026-11-01T15:22:03Z") in caplog.messages
    g.now = started + 300  # over: the next call is the probe, and a failed probe gets the longer pause
    g.replies.append(httpx.Response(503))
    with pytest.raises(ValueError, match="HTTP 503"):
        await g.client.search("P1")
    h = await restarted(make, g, ok())
    with pytest.raises(CSEUnavailable) as raised:
        await h.client.search("P1")
    assert raised.value.retry_in == 1800 and h.requests == []
    h.now += 1800
    assert (await h.client.search("P1"))["total"] == 1  # answered: the pause ends, in the store too
    await h.client.close()
    assert h.client._outage_since is None
    store = CSEStore(h.client._store.path)
    try:
        assert store.get_outage() is None
    finally:
        store.close()


async def test_a_pause_over_before_the_restart_is_probed(make, tmp_path):
    f = make(store_path=str(tmp_path / "cse.db"))
    await f.trip()
    f.now += 3 * 3600  # down for hours: the first call is the probe, the others wait on it
    held = Hold(ok())
    g = await restarted(make, f, held)
    probe = asyncio.create_task(g.client.search("P1"))
    # The probe reads the store in a worker thread before its request goes out, so no number of
    # loop turns is sure to be enough (1,000 weren't on main's Ubuntu run): wait for the request
    # itself, or for the probe to end without one.
    sent = asyncio.create_task(g.sent.wait())
    await asyncio.wait({sent, probe}, return_when=asyncio.FIRST_COMPLETED)
    sent.cancel()
    assert g.requests
    with pytest.raises(CSEUnavailable):
        await g.client.search("P2")
    held.event.set()
    assert (await probe)["total"] == 1
    assert g.client._outage_since is None and len(g.requests) == 1


async def test_no_pause_restored_when_pauses_are_off(make, tmp_path, monkeypatch):
    f = make(store_path=str(tmp_path / "cse.db"))
    await f.trip()
    monkeypatch.setattr(cse_module, "CSE_OUTAGE_PAUSE_SECONDS", 0)
    g = await restarted(make, f, ok())
    assert g.client._outage_since is None and (await g.client.search("P1"))["total"] == 1


def test_outage_table_added_to_an_older_store(tmp_path):
    """A store written before 0.10.17 has no outage table: opening it adds one."""
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE kicad (part_id TEXT PRIMARY KEY, files TEXT NOT NULL, fetched_at REAL NOT NULL)")
    conn.commit()
    conn.close()
    store = CSEStore(path)
    try:
        assert store.get_outage() is None
        assert store.put_outage((1.0, 2.0, 1)) and store.get_outage() == (1.0, 2.0, 1)
        assert store.put_outage((1.0, 3.0, 2)) and store.get_outage() == (1.0, 3.0, 2)  # one row
        assert store.put_outage(None) and store.get_outage() is None
    finally:
        store.close()


async def test_a_failed_pause_write_doesnt_stop_close(make, tmp_path, monkeypatch, caplog):
    """The store logs SQLite errors itself; anything else in the write is logged, not raised from
    close(), which the server's shutdown awaits before closing its other stores."""
    f = make(store_path=str(tmp_path / "cse.db"))

    def broken(state):
        raise OSError("disk gone")

    monkeypatch.setattr(f.client._store, "put_outage", broken)
    with caplog.at_level(logging.WARNING, logger="pcbparts_mcp.cse"):
        await f.trip()
        await f.client.close()
    assert "CSE outage pause not stored: disk gone" in caplog.messages
