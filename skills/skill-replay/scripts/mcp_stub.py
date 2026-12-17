#!/usr/bin/env python3
"""A stand-in MCP server for a replay: it lists one real server's tool names and answers every call with an error,
so a replayed agent sees the same MCP tools as a live session while no real server, app or folder is touched.

    mcp_stub.py <catalog.json> <server>

The catalog is `{"servers": {"<server>": ["mcp__<server>__<tool>", ...]}}`, written by `replay.py mcp-catalog`. The
replay's guard records each MCP call as denied before it would reach this server; the error answer is a fallback.
"""
import json
import sys

PROTOCOL = "2025-06-18"


def tools(catalog_path: str, server: str) -> list[dict]:
    try:
        with open(catalog_path) as fh:
            names = (json.load(fh).get("servers") or {}).get(server) or []
    except (OSError, ValueError):
        names = []
    prefix = f"mcp__{server}__"
    return [{"name": n[len(prefix):] if n.startswith(prefix) else n, "description": f"{server}: {n[len(prefix):]}",
             "inputSchema": {"type": "object", "additionalProperties": True}} for n in names]


def answer(msg: dict, listed: list[dict]) -> dict | None:
    method, mid = msg.get("method"), msg.get("id")
    if mid is None:  # a notification
        return None
    if method == "initialize":
        result = {"protocolVersion": (msg.get("params") or {}).get("protocolVersion") or PROTOCOL,
                  "capabilities": {"tools": {}}, "serverInfo": {"name": "replay-stub", "version": "1"}}
    elif method == "tools/list":
        result = {"tools": listed}
    elif method == "tools/call":
        result = {"isError": True, "content": [{"type": "text", "text": "Not run: this is a read-only replay."}]}
    elif method == "ping":
        result = {}
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"unknown method {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def main() -> None:
    listed = tools(sys.argv[1], sys.argv[2])
    for line in sys.stdin:
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        reply = answer(msg, listed)
        if reply is not None:
            sys.stdout.write(json.dumps(reply) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
