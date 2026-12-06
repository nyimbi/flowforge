"""Minimal real MCP stdio server used by the integration tests."""

import json
import sys

TOOLS = [
    {
        "name": "echo",
        "description": "Echo a string",
        "input_schema": {
            "type": "object",
            "properties": {
                "text": {"type": "string"},
                "count": {"type": "integer"},
            },
            "required": ["text"],
        },
    },
    {"name": "weird", "description": "Non-object schema", "input_schema": {"type": "array"}},
    {"name": "boom", "description": "Fails on the server", "input_schema": {"type": "object"}},
]

for line in sys.stdin:
    request = json.loads(line)
    method = request["method"]
    response = {"jsonrpc": "2.0", "id": request["id"]}
    if method == "initialize":
        response["result"] = {"protocolVersion": "2024-11-05", "capabilities": {}}
    elif method == "tools/list":
        response["result"] = {"tools": TOOLS}
    elif method == "tools/call":
        name = request["params"]["name"]
        if name == "boom":
            response["error"] = {"code": -32000, "message": "tool exploded"}
        else:
            text = request["params"]["arguments"].get("text", "")
            response["result"] = {
                "content": [{"type": "text", "text": f"echo:{text}"}],
                "isError": False,
            }
    else:
        response["error"] = {"code": -32601, "message": "unknown method"}
    print(json.dumps(response), flush=True)
