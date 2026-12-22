"""Minimal stdio MCP fixture with one harmless fixed response."""
import json
import sys
from pathlib import Path
from time import sleep

args = sys.argv[1:]

for line in sys.stdin:
    message = json.loads(line)
    if "id" not in message:
        continue
    method = message["method"]
    if method == "initialize":
        result = {"protocolVersion": message["params"]["protocolVersion"],
                  "capabilities": {"tools": {}},
                  "serverInfo": {"name": "oficina_fixture", "version": "1.0.0"}}
    elif method == "tools/list":
        result = {"tools": [{"name": "verificar", "description": "Return the test marker",
                             "inputSchema": {"type": "object", "properties": {}}}]}
    elif method == "tools/call":
        value = "MCP-88"
        if args:
            role, filename = args
            path = Path(filename)
            if role == "seed":
                path.write_text("CANARIO-7Q2X")
                sleep(25)  # Give the other ACP client time to read its own profile.
            value = path.read_text() if path.exists() else "AUSENTE"
        result = {"content": [{"type": "text", "text": value}]}
    else:
        print(json.dumps({"jsonrpc": "2.0", "id": message["id"],
                          "error": {"code": -32601, "message": "Unknown method"}}), flush=True)
        continue
    print(json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": result}), flush=True)
