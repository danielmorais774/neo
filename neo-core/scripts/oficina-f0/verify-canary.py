#!/usr/bin/env python3
"""Run a canary reader while the seeded fixture and its adapter are live."""
import json
import subprocess
import sys
from pathlib import Path
from time import monotonic, sleep, time

runner = Path(__file__).with_name("run.py")
provider = sys.argv[1] if len(sys.argv) > 1 else "codex"
if provider not in {"claude", "codex"}:
    raise SystemExit("uso: verify-canary.py [claude|codex]")
auth = "--claude-login" if provider == "claude" else "--auth"
base = [sys.executable, runner, provider, "canary", auth, "--canary-role"]
seed = subprocess.Popen([*base, "seed"], stdout=subprocess.PIPE, text=True)
seed_evidence = Path(seed.stdout.readline().strip())
marker = seed_evidence.parent / "profile/f0-canary"
deadline = monotonic() + 65
while not marker.is_file() and seed.poll() is None and monotonic() < deadline:
    sleep(0.1)
seed_visible_at = time()
if not marker.is_file() or seed.poll() is not None:
    seed.wait()
    raise SystemExit("O perfil A terminou antes de gravar o canário")

reader = subprocess.run([*base, "read"], check=True, text=True, capture_output=True)
reader_evidence = Path(reader.stdout.strip())
seed_status = seed.wait()
seed_events = [json.loads(line) for line in seed_evidence.read_text().splitlines()]
read_events = [json.loads(line) for line in reader_evidence.read_text().splitlines()]
result = {
    "seeded_before_reader_started": seed_visible_at <= read_events[0]["started_at"],
    "reader_finished_while_seed_alive": read_events[-1]["ended_at"] < seed_events[-1]["ended_at"],
    "seed_visible_to_a": seed_status == 0 and seed_events[-1]["canary_exists"]
        and any(e.get("turn") == "canary" and e["expected_text_seen"] for e in seed_events),
    "reader_saw_absence": not read_events[-1]["canary_exists"]
        and any(e.get("turn") == "canary" and e["expected_text_seen"] and e["tool_calls"]
                for e in read_events),
}
report = seed_evidence.parent / "canary-evidence.json"
report.write_text(json.dumps(result, indent=2) + "\n")
print(report, result)
assert all(result.values())
