"""Compare two local servers over HTTP before a dependency bump: replies, errors, headers and usage counts.

Start both with STATS_TOKEN=compare, no distributor credentials and an empty USAGE_STATS_PATH, then:

    uv run python scripts/compare_servers.py OLD_PORT NEW_PORT --approve "/mcp missing argument" "GET /mcp"

It exits 1 on any difference that isn't approved, and on a wrong answer from the new server. No case
makes the server call an outside service.
"""

import argparse
import http.client
import json
import sys

HOST = "pcbparts.dev"
BASE = {"Host": HOST, "Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
LEGACY = {**BASE, "MCP-Protocol-Version": "2025-06-18"}
MODERN = {**BASE, "MCP-Protocol-Version": "2026-07-28"}
META = {"io.modelcontextprotocol/protocolVersion": "2026-07-28", "io.modelcontextprotocol/clientCapabilities": {},
        "io.modelcontextprotocol/clientInfo": {"name": "compare-modern", "version": "1"}}
STATS = {"Host": HOST, "Authorization": "Bearer compare"}
FOREIGN = {"Origin": "https://other.example"}
LOCAL = {"Origin": "http://localhost:3000"}
OPEN_PATHS = ("/mcp", "/mcp-design", "/health")


def send(port, method, path, headers, body=None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    try:
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        text = response.read().decode("utf-8")
    except TimeoutError:
        return "timeout", {}, None
    finally:
        connection.close()
    if "data: " in text:
        text = text.split("data: ", 1)[1].split("\n\n")[0]
    try:
        value = json.loads(text)
    except ValueError:
        value = text[:200]
    return response.status, {name.lower(): item for name, item in response.getheaders()}, value


def rpc(method, params=None):
    return json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, **({} if params is None else {"params": params})})


def call(name, arguments):
    return rpc("tools/call", {"name": name, "arguments": arguments})


def initialize(version):
    return rpc("initialize", {"protocolVersion": version, "capabilities": {},
                              "clientInfo": {"name": "compare", "version": "1"}})


def modern(method, params=None):
    headers = {**MODERN, "Mcp-Method": method, **({"Mcp-Name": params["name"]} if params and "name" in params else {})}
    return headers, rpc(method, {**(params or {}), "_meta": META})


def modern_call(name, arguments):
    return modern("tools/call", {"name": name, "arguments": arguments})


REPLIES = {
    "/mcp": {
        "tools/list": rpc("tools/list"),
        "design rules": call("get_design_rules", {"topic": "usb"}),
        "boards": call("board_search", {"query": "esp32"}),
        "sensors": call("sensor_recommend", {"measure": "temperature"}),
        "search help": call("jlc_search_help", {}),
        "search": call("jlc_search", {"query": "100nF 0402", "limit": 3}),
        "search part number": call("jlc_search", {"query": "STM32F103", "limit": 2}),
        "filters as text": call("jlc_search", {"query": "mosfet", "limit": 2,
                                               "spec_filters": '[{"name":"Vds","op":">","value":"30V"}]'}),
        "list as text": call("part_lifecycle", {"parts": "[1]"}),
        "number as text": call("jlc_search", {"query": "ldo", "limit": "2"}),
        "argument alias": call("jlc_search", {"category": "resistors", "query": "10k", "limit": 1}),
        "no arguments": rpc("tools/call", {"name": "get_design_rules"}),
        "unknown argument": call("jlc_search", {"bogus_arg": 1}),
        "misspelt argument": call("jlc_search", {"querry": "x"}),
        "missing argument": call("board_get", {}),
        "wrong type": call("jlc_search", {"limit": "abc"}),
        "wrong choice": call("jlc_stock_check", {"sort_by": 5}),
        "unknown tool": call("nope", {}),
        "lone surrogate": '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"jlc_search",'
                          '"arguments":{"query":"abc\\ud800"}}}',
        "ping": rpc("ping"), "resources": rpc("resources/list"), "prompts": rpc("prompts/list"),
        "unknown method": rpc("nope/nope"), "set log level": rpc("logging/setLevel", {"level": "info"}),
        "discover without header": rpc("server/discover"),
        "not JSON": "{", "batch": f"[{rpc('ping')}]", "empty object": "{}",
        "null id": '{"jsonrpc":"2.0","id":null,"method":"ping"}',
        "fractional id": '{"jsonrpc":"2.0","id":1.5,"method":"ping"}',
        "byte-order mark": b"\xef\xbb\xbf" + rpc("ping").encode("utf-8"),
        "initialized": json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
        **{f"initialize {version}": initialize(version)
           for version in ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")},
    },
    "/mcp-design": {
        "tools/list": rpc("tools/list"),
        "search": call("component_search", {"query": "BME280", "limit": 2}),
        "details": call("component_details", {"lcsc": "C8287"}),
        "list": call("component_list", {"parts": ["C8287", "C5947"]}),
        "design rules": call("get_design_rules", {"topic": "usb"}),
        "original name": call("jlc_search", {"query": "x"}),
        "unknown argument": call("component_search", {"bogus": 1}),
        "missing argument": call("board_get", {}),
        "wrong type": call("component_search", {"limit": "abc"}),
        "initialize": initialize("2025-06-18"),
    },
}

HTTP = {
    "GET /mcp": ("GET", "/mcp", LEGACY, None, 405),
    "GET /mcp-design": ("GET", "/mcp-design", LEGACY, None, 405),
    "DELETE /mcp": ("DELETE", "/mcp", LEGACY, None, 405),
    "preflight /mcp": ("OPTIONS", "/mcp", {**BASE, **FOREIGN}, None, 204),
    "preflight /mcp-design": ("OPTIONS", "/mcp-design", {**BASE, **FOREIGN}, None, 204),
    "foreign Origin /mcp": ("POST", "/mcp", {**LEGACY, **FOREIGN}, rpc("ping"), 200),
    "foreign Origin /mcp-design": ("POST", "/mcp-design", {**LEGACY, **FOREIGN}, rpc("ping"), 200),
    "foreign Origin /health": ("GET", "/health", {"Host": HOST, **FOREIGN}, None, 200),
    "wrong Host /mcp": ("POST", "/mcp", {**LEGACY, "Host": "other.example"}, rpc("ping"), 421),
    "wrong Host /health": ("GET", "/health", {"Host": "other.example"}, None, 421),
    "localhost /health": ("GET", "/health", {"Host": "localhost:8080"}, None, 200),
    "stats without token": ("GET", "/mcp/stats", {"Host": HOST}, None, 401),
    "stats, own Origin": ("GET", "/mcp/stats", {**STATS, "Origin": f"https://{HOST}"}, None, 200),
    "stats, foreign Origin": ("GET", "/mcp/stats", {**STATS, **FOREIGN}, None, 403),
    "stats, localhost Origin": ("GET", "/mcp/stats", {**STATS, **LOCAL}, None, 403),
    "stats, localhost Origin and Host": ("GET", "/mcp/stats", {**STATS, **LOCAL, "Host": "localhost:8080"}, None, 200),
    "stats, null Origin": ("GET", "/mcp/stats", {**STATS, "Origin": "null"}, None, 403),
    "catalog, foreign Origin": ("GET", "/mcp/catalog/search?q=ldo", {"Host": HOST, **FOREIGN}, None, 403),
    "catalog, own Origin": ("GET", "/mcp/catalog/search?q=ldo", {"Host": HOST, "Origin": f"https://{HOST}"}, None, 200),
    "2 MB body": ("POST", "/mcp", LEGACY, "x" * 2_000_000, 413),
    "Accept json only": ("POST", "/mcp", {**LEGACY, "Accept": "application/json"}, rpc("ping"), 406),
    "Accept anything": ("POST", "/mcp", {**LEGACY, "Accept": "*/*"}, rpc("ping"), 200),
    "text/plain body": ("POST", "/mcp", {**LEGACY, "Content-Type": "text/plain"}, rpc("ping"), 400),
    "trailing slash": ("POST", "/mcp/", LEGACY, rpc("ping"), 307),
    "no version header": ("POST", "/mcp", BASE, rpc("ping"), 200),
    "initialize, 2026 header": ("POST", "/mcp", MODERN, initialize("2025-06-18"), 400),
}

REVISION_2026 = {
    "discover": ("/mcp?codemode=false", *modern("server/discover"), 200, "instructions"),
    "discover, design": ("/mcp-design", *modern("server/discover"), 200, "instructions"),
    "tools/list": ("/mcp", *modern("tools/list"), 200, "tools"),
    "tools/list, design": ("/mcp-design", *modern("tools/list"), 200, "tools"),
    "call": ("/mcp", *modern_call("get_design_rules", {"topic": "usb"}), 200, "structuredContent"),
    "call, design": ("/mcp-design", *modern_call("component_search", {"query": "BME280", "limit": 1}), 200,
                     "structuredContent"),
    "lone surrogate": ("/mcp", *modern_call("jlc_search", {"query": "abc\ud800"}), 200, "structuredContent"),
    "unknown argument": ("/mcp", *modern_call("jlc_search", {"bogus": 1}), 200, "isError"),
    "unknown tool": ("/mcp", *modern_call("nope", {}), 200, "isError"),
    "listen": ("/mcp", *modern("subscriptions/listen", {"notifications": {"toolsListChanged": True}}), 404, None),
    "no Mcp-Method": ("/mcp", MODERN, modern("server/discover")[1], 400, None),
    "no _meta": ("/mcp", modern("server/discover")[0], rpc("server/discover"), 400, None),
    "initialized": ("/mcp", {**MODERN, "Mcp-Method": "notifications/initialized"},
                    REPLIES["/mcp"]["initialized"], 202, None),
}


def text_of(value):
    try:
        return value["result"]["content"][0]["text"]
    except (KeyError, IndexError, TypeError):
        return json.dumps(value, sort_keys=True)


def usage(port):
    today = send(port, "GET", "/mcp/stats?days=1", STATS)[2]["days"][0]
    tools = {tool: {key: count for key, count in row.items() if count and not key.endswith("ms")}
             for tool, row in today["tools"].items()}
    return {"tools": tools, **{key: today[key] for key in ("apps", "reasons", "bad_request_reasons", "server_calls")}}


def main():
    parser = argparse.ArgumentParser(description="Compare two local servers over HTTP.")
    parser.add_argument("old", type=int)
    parser.add_argument("new", type=int)
    parser.add_argument("--approve", nargs="*", default=[], help="names of the cases that may differ")
    options = parser.parse_args()
    differing, wrong = set(), []

    def compare(name, old, new):
        if old != new:
            differing.add(name)
            print(f"{'approved' if name in options.approve else 'DIFFERS '}  {name}\n    old {text_of(old)[:300]!r}"
                  f"\n    new {text_of(new)[:300]!r}")

    def require(name, good, detail):
        if not good:
            wrong.append(name)
            print(f"WRONG     {name}: {detail}")

    for path, cases in REPLIES.items():
        for name, body in cases.items():
            old, new = (send(port, "POST", path, LEGACY, body) for port in (options.old, options.new))
            compare(f"{path} {name}", [old[0], old[2]] if old[0] != new[0] else old[2],
                    [new[0], new[2]] if old[0] != new[0] else new[2])
    old_usage, new_usage = usage(options.old), usage(options.new)
    for key in old_usage:
        compare(f"usage {key}", old_usage[key], new_usage[key])
    for name, (method, path, headers, body, status) in HTTP.items():
        old, new = (send(port, method, path, headers, body) for port in (options.old, options.new))
        compare(name, old[0], new[0])
        cors = new[1].get("access-control-allow-origin")
        require(name, new[0] == status and cors == ("*" if path in OPEN_PATHS else None), f"{new[0]}, CORS {cors}")
    for name, (path, headers, body, status, field) in REVISION_2026.items():
        new = send(options.new, "POST", path, headers, body)
        result = new[2].get("result", {}) if isinstance(new[2], dict) else {}
        complete = field is None or (result.get(field) and result.get("resultType") == "complete" and "_meta" in result)
        require(f"2026-07-28 {name}", new[0] == status and complete, f"{new[0]} {text_of(new[2])[:200]}")

    unexpected = differing - set(options.approve)
    unused = set(options.approve) - differing
    cases = sum(map(len, REPLIES.values())) + len(old_usage) + len(HTTP) + len(REVISION_2026)
    print(f"\n{cases} cases: {len(differing)} differ, {len(unexpected)} of them not approved, {len(wrong)} wrong")
    if unused:
        print("approved but identical:", ", ".join(sorted(unused)))
    return 1 if unexpected or wrong else 0


if __name__ == "__main__":
    sys.exit(main())
