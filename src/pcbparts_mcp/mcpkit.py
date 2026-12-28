from __future__ import annotations

import inspect
import logging
import re
from collections.abc import Callable, Iterable
from contextvars import ContextVar
from dataclasses import dataclass, replace
from fnmatch import fnmatchcase
from typing import Any

import pydantic_core
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError as SdkToolError
from mcp.server.mcpserver.exceptions import UnexpectedToolError
from mcp.server.mcpserver.tools import Tool
from mcp.server.mcpserver.utilities.func_metadata import FuncMetadata, UntitledJsonSchema
from mcp.server.transport_security import TransportSecuritySettings
from mcp_types import CallToolResult, TextContent, ToolAnnotations
from mcp_types import Tool as ListedTool
from pydantic import ConfigDict
from pydantic import ValidationError as PydanticValidationError
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import PlainTextResponse, Response

logger = logging.getLogger(__name__)
_request: ContextVar[Any] = ContextVar("mcp_request", default=None)


class ToolError(Exception):
    pass


class ValidationError(ToolError):
    pass


class NotFoundError(ToolError):
    pass


def get_http_request() -> Any:
    request = _request.get()
    if request is None:
        raise RuntimeError("No active HTTP request found.")
    return request


@dataclass(frozen=True)
class Call:
    name: str
    arguments: dict[str, Any]
    client_info: Any = None

    def with_(self, **changes: Any) -> "Call":
        return replace(self, **changes)


class Middleware:
    async def on_call_tool(self, call: Call, call_next: Callable) -> Any:
        return await call_next(call)


_DOCSTRING_SECTION = re.compile(
    r"^(Args|Arguments|Parameters|Returns?|Raises|Yields|Notes?|Examples?|Attributes|See Also|Warning|Todo)\s*:\s*$",
    re.I)


def parse_docstring(fn: Callable[..., Any]) -> tuple[str | None, dict[str, str]]:
    doc = inspect.getdoc(fn)
    if not doc:
        return None, {}
    lines = doc.split("\n")
    head: list[str] = []
    i = 0
    while i < len(lines) and not _DOCSTRING_SECTION.match(lines[i]):
        head.append(lines[i])
        i += 1
    params: dict[str, str] = {}
    current: str | None = None
    indent = 0
    in_args = False
    for line in lines[i:]:
        section = _DOCSTRING_SECTION.match(line)
        if section:
            in_args = section.group(1).lower() in ("args", "arguments", "parameters")
            current = None
            continue
        if not in_args:
            continue
        entry = re.match(r"^\s{2,}(\*{0,2}\w+)(?:\s*\([^)]*\))?\s*:\s*(.*)$", line)
        if entry and (current is None or len(line) - len(line.lstrip()) <= indent):
            current = entry.group(1).lstrip("*")
            indent = len(line) - len(line.lstrip())
            params[current] = entry.group(2).strip()
        elif current and line.strip():
            params[current] += "\n" + line.strip()
    return "\n".join(head).strip() or None, params


class _AsSent(FuncMetadata):
    def pre_parse_json(self, data: dict[str, Any]) -> dict[str, Any]:
        return data


def make_tool(fn: Callable[..., Any], *, name: str | None = None, description: str | None = None,
              annotations: ToolAnnotations | None = None, argument_text: dict[str, str] | None = None) -> Tool:
    documented, params = parse_docstring(fn)
    tool = Tool.from_function(fn, name=name, title=annotations.title if annotations else None,
                              description=description or documented or "", annotations=annotations,
                              structured_output=True)
    base = tool.fn_metadata.arg_model
    model = type(base.__name__, (base,), {
        "__module__": base.__module__, "model_config": ConfigDict(extra="forbid", title=f"call[{tool.name}]")})
    parameters = model.model_json_schema(by_alias=True, schema_generator=UntitledJsonSchema)
    parameters.pop("title", None)
    for argument, text in {**params, **(argument_text or {})}.items():
        if argument in parameters.get("properties", {}):
            parameters["properties"][argument]["description"] = text
    old = tool.fn_metadata
    metadata = _AsSent(arg_model=model, output_schema=old.output_schema, output_model=old.output_model,
                       wrap_output=old.wrap_output)
    return tool.model_copy(update={"parameters": parameters, "fn_metadata": metadata})


class Server(MCPServer):
    def __init__(self, *, name: str, version: str, instructions: str, lifespan: Any = None,
                 on_connect: Callable[[Any], None] | None = None,
                 on_modern_client: Callable[[Any], None] | None = None):
        super().__init__(name=name, version=version, instructions=instructions, lifespan=lifespan,
                         log_level=None, subscriptions=False, middleware=[self._each_request])
        self.tools: dict[str, Tool] = {}
        self.removed_tools: dict[str, str] = {}
        self._on_connect = on_connect
        self._on_modern_client = on_modern_client
        self._call_middleware: list[Middleware] = []

    async def _each_request(self, ctx: Any, call_next: Any) -> Any:
        token = _request.set(ctx.request)
        try:
            if ctx.method == "initialize" and self._on_connect is not None:
                self._on_connect((ctx.params or {}).get("clientInfo"))
            elif ctx.method == "server/discover" and self._on_modern_client is not None:
                params = ctx.session.client_params
                if params is not None:
                    self._on_modern_client(params.client_info)
            return await call_next(ctx)
        finally:
            _request.reset(token)

    def add_middleware(self, middleware: Middleware) -> None:
        self._call_middleware.append(middleware)

    def tool(self, *, annotations: ToolAnnotations) -> Callable:
        def register(fn: Callable) -> Callable:
            self.tools[fn.__name__] = make_tool(fn, annotations=annotations)
            return fn
        return register

    async def list_tools(self) -> list[ListedTool]:
        return [ListedTool(name=tool.name, title=tool.title, description=tool.description,
                           input_schema=tool.parameters, output_schema=tool.output_schema,
                           annotations=tool.annotations) for tool in self.tools.values()]

    async def call_tool(self, name: str, arguments: dict[str, Any], context: Any = None) -> Any:
        async def run(call: Call) -> Any:
            tool = self.tools.get(call.name)
            if tool is None:
                reason = self.removed_tools.get(call.name)
                raise NotFoundError(f"Unknown tool: {call.name!r}" + (f". {reason}" if reason else ""))
            try:
                return await tool.run(call.arguments, context, convert_result=True)
            except UnexpectedToolError as error:
                raise error.__cause__ from None
            except SdkToolError as error:
                if isinstance(error.__cause__, PydanticValidationError):
                    raise ValidationError(str(error.__cause__)) from error.__cause__
                raise

        step = run
        for middleware in reversed(self._call_middleware):
            step = _bound(middleware, step)
        client = None
        if context is not None:
            params = context.request_context.session.client_params
            client = params.client_info if params is not None else None
        try:
            return await step(Call(name, arguments, client))
        except ToolError as error:
            raise SdkToolError(str(error)) from error.__cause__
        except Exception as error:
            logger.error("Tool %s failed: %s", name, type(error).__name__, exc_info=error)
            raise SdkToolError(f"Error calling tool {name!r}") from None

    def http_app(self, path: str) -> Any:
        return self.streamable_http_app(
            streamable_http_path=path, stateless_http=True,
            transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))


def _bound(middleware: Middleware, call_next: Callable) -> Callable:
    async def step(call: Call) -> Any:
        return await middleware.on_call_tool(call, call_next)
    return step


def reply(content: dict[str, Any], like: CallToolResult) -> CallToolResult:
    return like.model_copy(update={
        "content": [TextContent(type="text", text=pydantic_core.to_json(content).decode())],
        "structured_content": content})


_LOOPBACK = frozenset({"localhost", "127.0.0.1", "::1"})
_UNSPECIFIED = frozenset({"0.0.0.0", "::"})


def _bare_host(host: str) -> str:
    host = host.strip().lower()
    if host.startswith("["):
        return host[1:].split("]")[0]
    return host.rsplit(":", 1)[0] if host.count(":") == 1 else host


class HostGuard:
    def __init__(self, app: Any, allowed_hosts: Iterable[str]) -> None:
        self.app = app
        self.patterns = tuple(_LOOPBACK) + tuple(_bare_host(host) for host in allowed_hosts)

    def _allowed(self, scope: Any) -> bool:
        host = _bare_host(Headers(scope=scope).get("host", ""))
        arrived_on = (scope.get("server") or ("",))[0]
        return (any(fnmatchcase(host, pattern) for pattern in self.patterns)
                or (host == arrived_on and arrived_on not in _UNSPECIFIED))

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http" and not self._allowed(scope):
            await PlainTextResponse("Misdirected Request", status_code=421)(scope, receive, send)
            return
        await self.app(scope, receive, send)


def _same_site(origin: str, host: str) -> bool:
    return origin == host or (origin in _LOOPBACK and host in _LOOPBACK)


class SameOrigin:
    def __init__(self, app: Any, open_paths: Iterable[str]) -> None:
        self.app = app
        self.open_paths = frozenset(open_paths)

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http" and scope["path"] not in self.open_paths:
            headers = Headers(scope=scope)
            origin = headers.get("origin")
            if origin and not _same_site(_bare_host(origin.split("//")[-1]), _bare_host(headers.get("host", ""))):
                await PlainTextResponse("Forbidden Origin", status_code=403)(scope, receive, send)
                return
        await self.app(scope, receive, send)


_HEX = rb"[0-9a-fA-F]"
_SURROGATE = re.compile(
    rb"(?<!\\)((?:\\\\)*)\\u(?:([dD][89abAB]" + _HEX + rb"{2}\\u[dD][c-fC-F]" + _HEX + rb"{2})|[dD][89a-fA-F]" + _HEX
    + rb"{2})")
_SURROGATE_BODY_LIMIT = 100_000


def _without_lone_surrogates(body: bytes) -> bytes:
    if len(body) > _SURROGATE_BODY_LIMIT or (b"\\ud" not in body and b"\\uD" not in body):
        return body
    return _SURROGATE.sub(lambda found: found[0] if found[2] else found[1] + rb"\ufffd", body)


class LoneSurrogates:
    def __init__(self, app: Any, paths: Iterable[str]) -> None:
        self.app = app
        self.paths = frozenset(paths)

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or scope["method"] != "POST" or scope["path"] not in self.paths:
            await self.app(scope, receive, send)
            return
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] != "http.request":
                break
            body += message.get("body", b"")
            if not message.get("more_body"):
                message = {"type": "http.request", "body": _without_lone_surrogates(bytes(body)), "more_body": False}
                break
        pending = [message]

        async def replay():
            return pending.pop() if pending else await receive()

        await self.app(scope, replay, send)


class Cors:
    HEADERS = {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Methods": "POST, GET, DELETE, OPTIONS",
        "Access-Control-Allow-Headers": ("Content-Type, Accept, Authorization, MCP-Protocol-Version, Mcp-Method, "
                                         "Mcp-Name, Mcp-Session-Id, Last-Event-ID"),
        "Access-Control-Expose-Headers": ("Retry-After, MCP-Protocol-Version, Mcp-Session-Id, X-RateLimit-Limit, "
                                          "X-RateLimit-Remaining, X-RateLimit-Reset"),
        "Access-Control-Max-Age": "86400",
    }

    def __init__(self, app: Any, paths: Iterable[str]) -> None:
        self.app = app
        self.paths = frozenset(paths)

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or scope["path"] not in self.paths:
            await self.app(scope, receive, send)
            return
        if scope["method"] == "OPTIONS":
            await Response(status_code=204, headers=self.HEADERS)(scope, receive, send)
            return

        async def send_with_headers(message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in self.HEADERS.items():
                    headers[name] = value
            await send(message)

        await self.app(scope, receive, send_with_headers)
