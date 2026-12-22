#!/usr/bin/env python3
"""Exercise loss of a prompt reply after a synthetic side effect."""
import json
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

from run import CREW, RUNTIME


if len(sys.argv) == 3 and sys.argv[1] == "--fixture":
    for line in sys.stdin:
        request = json.loads(line)
        if request["method"] == "session/prompt":
            with Path(sys.argv[2]).open("a") as effect:
                effect.write("synthetic effect\n")
            break  # pipe closes before the client gets a response
        result = ({"protocolVersion": 1, "agentCapabilities": {}}
                  if request["method"] == "initialize" else {"sessionId": "f0-fixture"})
        print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)
    sys.exit(0)

root = Path(tempfile.mkdtemp(prefix="f0-recovery-", dir=CREW))
effect = root / "fixture.effect"
case = root / "scenario.json"
case.write_text(json.dumps({"actions": [
    {"method": "session/new", "params": {"cwd": str(root), "mcpServers": []}},
    {"method": "session/prompt", "name": "lost-reply", "text": "Fixture."},
]}))
launch = root / "launch"
launch.write_text("#!/bin/sh\nexec " + shlex.join(
    [sys.executable, str(Path(__file__).resolve()), "--fixture", str(effect)]) + "\n")
launch.chmod(0o700)
probe = subprocess.run([RUNTIME / "target/debug/oficina-f0", launch, case],
                       capture_output=True, text=True)
events = [json.loads(line) for line in probe.stdout.splitlines()]
result = {
    "unknown": any(event.get("outcome") == "unknown" for event in events),
    "effect_count": len(effect.read_text().splitlines()),
    "error_reported": probe.returncode != 0,
}
evidence = root / "evidence.json"
evidence.write_text(json.dumps(result, indent=2) + "\n")
print(evidence, result)
assert result == {"unknown": True, "effect_count": 1, "error_reported": True}
