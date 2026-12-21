"""Requests that outlive the call that started them: a tool call cancelled because its client left
doesn't cancel a request that already counts against a shared limit, and its answer is kept."""

import asyncio
from collections.abc import Coroutine
from typing import Any


def _consume_exception(task: asyncio.Task) -> None:
    if not task.cancelled():
        task.exception()


class Shielded:
    def __init__(self) -> None:
        self._tasks: set[asyncio.Task] = set()

    async def run[T](self, coro: Coroutine[Any, Any, T]) -> T:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        task.add_done_callback(_consume_exception)
        return await asyncio.shield(task)

    async def close(self) -> None:
        while self._tasks:
            tasks = list(self._tasks)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            self._tasks.difference_update(tasks)
