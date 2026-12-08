"""Bounded offloading for the runtime catalogs, and how long their jobs wait and run.

Component reads (ComponentDatabase) run up to COMPONENT_POOL's DB_WORKERS (3) at once, each worker thread on
its own read connection, with no lock held while a query runs. Single-part and BOM reads (a part's
snapshot row, jlc_get_parts, jlc_stock_history, footprint seeds) have LOOKUP_POOL's own 2 workers, so
they never queue behind searches: each takes milliseconds, a broad search can take a second. The
other catalogs (stock history, sensors, boards) keep one connection each: every operation (including
close) holds its instance's reentrant lock (@serialized), and nested board consensus and lazy
initialization use the same lock.
The process-wide pools survive repeated app lifespans in tests. Queued or cancelled requests cannot
create extra threads or connections.
"""

import asyncio
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from functools import partial, wraps
from typing import Any, Callable, NamedTuple, ParamSpec, TypeVar

from . import stats
from .config import DB_SLOW_SECONDS, DB_WORKERS

P = ParamSpec("P")
T = TypeVar("T")

COMPONENT_POOL = ThreadPoolExecutor(max_workers=DB_WORKERS, thread_name_prefix="pcbparts-components")
LOOKUP_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pcbparts-lookups")
BOARD_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pcbparts-boards")
SENSOR_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pcbparts-sensors")
RULES_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pcbparts-rules")


class PoolPressure(NamedTuple):
    waiting: int
    oldest_wait: float  # seconds, on a monotonic clock


class PoolRunning(NamedTuple):
    running: int
    longest: float  # seconds the longest-running job has run, on a monotonic clock


class DatabasePressure:
    """Per pool, the jobs waiting to START database work and the jobs running it (network waits
    aren't counted: they never go through run_db). One short lock protects updates from the event
    loop and worker threads. Ordered dictionaries make the oldest wait and the longest run O(1),
    without inspecting executor internals. For /health (database_pressure, 503 when stuck) and the
    stuck-worker exit (server._exit_if_stuck, on waiting jobs only); nothing refuses, caps or times
    out calls on it."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._lock = threading.Lock()
        self._waiting: dict[ThreadPoolExecutor, dict[object, float]] = {}
        self._running: dict[ThreadPoolExecutor, dict[object, float]] = {}  # token: when it started
        self._last_start: dict[ThreadPoolExecutor, float] = {}  # when each pool last started a job

    def now(self) -> float:
        """The clock that times waits, for timing a job's run the same way."""
        return self._clock()

    def enqueue(self, pool: ThreadPoolExecutor) -> object:
        token = object()
        with self._lock:
            self._waiting.setdefault(pool, {})[token] = self._clock()
        return token

    def started(self, pool: ThreadPoolExecutor, token: object) -> float:
        """A worker took this job: return its queue wait; it runs until discard()."""
        with self._lock:
            now = self._last_start[pool] = self._clock()
            queued = self._waiting.get(pool, {}).get(token, now)
            self._remove(self._waiting, pool, token)
            self._running.setdefault(pool, {})[token] = now
            return max(0.0, now - queued)

    def discard(self, pool: ThreadPoolExecutor, token: object) -> None:
        """A job is gone: it finished, was cancelled before starting, or couldn't be submitted."""
        with self._lock:
            self._remove(self._waiting, pool, token)
            self._remove(self._running, pool, token)

    @staticmethod
    def _remove(jobs: dict[ThreadPoolExecutor, dict[object, float]], pool: ThreadPoolExecutor, token: object) -> None:
        tokens = jobs.get(pool)
        if tokens is not None:
            tokens.pop(token, None)
            if not tokens:
                del jobs[pool]

    def snapshot(self) -> dict[ThreadPoolExecutor, PoolPressure]:
        """Pools with jobs waiting to start: how many, and the longest any has waited."""
        with self._lock:
            now = self._clock()
            return {pool: PoolPressure(len(waiting), max(0.0, now - next(iter(waiting.values()))))
                    for pool, waiting in self._waiting.items()}

    def running(self) -> dict[ThreadPoolExecutor, PoolRunning]:
        """Pools with jobs running: how many, and how long the longest has run."""
        with self._lock:
            now = self._clock()
            return {pool: PoolRunning(len(running), max(0.0, now - next(iter(running.values()))))
                    for pool, running in self._running.items()}

    def stalled_seconds(self) -> float:
        """How long the most stalled pool has had jobs waiting without starting any: since its
        last start, or since its oldest waiting job was queued if that is later. 0 with nothing
        waiting. A long queue that keeps moving (overload) stays near 0; a stuck worker doesn't."""
        with self._lock:
            now = self._clock()
            return max((max(0.0, now - max(next(iter(waiting.values())), self._last_start.get(pool, float("-inf"))))
                        for pool, waiting in self._waiting.items()), default=0.0)

    def summary(self) -> dict[str, int | float]:
        """For /health: jobs waiting to start in all pools, the longest any has waited, how long
        the most stalled pool has started none, the jobs running and the longest any has run
        (seconds)."""
        pools = self.snapshot().values()
        running = self.running().values()
        return {"waiting": sum(p.waiting for p in pools),
                "oldest_wait_seconds": round(max((p.oldest_wait for p in pools), default=0.0), 3),
                "stalled_seconds": round(self.stalled_seconds(), 3),
                "running": sum(r.running for r in running),
                "longest_running_seconds": round(max((r.longest for r in running), default=0.0), 3)}


database_pressure = DatabasePressure()


def _pool_label(pool: ThreadPoolExecutor) -> str | None:
    """A pool's stats.DB_POOLS name, read from the module's globals at call time (tests swap pools)."""
    return {id(COMPONENT_POOL): "components", id(LOOKUP_POOL): "lookups", id(BOARD_POOL): "boards",
            id(SENSOR_POOL): "sensors", id(RULES_POOL): "rules"}.get(id(pool))


async def run_db(pool: ThreadPoolExecutor, func: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    """Run synchronous catalog work off-loop, preserving request context."""
    call = partial(func, *args, **kwargs)
    pressure = database_pressure
    token = pressure.enqueue(pool)
    loop = asyncio.get_running_loop()

    def invoke():
        wait = pressure.started(pool, token)
        began = pressure.now()
        # The call's tool (copy_context carries it here) and the UTC start time, captured now, so a
        # delayed callback (or a query spanning midnight) still counts in the right hour
        tool = started_at = None
        try:
            tool, started_at = stats.current_tool.get(), stats.usage._now()
            label = _pool_label(pool)
            # UsageStats belongs to the event loop. Both component pools count as components
            # (db_waits.components predates the lookup pool)
            loop.call_soon_threadsafe(stats.count_db_wait, wait, label in ("components", "lookups"), started_at,
                                      tool, label)
        except Exception:
            pass  # measurement must not stop work, even if a cancelled caller's loop closed
        try:
            return call()
        finally:
            pressure.discard(pool, token)  # no longer running
            try:
                ran = pressure.now() - began
                if ran >= DB_SLOW_SECONDS and started_at is not None:
                    loop.call_soon_threadsafe(stats.count_db_slow, ran, tool, started_at)
            except Exception:
                pass

    try:
        future = pool.submit(copy_context().run, invoke)
    except BaseException:
        pressure.discard(pool, token)
        raise
    # Also discard cancelled jobs that never reach invoke(). A cancelled caller must not leave
    # phantom pressure behind; a running query still holds its worker (and its connection), and
    # counts as running until it returns.
    future.add_done_callback(lambda _: pressure.discard(pool, token))
    return await asyncio.wrap_future(future)


def offload(pool: ThreadPoolExecutor) -> Callable[[Callable[P, T]], Callable[P, Any]]:
    """Keep a synchronous tool's signature/docstring while making its handler async."""
    def decorate(func: Callable[P, T]) -> Callable[P, Any]:
        @wraps(func)
        async def wrapped(*args: P.args, **kwargs: P.kwargs) -> T:
            return await run_db(pool, func, *args, **kwargs)
        return wrapped
    return decorate


def serialized(func: Callable[P, T]) -> Callable[P, T]:
    """Protect the entire operation, including cursor consumption and cache updates, with the
    instance's reentrant _conn_lock: for the single-connection catalogs (history, sensors, boards).
    ComponentDatabase uses its own per-thread connections instead (db._reads)."""
    @wraps(func)
    def wrapped(self, *args, **kwargs):
        with self._conn_lock:
            return func(self, *args, **kwargs)
    return wrapped
