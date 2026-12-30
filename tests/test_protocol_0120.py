"""0.12.0: the server on the official MCP SDK, through the real app (create_app): the 2026-07-28
protocol era on both endpoints, CORS, the Host guard, calls cancelled by a leaving client, apps counted
from clients that never send initialize, lone surrogates, refused subscriptions and the deploy check.
No network."""

import asyncio
import importlib.util
import json
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from mcp_types import ToolAnnotations
from starlette.testclient import TestClient

from pcbparts_mcp import mcpkit, server, stats

HOST = "pcbparts.dev"
EVIL = {"Origin": "https://evil.example"}
JSON_HEADERS = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
META_2026 = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
             "io.modelcontextprotocol/clientCapabilities": {},
             "io.modelcontextprotocol/clientInfo": {"name": "scratch-modern", "version": "1"}}
INITIALIZE = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
              "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                         "clientInfo": {"name": "scratch-legacy", "version": "1"}}}


def request_2026(method, params=None, app="scratch-modern", address="203.0.113.5"):
    meta = {**META_2026, "io.modelcontextprotocol/clientInfo": {"name": app, "version": "1"}}
    headers = {**JSON_HEADERS, "MCP-Protocol-Version": "2026-07-28", "Mcp-Method": method,
               "X-Forwarded-For": address}
    if params and "name" in params:
        headers["Mcp-Name"] = params["name"]
    return {"jsonrpc": "2.0", "id": 1, "method": method, "params": {**(params or {}), "_meta": meta}}, headers


def legacy(method, params=None, address="203.0.113.5"):
    headers = {**JSON_HEADERS, "MCP-Protocol-Version": "2025-06-18", "X-Forwarded-For": address}
    return {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}, headers


def message(response):
    if response.headers["content-type"].startswith("text/event-stream"):
        data = [line[5:].strip() for line in response.text.splitlines() if line.startswith("data:")]
        return json.loads(data[-1])
    return response.json()


def web(base_url=f"http://{HOST}"):
    return TestClient(server.create_app(), base_url=base_url)


def today():
    return stats.usage.summary()["days"][0]


@pytest.fixture(autouse=True)
def _fresh_recent_clients(monkeypatch):
    monkeypatch.setattr(server, "_recent_clients", server.RecentClients())


@asynccontextmanager
async def no_startup(app):
    yield {}


def replace_tool(monkeypatch, name, handler):
    monkeypatch.setattr(server.mcp._lowlevel_server, "lifespan", no_startup)
    monkeypatch.setitem(server.mcp.tools, name, mcpkit.make_tool(handler, annotations=ToolAnnotations(title=name)))


@pytest.mark.parametrize("path", ["/mcp", "/mcp-design"])
def test_2026_requests_on_both_endpoints(path):
    with web() as client:
        body, headers = request_2026("server/discover")
        discover = client.post(path, json=body, headers=headers)
        assert discover.status_code == 200
        assert "2026-07-28" in message(discover)["result"]["supportedVersions"]
        assert message(discover)["result"]["instructions"]
        body, headers = request_2026("tools/call", {"name": "get_design_rules", "arguments": {"topic": "usb"}})
        call = client.post(path, json=body, headers=headers)
        assert call.status_code == 200
        result = message(call)["result"]
        assert result["isError"] is False and result["structuredContent"]["content"]
    assert today()["apps"] == {"scratch-modern": 1}


@pytest.mark.parametrize("path", ["/mcp", "/mcp-design"])
def test_cors_on_the_open_paths(path):
    with web() as client:
        preflight = client.options(path, headers={**EVIL, "Access-Control-Request-Method": "POST",
                                                  "Access-Control-Request-Headers": "content-type, mcp-protocol-version"})
        assert preflight.status_code == 204
        assert {name: preflight.headers[name] for name in mcpkit.Cors.HEADERS} == mcpkit.Cors.HEADERS
        body, headers = request_2026("server/discover")
        answered = client.post(path, json=body, headers={**headers, **EVIL})
        assert answered.status_code == 200 and answered.headers["access-control-allow-origin"] == "*"
        too_big = client.post(path, content=b"x" * 2_000_000, headers={**JSON_HEADERS, **EVIL})
        assert too_big.status_code == 413 and too_big.headers["access-control-allow-origin"] == "*"


def test_cors_on_health_and_a_refusal(monkeypatch):
    monkeypatch.setattr(server, "RATE_LIMIT_REQUESTS", 1)
    with web() as client:
        assert client.options("/health", headers=EVIL).status_code == 204
        health = client.get("/health", headers=EVIL)
        assert health.status_code == 200 and health.headers["access-control-allow-origin"] == "*"
        body, headers = request_2026("server/discover")
        assert client.post("/mcp", json=body, headers={**headers, **EVIL}).status_code == 200
        refused = client.post("/mcp", json=body, headers={**headers, **EVIL})
        assert refused.status_code == 429 and refused.json()["retry_after"] >= 1
        assert refused.headers["access-control-allow-origin"] == "*"
        assert "Retry-After" in refused.headers["access-control-expose-headers"]


def test_the_catalog_file_leads_to_a_server_card_for_this_server():
    catalog = json.loads((Path(__file__).parents[1] / "landing/.well-known/ai-catalog.json").read_text(encoding="utf-8"))
    entry, = catalog["entries"]
    assert entry["url"].startswith(f"https://{HOST}/")
    with web() as client:
        answer = client.get(entry["url"].removeprefix(f"https://{HOST}"), headers=EVIL)
        assert answer.status_code == 200 and answer.headers["access-control-allow-origin"] == "*"
        assert answer.headers["content-type"] == entry["type"]
        card = answer.json()
        assert card["version"] == server.__version__ and len(card["description"]) <= 100
        remote, = card["remotes"]
        assert remote["url"] == f"https://{HOST}/mcp" and "2026-07-28" in remote["supportedProtocolVersions"]
    with web("http://localhost:8080") as client:
        assert client.get("/mcp/server-card").json()["remotes"][0]["url"] == "http://localhost:8080/mcp"


def test_stats_and_catalog_refuse_a_foreign_origin(stats_headers):
    with web() as client:
        own = client.get("/mcp/stats", headers={**stats_headers, "Origin": f"https://{HOST}"})
        assert own.status_code == 200 and "access-control-allow-origin" not in own.headers
        for path, headers in (("/mcp/stats", stats_headers), ("/mcp/catalog/search?q=ldo", {})):
            refused = client.get(path, headers={**headers, **EVIL})
            assert refused.status_code == 403, path
            assert "access-control-allow-origin" not in refused.headers
            assert client.options(path, headers=EVIL).status_code == 403


def test_host_guard(monkeypatch):
    monkeypatch.setattr(server, "ALLOWED_HOSTS", [HOST, "*.example.test"])
    client = web()
    wrong = client.post("/mcp", json=INITIALIZE, headers={**JSON_HEADERS, "Host": "evil.example"})
    assert wrong.status_code == 421
    assert client.get("/health", headers={"Host": "evil.example"}).status_code == 421
    for host in (HOST, f"{HOST}:8080", "sub.example.test", "localhost:8080"):
        assert client.get("/health", headers={"Host": host}).status_code == 200, host
    lan = web("http://192.168.1.50:8080")
    assert lan.get("/health").status_code == 200
    assert lan.get("/health", headers={"Host": "192.168.1.51:8080"}).status_code == 421


async def asgi_post(app, path, body, headers, leave):
    sent = False

    async def receive():
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": json.dumps(body).encode(), "more_body": False}
        await leave.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        pass

    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST", "scheme": "http",
             "path": path, "raw_path": path.encode(), "root_path": "", "query_string": b"",
             "headers": [(b"host", HOST.encode()), *((k.lower().encode(), v.encode()) for k, v in headers.items())],
             "client": ("203.0.113.5", 5000), "server": (HOST, 80)}
    await app(scope, receive, send)


async def leaves_during(tool, arguments, entered):
    left = asyncio.Event()
    app = server.create_app()
    body, headers = request_2026("tools/call", {"name": tool, "arguments": arguments})
    async with app.router.lifespan_context(app):
        request = asyncio.create_task(asgi_post(app, "/mcp", body, headers, left))
        await asyncio.wait_for(entered.wait(), 20)
        left.set()
        await asyncio.wait_for(request, 20)
    return today()["tools"][tool]


async def test_a_call_cancelled_while_the_tool_runs_counts_once(monkeypatch):
    entered = asyncio.Event()

    async def board_get(slug: str) -> dict:
        entered.set()
        await asyncio.Event().wait()
        return {}

    replace_tool(monkeypatch, "board_get", board_get)
    counts = await leaves_during("board_get", {"slug": "x"}, entered)
    assert {key: value for key, value in counts.items() if value and not key.endswith("ms")} == {
        "calls": 1, "client_left": 1}


def test_two_2026_apps_behind_one_address_are_both_counted(monkeypatch):
    async def board_get(slug: str) -> dict:
        return {}

    replace_tool(monkeypatch, "board_get", board_get)
    with web() as client:
        old_body, old_headers = legacy("initialize", INITIALIZE["params"])
        assert client.post("/mcp", json=old_body, headers=old_headers).status_code == 200
        assert server._apps_by_address.app_for("203.0.113.5") == "scratch-legacy"
        for app in ("modern-one", "modern-two", "modern-one"):
            body, headers = request_2026("tools/call", {"name": "board_get", "arguments": {"slug": "x"}}, app=app)
            assert client.post("/mcp", json=body, headers=headers).status_code == 200
    assert today()["apps"] == {"scratch-legacy": 1, "modern-one": 1, "modern-two": 1}
    assert server._apps_by_address.app_for("203.0.113.5") == "scratch-legacy"


@pytest.mark.parametrize("era", ["legacy", "2026"])
def test_a_lone_surrogate_in_a_body_still_works(era, monkeypatch):
    received = []

    async def board_get(slug: str) -> dict:
        received.append(slug)
        return {}

    replace_tool(monkeypatch, "board_get", board_get)
    with web() as client:
        for escaped in ("abc\\ud800", "abc\\ud83d\\ude00", "abc\\\\ud800"):
            params = {"name": "board_get", "arguments": {"slug": "SLUG"}}
            body, headers = request_2026("tools/call", params) if era == "2026" else legacy("tools/call", params)
            raw = json.dumps(body).replace("SLUG", escaped)
            reply = client.post("/mcp", content=raw.encode("ascii"), headers=headers)
            assert reply.status_code == 200 and message(reply)["result"]["isError"] is False, escaped
    assert received == ["abc\ufffd", "abc\U0001F600", "abc\\ud800"]


def test_subscriptions_are_refused():
    with web() as client:
        body, headers = request_2026("subscriptions/listen", {"notifications": {"toolsListChanged": True}})
        reply = message(client.post("/mcp", json=body, headers=headers))
        assert reply["error"]["code"] == -32601


def _check_server():
    spec = importlib.util.spec_from_file_location(
        "check_server_under_test", Path(__file__).parents[1] / "scripts" / "check_server.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_the_deploy_check_finds_no_problem(monkeypatch):
    check = _check_server()
    with web() as client:
        def request(method, path, headers=None, body=None):
            reply = client.request(method, path, headers=headers, content=body)
            return reply.status_code, reply.text

        monkeypatch.setattr(check, "request", request)
        assert check.main() is None


def test_the_deploy_check_reports_a_failing_tool_call(monkeypatch):
    check = _check_server()

    async def get_design_rules(topic: str = "") -> dict:
        raise RuntimeError("broken")

    replace_tool(monkeypatch, "get_design_rules", get_design_rules)
    with web() as client:
        def request(method, path, headers=None, body=None):
            reply = client.request(method, path, headers=headers, content=body)
            return reply.status_code, reply.text

        monkeypatch.setattr(check, "request", request)
        problem = check.main()
    assert problem is not None and problem.startswith("tools/call on /mcp answered")


@pytest.mark.parametrize("tool", ["cse_search", "cse_get_kicad"])
def test_a_removed_tool_says_why_and_what_to_use(tool):
    with web() as client:
        body, headers = request_2026("tools/list")
        assert tool not in {listed["name"] for listed in message(client.post("/mcp", json=body, headers=headers))["result"]["tools"]}
        for build in (request_2026, legacy):
            body, headers = build("tools/call", {"name": tool, "arguments": {"query": "LM358P"}})
            reply = json.dumps(message(client.post("/mcp", json=body, headers=headers)))
            assert "It was removed" in reply and "datasheet_pdf" in reply and "componentsearchengine.com/library/kicad" in reply
