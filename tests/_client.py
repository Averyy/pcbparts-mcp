import asyncio
from typing import Any

import mcp

from pcbparts_mcp.mcpkit import ToolError


class Result:
    def __init__(self, result: Any):
        self.content = result.content
        self.structured_content = self.data = result.structured_content
        self.is_error = result.is_error


class Client:
    def __init__(self, server: Any, mode: str = "legacy", client_info: Any = None):
        self._client = mcp.Client(server, mode=mode, **({"client_info": client_info} if client_info else {}))

    async def _hold(self, ready: asyncio.Future) -> None:
        try:
            async with self._client:
                ready.set_result(None)
                await self._closing.wait()
        except BaseException as error:
            if ready.done():
                raise
            ready.set_exception(error)

    async def __aenter__(self) -> "Client":
        self._closing = asyncio.Event()
        ready = asyncio.get_running_loop().create_future()
        self._task = asyncio.create_task(self._hold(ready))
        await ready
        return self

    async def __aexit__(self, *error: Any) -> None:
        self._closing.set()
        await self._task

    @property
    def server_info(self) -> Any:
        return self._client.server_info

    @property
    def instructions(self) -> str | None:
        return self._client.instructions

    async def list_tools(self) -> list[Any]:
        return (await self._client.list_tools()).tools

    async def call_tool(self, name: str, arguments: dict[str, Any] | None = None, raise_on_error: bool = True) -> Result:
        result = await self._client.call_tool(name, arguments or {})
        if result.is_error and raise_on_error:
            raise ToolError(result.content[0].text)
        return Result(result)
