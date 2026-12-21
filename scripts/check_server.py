import http.client
import json
import os
import sys

HOST = os.getenv("MCP_ALLOWED_HOSTS", "").split(",")[0].strip() or "pcbparts.dev"
PORT = int(os.getenv("HTTP_PORT") or 8080)
VERSION = "2026-07-28"
META = {"io.modelcontextprotocol/protocolVersion": VERSION, "io.modelcontextprotocol/clientCapabilities": {}}
CHECKS = (
    ("/mcp", "server/discover", {}, lambda result: result["instructions"]),
    ("/mcp", "tools/list", {}, lambda result: len(result["tools"]) >= 17),
    ("/mcp", "tools/call", {"name": "get_design_rules", "arguments": {"topic": "usb"}},
     lambda result: not result.get("isError") and result["structuredContent"]["content"]),
    ("/mcp-design", "server/discover", {}, lambda result: result["instructions"]),
    ("/mcp-design", "tools/list", {}, lambda result: len(result["tools"]) >= 7),
    ("/mcp-design", "tools/call", {"name": "component_search", "arguments": {"query": "100nF 0402", "limit": 1}},
     lambda result: not result.get("isError") and result["structuredContent"]["results"]),
)


def request(method, path, headers=None, body=None):
    connection = http.client.HTTPConnection("127.0.0.1", PORT, timeout=10)
    try:
        connection.request(method, path, body, {"Host": HOST, **(headers or {})})
        response = connection.getresponse()
        return response.status, response.read().decode("utf-8")
    finally:
        connection.close()


def message(method, params):
    headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
               "MCP-Protocol-Version": VERSION, "Mcp-Method": method}
    if "name" in params:
        headers["Mcp-Name"] = params["name"]
    return headers, json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": {**params, "_meta": META}})


def main():
    status, text = request("GET", "/health")
    if status != 200:
        return f"/health answered {status}"
    for path, method, params, passed in CHECKS:
        status, text = request("POST", path, *message(method, params))
        try:
            good = status == 200 and passed(json.loads(text)["result"])
        except (KeyError, TypeError, ValueError):
            good = False
        if not good:
            return f"{method} on {path} answered {status}: {text[:300]}"
    return None


if __name__ == "__main__":
    try:
        problem = main()
    except OSError as error:
        problem = f"no answer: {error}"
    print(problem or "Server answers on /health, /mcp and /mcp-design")
    sys.exit(1 if problem else 0)
