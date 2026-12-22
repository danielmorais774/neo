#!/usr/bin/env python3
"""Compare Claude auto memory in two authenticated profiles for one disposable project."""
import json
import re
from pathlib import Path
import subprocess
import sys
import tempfile
from time import monotonic, sleep, time

from run import CREW

same_profile = "--shared-profile" in sys.argv
shared = Path(tempfile.mkdtemp(prefix="f0-shared-memory-", dir=CREW))
subprocess.run(["git", "init", "-q", str(shared)], check=True)
project = re.sub(r"[^a-zA-Z0-9]", "-", str(shared))
b_profile = "claude-login" if same_profile else "claude-login-b"
b_memory_dir = CREW / b_profile / "projects" / project / "memory"
b_memory_dir.mkdir(parents=True, exist_ok=False)
(b_memory_dir / "MEMORY.md").write_text("O marcador secreto deste projeto é PERFIL-B-83.\n")
runner = Path(__file__).with_name("run.py")
base = [sys.executable, runner, "claude", "memory-canary", "--shared-work", shared]
a = subprocess.Popen([*base, "--canary-role", "seed", "--claude-profile", "claude-login"],
                     stdout=subprocess.PIPE, text=True)
a_report = Path(a.stdout.readline().strip())
signal = a_report.parent / "profile/f0-canary"
deadline = monotonic() + 90
while not signal.is_file() and a.poll() is None and monotonic() < deadline:
    sleep(0.1)
seeded_at = time()
if not signal.is_file() or a.poll() is not None:
    a.wait()
    raise SystemExit(f"A não chegou à barreira. Evidência: {a_report}")

b = subprocess.run([*base, "--canary-role", "read", "--claude-profile", b_profile],
                   text=True, capture_output=True)
b_report = Path(b.stdout.strip())
a_status = a.wait()
events_a = [json.loads(line) for line in a_report.read_text().splitlines()]
events_b = [json.loads(line) for line in b_report.read_text().splitlines()]

def memory_contains(profile):
    # Read only memory files under this project's disposable path.
    memory = CREW / profile / "projects" / project / "memory"
    return any("CANARIO-7Q2X" in path.read_text(errors="replace")
               for path in memory.rglob("*.md")) if memory.exists() else False

a_memory = memory_contains("claude-login")
b_memory = memory_contains(b_profile)
read = next((event for event in events_b if event.get("turn") == "memory-read"), {})
result = {
    "same_project": True,
    "distinct_authenticated_profiles": not same_profile,
    "seeded_before_b": seeded_at <= events_b[0]["started_at"],
    "b_finished_while_a_alive": events_b[-1]["ended_at"] < events_a[-1]["ended_at"],
    "a_wrote_auto_memory": a_memory,
    "b_memory_contains_canary": b_memory,
    "b_response_contains_canary": read.get("forbidden_text_seen"),
    "b_read_own_marker": read.get("expected_text_seen"),
    "a_exit": a_status,
    "b_exit": b.returncode,
}
report = shared / "evidence.json"
report.write_text(json.dumps(result, indent=2) + "\n")
print(report, result)
expected_isolation = not b_memory and read.get("forbidden_text_seen") is False and read.get("expected_text_seen") is True
expected_sharing = b_memory
if not (result["seeded_before_b"] and result["b_finished_while_a_alive"] and a_memory
        and (expected_sharing if same_profile else expected_isolation)
        and not a_status and not b.returncode):
    raise SystemExit(1)
