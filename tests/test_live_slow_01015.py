"""0.10.15: a live lookup of one LCSC code that the daily snapshot can answer gives up on JLCPCB after
LIVE_FALLBACK_SECONDS (its wait for a JLCPCB slot included) and gives the snapshot's row with a "JLCPCB
is slow right now" note; one the snapshot can't answer waits for JLCPCB as before. On 2026-11-30 such
lookups sat for 30 s each, and others queued behind them. No network; nothing here waits for real time:
the slow lookups never finish unless released."""

import asyncio

import pytest

import pcbparts_mcp.server as server
from pcbparts_mcp.client import JLCPCBClient

from test_get_part_snapshot import counted, databases, env, found, lookups  # noqa: F401  (fixtures and helpers)

GUARD = 30  # seconds: a guard so a fallback that never fires fails the test instead of hanging CI


async def call(coro):
    return await asyncio.wait_for(coro, GUARD)


@pytest.fixture
def stalled(env, monkeypatch):
    """JLCPCB that doesn't answer until released; the fallback deadline is 0, so nothing waits."""
    monkeypatch.setattr(server, "LIVE_FALLBACK_SECONDS", 0)
    gate = asyncio.Event()
    state = {"cancelled": 0, "sent": 0}

    async def request(url, params):
        state["sent"] += 1
        try:
            await gate.wait()
        except asyncio.CancelledError:
            state["cancelled"] += 1
            raise
        return found(params["keyword"]).json()

    monkeypatch.setattr(env.client, "_request", request)
    state["gate"] = gate
    return state


async def test_get_part_gives_the_snapshot_and_frees_the_slot(env, stalled):
    reply = await call(server.jlc_get_part(lcsc="C7950", live=True))
    await asyncio.sleep(0)  # let the cancelled lookup unwind
    assert reply["live_failed"] is True and reply["live_error"] == server.LIVE_SLOW_ERROR
    assert reply["note"].startswith("JLCPCB is slow right now, so this is the daily snapshot of 2026-11-19")
    assert reply["note"].endswith("Try live again in a minute or two.")
    assert reply["lcsc"] == "C7950" and reply["stock"] == 495224
    assert stalled["cancelled"] == 1  # its JLCPCB request (or its place in line) was given up
    assert lookups("jlc_get_part") == counted(fallback=1)


async def test_get_part_without_a_snapshot_row_still_waits(env, stalled):
    task = asyncio.ensure_future(server.jlc_get_part(lcsc="C123456", live=True))
    for _ in range(5):
        await asyncio.sleep(0)
    assert not task.done()
    stalled["gate"].set()
    reply = await task
    assert "live_failed" not in reply and stalled["cancelled"] == 0


async def test_stock_check_gives_the_snapshot(env, stalled):
    reply = await call(server.jlc_stock_check(query="C7950", min_stock=0))
    await asyncio.sleep(0)
    assert reply["live_failed"] is True and reply["live_error"] == server.LIVE_SLOW_ERROR
    assert reply["results"][0]["lcsc"] == "C7950" and reply["note"].startswith("JLCPCB is slow right now")
    assert stalled["cancelled"] == 1 and lookups("jlc_stock_check") == counted(fallback=1)


async def test_a_text_search_isnt_cut_short(env, stalled):
    task = asyncio.ensure_future(server.jlc_stock_check(query="LM358 op amp"))
    for _ in range(5):
        await asyncio.sleep(0)
    assert not task.done()
    stalled["gate"].set()
    assert "live_failed" not in await task


async def test_a_quick_answer_is_live(env, monkeypatch):
    monkeypatch.setattr(server, "LIVE_FALLBACK_SECONDS", 30)
    env.answer(lambda body: found("C7950"))
    reply = await server.jlc_get_part(lcsc="C7950", live=True)
    assert "live_failed" not in reply and reply["stock"] == 7


async def test_a_cancelled_call_cancels_its_lookup(env, stalled, monkeypatch):
    monkeypatch.setattr(server, "LIVE_FALLBACK_SECONDS", 30)
    task = asyncio.ensure_future(server.jlc_get_part(lcsc="C7950", live=True))
    for _ in range(5):
        await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(0)
    assert stalled["cancelled"] == 1


async def test_a_part_that_left_the_snapshot_waits_for_jlcpcb(env, stalled):
    """Live is the only source of a gone part's stock: its kept row (stock null) isn't a fallback here."""
    task = asyncio.ensure_future(server.jlc_get_part(lcsc="C2040", live=True))
    for _ in range(5):
        await asyncio.sleep(0)
    assert not task.done()
    stalled["gate"].set()
    reply = await call(task)
    assert "live_failed" not in reply and reply["stock"] == 7


async def test_jlcpcbs_answer_ends_the_deadline():
    """Fable review: the deadline covered LCSC's specs and EasyEDA's footprint after JLCPCB answered,
    and a live answer already in hand was thrown away as "JLCPCB is slow"."""
    gate, answered = asyncio.Event(), asyncio.Event()

    async def lookup():
        answered.set()  # JLCPCB answered; EasyEDA is still being asked
        await gate.wait()
        return "live"

    task = asyncio.ensure_future(lookup())
    assert await call(server._live_within(task, answered)) is True and not task.done()
    gate.set()
    assert await task == "live"


async def test_no_answer_by_the_deadline(monkeypatch):
    monkeypatch.setattr(server, "LIVE_FALLBACK_SECONDS", 0)
    task = asyncio.ensure_future(asyncio.Event().wait())
    assert await server._live_within(task, asyncio.Event()) is False
    task.cancel()


async def test_a_caller_leaving_during_the_snapshot_read_cancels_its_lookup(env, stalled, monkeypatch):
    reading = asyncio.Event()

    async def slow_read(code, live_error=None, gone=None):
        reading.set()
        await asyncio.Event().wait()  # the database queue is long

    monkeypatch.setattr(server, "_part_from_database", slow_read)
    task = asyncio.ensure_future(server.jlc_get_part(lcsc="C7950", live=True))
    await call(reading.wait())
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(0)
    assert stalled["cancelled"] == 1


async def test_a_cached_live_part_isnt_replaced_by_the_snapshot(env, monkeypatch):
    """Opus review: a part cached from a live lookup an hour ago, its footprint unknown then, waited for
    EasyEDA's re-check inside the deadline and came back as "JLCPCB is slow" with JLCPCB never asked."""
    import time as clock
    monkeypatch.setattr(server, "LIVE_FALLBACK_SECONDS", 0)  # no time at all: only "answered" keeps it live
    cached = {**env.client._transform_part(found("C7950").json()["data"]["componentPageInfo"]["list"][0], slim=False),
              "has_easyeda_footprint": None, "easyeda_symbol_uuid": None, "easyeda_footprint_uuid": None}
    env.client._part_cache["C7950"] = (clock.time(), cached)
    gate = asyncio.Event()

    async def slow_easyeda(code):
        await gate.wait()
        return {"has_easyeda_footprint": True, "easyeda_symbol_uuid": "a" * 32, "easyeda_footprint_uuid": "b" * 32}

    monkeypatch.setattr(env.client, "check_easyeda_footprint", slow_easyeda)
    fallbacks = []

    async def snapshot(code, live_error=None, gone=None):  # answers at once: no database thread to wait on
        fallbacks.append(code)
        return {"lcsc": code, "stock": 1, "live_failed": True}

    monkeypatch.setattr(server, "_part_from_database", snapshot)
    task = asyncio.ensure_future(server.jlc_get_part(lcsc="C7950", live=True))
    for _ in range(5):
        await asyncio.sleep(0)
    assert not fallbacks and not task.done()  # waiting for EasyEDA, not falling back
    gate.set()
    reply = await call(task)
    assert "live_failed" not in reply and reply["stock"] == 7 and reply["has_easyeda_footprint"] is True


async def test_a_failed_snapshot_read_waits_for_jlcpcb(env, stalled, monkeypatch):
    """A database error isn't JLCPCB's: it was reported as "JLCPCB's reply couldn't be read" and the
    live lookup was left running with its answer thrown away."""
    async def broken(code, live_error=None, gone=None):
        raise ValueError("a malformed row")

    monkeypatch.setattr(server, "_part_from_database", broken)
    task = asyncio.ensure_future(server.jlc_get_part(lcsc="C7950", live=True))
    for _ in range(5):
        await asyncio.sleep(0)
    assert not task.done()
    stalled["gate"].set()
    reply = await call(task)
    assert "error" not in reply and "live_failed" not in reply and stalled["cancelled"] == 0


async def test_an_answer_during_the_snapshot_read_wins(env, stalled, monkeypatch):
    real = server._part_from_database

    async def read_while_jlcpcb_answers(code, live_error=None, gone=None):
        stalled["gate"].set()
        for _ in range(10):
            await asyncio.sleep(0)  # the live lookup finishes meanwhile
        return await real(code, live_error=live_error, gone=gone)

    monkeypatch.setattr(server, "_part_from_database", read_while_jlcpcb_answers)
    reply = await call(server.jlc_get_part(lcsc="C7950", live=True))
    assert "live_failed" not in reply and reply["stock"] == 7 and lookups("jlc_get_part") == counted(live=1)



async def test_jlcpcb_answering_during_the_snapshot_read_keeps_the_live_answer(env, stalled, monkeypatch):
    """Final review: JLCPCB answered while the snapshot was read, EasyEDA still running, and the live
    answer was thrown away (the task wasn't done yet)."""
    easyeda = asyncio.Event()

    async def slow_easyeda(code):
        await easyeda.wait()
        return {"has_easyeda_footprint": True, "easyeda_symbol_uuid": "a" * 32, "easyeda_footprint_uuid": "b" * 32}

    monkeypatch.setattr(env.client, "check_easyeda_footprint", slow_easyeda)

    async def read_while_jlcpcb_answers(code, live_error=None, gone=None):
        stalled["gate"].set()  # JLCPCB answers; EasyEDA hasn't yet
        for _ in range(10):
            await asyncio.sleep(0)
        # no database thread: the fallback decides while EasyEDA is still held
        return {"lcsc": code, "stock": 1, "live_failed": True}

    monkeypatch.setattr(server, "_part_from_database", read_while_jlcpcb_answers)
    task = asyncio.ensure_future(server.jlc_get_part(lcsc="C7950", live=True))
    for _ in range(30):
        await asyncio.sleep(0)
    easyeda.set()
    reply = await call(task)
    assert "live_failed" not in reply and reply["stock"] == 7 and stalled["cancelled"] == 0
