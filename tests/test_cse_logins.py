"""SamacSys model downloads with optional extra logins: parsing, rotation on quota refusals and
401s, the pause per login, and logs and replies that never hold a user or password. HTTP mock
transports, a fake clock and fake sleeps only."""

import asyncio
import base64
import io
import json
import logging
import zipfile

import httpx
import pytest
from fastmcp import Client

import pcbparts_mcp.server as server
from pcbparts_mcp import cse as cse_module, stats
from pcbparts_mcp.config import cse_extra_logins
from pcbparts_mcp.cse import CSEClient

NOW = 1_793_546_220.0  # 2026-11-01T15:17:00Z
LOGINS = [("alpha-login", "alpha-secret"), ("bravo-login", "bravo-secret"), ("charlie-login", "charlie-secret")]
NUMBER = {user: n for n, (user, _) in enumerate(LOGINS, 1)}
QUOTA_BODY = b"Error: Daily part download quota exceeded"
QUOTA = ("SamacSys's daily model download limit for this shared server is used up; "
         "the KiCad model couldn't be downloaded. Try again at {} (UTC), when this server next checks the quota. "
         "KiCad files pcbparts already has stored still work.")
AUTH = "CSE authentication failed. Check CSEARCH_USER and CSEARCH_PASS."
GAP = "extra SamacSys logins are read from CSEARCH_USER_2 and CSEARCH_PASS_2 up, in order, until one is missing"


def kicad_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("P1/KiCad/P1.kicad_sym", "(kicad_symbol_lib)")
        zf.writestr("P1/KiCad/P1.kicad_mod", "(module P1)")
    return buf.getvalue()


def files():
    return httpx.Response(200, content=kicad_zip(), headers={"content-type": "application/zip"})


def text(body: bytes, status: int = 200):
    return httpx.Response(status, content=body, headers={"content-type": "text/plain"})


def quota():
    return text(QUOTA_BODY)


def login_number(request: httpx.Request) -> int:
    user = base64.b64decode(request.headers["authorization"].split()[1]).decode("utf-8").split(":")[0]
    return NUMBER[user]


class Fake:
    """A CSEClient answering downloads from a list of replies; each request moves the fake clock 1 s
    and records the number of the login it went out with."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.logins: list[int] = []
        self.now = NOW

        async def sleep(seconds):
            self.now += seconds

        self.client = CSEClient(clock=lambda: self.now, sleep=sleep, monotonic=lambda: self.now)
        self.client._http = httpx.AsyncClient(transport=httpx.MockTransport(self.answer))

    def answer(self, request):
        self.logins.append(login_number(request))
        self.now += 1
        return self.replies.pop(0)


def use_logins(monkeypatch, count):
    monkeypatch.setattr(cse_module, "CSE_USER", LOGINS[0][0])
    monkeypatch.setattr(cse_module, "CSE_PASS", LOGINS[0][1])
    monkeypatch.setattr(cse_module, "CSE_EXTRA_LOGINS", LOGINS[1:count])


@pytest.fixture
async def make(monkeypatch):
    monkeypatch.setattr(cse_module, "CSE_RATE_LIMIT", 0)
    made = []

    def create(*replies, logins=3):
        use_logins(monkeypatch, logins)
        made.append(Fake(replies))
        return made[-1]

    yield create
    for item in made:
        await item.client.close()


def upstream() -> dict:
    return stats.usage.summary()["totals"]["upstream"]["cse"]


class TestConfig:
    def test_read_in_order(self):
        env = {"CSEARCH_USER_2": " b ", "CSEARCH_PASS_2": "pb", "CSEARCH_USER_3": "c", "CSEARCH_PASS_3": "pc"}
        assert cse_extra_logins(env, ("a", "pa")) == ([("b", "pb"), ("c", "pc")], [])

    def test_gap(self):
        env = {"CSEARCH_USER_2": "b", "CSEARCH_PASS_2": "pb", "CSEARCH_USER_4": "d", "CSEARCH_PASS_4": "pd"}
        assert cse_extra_logins(env, ("a", "pa")) == ([("b", "pb")], [
            f"CSEARCH_PASS_4 is ignored: {GAP} (CSEARCH_USER_3 is)",
            f"CSEARCH_USER_4 is ignored: {GAP} (CSEARCH_USER_3 is)"])

    def test_user_without_password(self):
        env = {"CSEARCH_USER_2": "b", "CSEARCH_USER_3": "c", "CSEARCH_PASS_3": "pc"}
        assert cse_extra_logins(env, ("a", "pa")) == ([], [
            "CSEARCH_USER_2 is ignored: CSEARCH_PASS_2 is missing",
            f"CSEARCH_PASS_3 is ignored: {GAP} (CSEARCH_PASS_2 is)",
            f"CSEARCH_USER_3 is ignored: {GAP} (CSEARCH_PASS_2 is)"])

    def test_password_without_user(self):
        env = {"CSEARCH_USER_2": "b", "CSEARCH_PASS_2": "pb", "CSEARCH_PASS_3": "pc"}
        assert cse_extra_logins(env, ("a", "pa")) == (
            [("b", "pb")], ["CSEARCH_PASS_3 is ignored: CSEARCH_USER_3 is missing"])

    def test_blank_is_unset(self):
        env = {"CSEARCH_USER_2": "  ", "CSEARCH_PASS_2": "", "CSEARCH_USER_X": "x", "CSEARCH_USER": "a"}
        assert cse_extra_logins(env, ("a", "pa")) == ([], [])

    def test_duplicates(self):
        env = {"CSEARCH_USER_2": "A", "CSEARCH_PASS_2": "other", "CSEARCH_USER_3": "c", "CSEARCH_PASS_3": "pc",
               "CSEARCH_USER_4": "C ", "CSEARCH_PASS_4": "pc2", "CSEARCH_USER_5": "e", "CSEARCH_PASS_5": "pe"}
        logins, warnings = cse_extra_logins(env, ("a", "pa"))
        assert logins == [("c", "pc"), ("e", "pe")]
        assert warnings == [f"CSEARCH_USER_{n} is ignored: it's the same user as an earlier SamacSys login"
                            for n in (2, 4)]

    def test_extras_without_the_first(self):
        env = {"CSEARCH_USER_2": "b", "CSEARCH_PASS_2": "pb"}
        for first in (("", ""), ("a", "")):
            assert cse_extra_logins(env, first) == ([("b", "pb")], [
                "Extra SamacSys logins are set without CSEARCH_USER and CSEARCH_PASS: KiCad model downloads are off"])

    def test_warnings_hold_no_values(self):
        env = {"CSEARCH_USER_2": "user-two", "CSEARCH_USER_3": "user-three", "CSEARCH_PASS_3": "pass-three",
               "CSEARCH_USER_5": "user-five", "CSEARCH_PASS_6": "pass-six"}
        logins, warnings = cse_extra_logins(env, ("", ""))
        assert logins == [] and len(warnings) == 5
        assert not any(value in " ".join(warnings) for value in ("user-", "pass-"))


class TestRotation:
    async def test_quota_moves_on(self, make, caplog):
        caplog.set_level(logging.INFO, logger="pcbparts_mcp.cse")
        f = make(quota(), files())
        reply = await f.client.get_kicad(part_id=7)
        assert reply["kicad_symbol"] == "(kicad_symbol_lib)" and "error" not in reply
        assert f.logins == [1, 2]
        assert (upstream()["sent"], upstream()["retries"], upstream()["rate_limited"]) == (2, 0, 0)
        assert ("CSE daily download quota refused at 2026-11-01T15:17:01Z for login 1: 0 downloads stored "
                "in the last 24 h (all logins together); next try at 2026-11-01T15:47:01Z") in caplog.messages
        assert "CSE downloads moved to login 2" in caplog.messages
        f.replies.append(files())
        assert "error" not in await f.client.get_kicad(part_id=8)
        assert f.logins == [1, 2, 2]  # stays on the login that works

    async def test_all_refused(self, make, caplog):
        caplog.set_level(logging.INFO, logger="pcbparts_mcp.cse")
        f = make(quota(), quota(), quota())
        expected = QUOTA.format("2026-11-01T15:47:01Z")  # login 1's next try, the earliest
        assert await f.client.get_kicad(part_id=7) == {"part_id": 7, "error": expected}
        assert f.logins == [1, 2, 3] and upstream()["rate_limited"] == 1
        f.now = NOW + 1800
        assert await f.client.get_kicad(part_id=8) == {"part_id": 8, "error": expected}
        assert f.logins == [1, 2, 3]  # nothing goes out before then
        f.now = NOW + 1801
        f.replies.append(files())
        assert "error" not in await f.client.get_kicad(part_id=9)
        assert f.logins == [1, 2, 3, 1]
        assert ("CSE downloads accepted again at 2026-11-01T15:47:02Z for login 1; "
                "refused since 2026-11-01T15:17:01Z, last refused 2026-11-01T15:17:01Z") in caplog.messages
        f.replies.append(files())
        assert "error" not in await f.client.get_kicad(part_id=10)
        assert f.logins == [1, 2, 3, 1, 1]
        assert sum("accepted again" in m for m in caplog.messages) == 1

    async def test_back_after_pause(self, make, caplog):
        caplog.set_level(logging.INFO, logger="pcbparts_mcp.cse")
        f = make(quota(), files(), logins=2)
        await f.client.get_kicad(part_id=7)
        f.now = NOW + 1801  # login 1's next try
        f.replies += [quota(), files()]
        assert "error" not in await f.client.get_kicad(part_id=8)
        assert f.logins == [1, 2, 2, 1]
        assert any(m.startswith("CSE downloads accepted again at") and "for login 1;" in m for m in caplog.messages)
        assert not any("for login 2;" in m for m in caplog.messages if "accepted again" in m)

    async def test_cleared_login_retried(self, make):
        """A login refused earlier in a call is tried again in it once another call's download,
        sent after that refusal, shows it works: the quota error only when every usable login is paused."""
        f = make(logins=2)
        held = asyncio.Event()

        async def answer(request):
            f.logins.append(login_number(request))
            part = request.url.params["partID"]
            if part == "2" and len(f.logins) == 2:  # call B on login 2: answered last
                await held.wait()
                return quota()
            return quota() if len(f.logins) in (1, 3) else files()

        await f.client._http.aclose()
        f.client._http = httpx.AsyncClient(transport=httpx.MockTransport(answer))
        b = asyncio.create_task(f.client.get_kicad(part_id=2))  # login 1: quota, then login 2 (held)
        while len(f.logins) < 2:
            await asyncio.sleep(0)
        f.now += 1801  # login 1's next try
        assert "error" not in await f.client.get_kicad(part_id=3)  # login 2: quota, login 1: works
        held.set()
        assert "error" not in await b  # login 2 refuses B too: back to login 1
        assert f.logins == [1, 2, 2, 1, 1]

    async def test_queued_takes_next(self, make, monkeypatch):
        """A download waiting for the semaphore picks its login after the one ahead of it is refused."""
        monkeypatch.setattr(cse_module, "CSE_CONCURRENT_LIMIT", 1)
        f = make()
        gate = asyncio.Event()

        async def answer(request):
            f.logins.append(login_number(request))
            if len(f.logins) == 1:
                await gate.wait()
                return quota()
            return files()

        await f.client._http.aclose()
        f.client._http = httpx.AsyncClient(transport=httpx.MockTransport(answer))
        first = asyncio.create_task(f.client.get_kicad(part_id=7))
        while not f.logins:
            await asyncio.sleep(0)
        second = asyncio.create_task(f.client.get_kicad(part_id=8))
        for _ in range(10):
            await asyncio.sleep(0)
        gate.set()
        replies = await asyncio.gather(first, second)
        assert all("error" not in reply for reply in replies)
        assert f.logins == [1, 2, 2]

    async def test_retry_then_quota(self, make):
        f = make(httpx.Response(503), quota(), files())
        assert "error" not in await f.client.get_kicad(part_id=7)
        assert f.logins == [1, 1, 2]
        assert (upstream()["sent"], upstream()["retries"]) == (3, 1)

    async def test_quota_5xx_keeps_error(self, make):
        f = make(text(QUOTA_BODY, 503))
        assert await f.client.get_kicad(part_id=7) == {"error": "CSE model download failed (HTTP 503)"}
        assert f.logins == [1]


class TestAuth:
    async def test_401_moves_on(self, make, caplog):
        caplog.set_level(logging.INFO, logger="pcbparts_mcp.cse")
        f = make(httpx.Response(401), files(), files())
        assert "error" not in await f.client.get_kicad(part_id=7)
        assert f.logins == [1, 2]
        errors = [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR]
        assert errors == ["CSE login 1 failed authentication (HTTP 401): check its user and password"]
        assert "error" not in await f.client.get_kicad(part_id=8)
        assert f.logins == [1, 2, 2]  # login 1 is skipped from now on
        assert (upstream()["sent"], upstream()["retries"]) == (3, 0)

    async def test_stale_success_keeps_401(self, make, caplog):
        """A reply to a login-1 download sent before login 1's 401 doesn't undo the 401."""
        caplog.set_level(logging.INFO, logger="pcbparts_mcp.cse")
        f = make(logins=2)
        first_reply = asyncio.Event()

        async def answer(request):
            f.logins.append(login_number(request))
            f.now += 1
            if request.url.params["partID"] == "1":  # call A, sent first, answered late
                await first_reply.wait()
                return files()
            if f.logins[-1] == 1:
                return httpx.Response(401)
            first_reply.set()  # B on login 2: A's files land first, then the quota refusal
            for _ in range(5):
                await asyncio.sleep(0)
            return quota()

        await f.client._http.aclose()
        f.client._http = httpx.AsyncClient(transport=httpx.MockTransport(answer))
        a = asyncio.create_task(f.client.get_kicad(part_id=1))
        await asyncio.sleep(0)
        reply_a, reply_b = await asyncio.gather(a, f.client.get_kicad(part_id=2))
        assert "error" not in reply_a and f.logins == [1, 1, 2]
        assert reply_b["error"] == QUOTA.format("2026-11-01T15:47:03Z")  # login 2, the one usable, is paused
        assert f.client._states()[0].auth_failed and "authenticated again" not in caplog.text

    async def test_401_then_paused(self, make):
        f = make(quota(), httpx.Response(401), logins=2)
        assert await f.client.get_kicad(part_id=7) == {"part_id": 7, "error": QUOTA.format("2026-11-01T15:47:01Z")}
        assert f.logins == [1, 2]

    async def test_401_on_every_login(self, make, caplog):
        caplog.set_level(logging.INFO, logger="pcbparts_mcp.cse")
        f = make(httpx.Response(401), httpx.Response(401), logins=2)
        assert await f.client.get_kicad(part_id=7) == {"error": AUTH}
        assert f.logins == [1, 2]
        f.replies += [httpx.Response(401), files()]
        assert await f.client.get_kicad(part_id=8) == {"error": AUTH}
        assert "error" not in await f.client.get_kicad(part_id=9)
        assert f.logins == [1, 2, 1, 2]  # then one request a call, each login in turn
        assert sum("failed authentication" in m for m in caplog.messages) == 2
        assert "CSE login 2 authenticated again" in caplog.messages
        f.replies.append(files())
        await f.client.get_kicad(part_id=10)
        assert f.logins[-1] == 2


class TestOneLogin:
    async def test_quota(self, make, caplog):
        caplog.set_level(logging.INFO, logger="pcbparts_mcp.cse")
        f = make(quota(), logins=1)
        expected = QUOTA.format("2026-11-01T15:47:01Z")
        assert await f.client.get_kicad(part_id=7) == {"part_id": 7, "error": expected}
        assert await f.client.get_kicad(part_id=8) == {"part_id": 8, "error": expected}
        assert f.logins == [1]
        f.now = NOW + 1801
        f.replies.append(files())
        assert "error" not in await f.client.get_kicad(part_id=9)
        assert f.logins == [1, 1] and "moved to login" not in caplog.text

    async def test_401_sends_each_call(self, make):
        f = make(httpx.Response(401), httpx.Response(401), files(), logins=1)
        assert await f.client.get_kicad(part_id=7) == {"error": AUTH}
        assert await f.client.get_kicad(part_id=8) == {"error": AUTH}
        assert "error" not in await f.client.get_kicad(part_id=9)
        assert f.logins == [1, 1, 1]

    async def test_no_first_login(self, make, monkeypatch):
        f = make(logins=3)
        monkeypatch.setattr(cse_module, "CSE_USER", "")
        assert await f.client.get_kicad(part_id=7) == {
            "error": "CSE credentials not configured. Set CSEARCH_USER and CSEARCH_PASS in environment."}
        assert f.logins == [] and f.client.login_count() == 0


async def test_no_secrets_in_logs_or_replies(make, caplog):
    caplog.set_level(logging.DEBUG)
    echo = " ".join(part for login in LOGINS for part in login).encode("utf-8")
    f = make(text(b"bad login " + echo, 401), text(QUOTA_BODY + b" " + echo), text(b"<b>Error:</b> denied " + echo))
    reply = await f.client.get_kicad(part_id=7)
    assert reply == {"error": "CSE refused the model download for part 7: Error: denied " + " ".join(["***"] * 6)}
    assert f.logins == [1, 2, 3]
    shown = caplog.text + json.dumps(reply)
    assert not any(part.split("-")[0] in shown for login in LOGINS for part in login)


async def test_startup_logs(monkeypatch, caplog):
    ignored = "CSEARCH_USER_5 is ignored: CSEARCH_PASS_5 is missing"
    use_logins(monkeypatch, 3)
    monkeypatch.setattr(server, "CSE_LOGIN_WARNINGS", [ignored])
    monkeypatch.setattr(server, "_cse_client", None)
    with caplog.at_level(logging.INFO):
        async with Client(server.mcp):
            assert server._cse_client.login_count() == 3
    assert any(r.levelno == logging.WARNING and r.getMessage() == ignored for r in caplog.records)
    assert any(m.startswith("CSE client initialized:") and m.endswith("; 3 download login(s)") for m in caplog.messages)
    assert not any(part in caplog.text for login in LOGINS for part in login)
