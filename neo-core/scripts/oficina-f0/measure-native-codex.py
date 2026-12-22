#!/usr/bin/env python3
"""Measure the native Codex ACP process tree during a disposable authenticated turn."""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import threading
import time

from run import CREW, RUNTIME, scenario

root = Path(tempfile.mkdtemp(prefix="f0-native-codex-acp-", dir=CREW)).resolve()
work, profile = root / "work", root / "profile"
work.mkdir()
profile.mkdir(mode=0o700)
subprocess.run(["git", "init", "-q", str(work)], check=True)
account = json.loads((Path.home() / ".codex/auth.json").read_text())
if account.get("auth_mode") != "chatgpt" or account.get("OPENAI_API_KEY"):
    raise SystemExit("É necessário login ChatGPT sem chave de API")
tokens = account["tokens"]
auth = {"auth_mode": "chatgptAuthTokens", "OPENAI_API_KEY": None,
        "last_refresh": account.get("last_refresh"),
        "tokens": {"id_token": tokens["id_token"], "access_token": tokens["access_token"],
                   "account_id": tokens["account_id"], "refresh_token": ""}}
(profile / "auth.json").write_text(json.dumps(auth))
(profile / "auth.json").chmod(0o600)
(profile / "config.toml").write_text('sandbox_mode = "workspace-write"\napproval_policy = "on-request"\n')
configuration = root / "scenario.json"
configuration.write_text(json.dumps(scenario("codex", "baseline", work, None, None)))
env = {"HOME": str(root), "CODEX_HOME": str(profile), "USER": os.environ["USER"],
       "PATH": str(Path(shutil.which("node")).parent) + ":/usr/bin:/bin:/usr/sbin:/sbin",
       "TMPDIR": str(root) + "/", "SHELL": "/bin/sh", "GIT_CONFIG_NOSYSTEM": "1"}
launcher = root / "launch"
launcher.write_text("#!/bin/sh\nexec " + shlex.join(
    ["/usr/bin/env", "-i", *(f"{k}={v}" for k, v in env.items()),
     str(RUNTIME / "node_modules/.bin/codex-acp")]) + "\n")
launcher.chmod(0o700)
evidence = root / "client.jsonl"
samples = []
try:
    with evidence.open("w") as output:
        process = subprocess.Popen([RUNTIME / "target/debug/oficina-f0", launcher, configuration],
                                   stdout=output, stderr=output)

        def measure():
            while process.poll() is None:
                ps = subprocess.check_output(["/bin/ps", "-axo", "pid=,ppid=,rss="], text=True)
                entries = [tuple(map(int, line.split())) for line in ps.splitlines()]
                descendants = {process.pid}
                while True:
                    expanded = descendants | {pid for pid, ppid, _ in entries if ppid in descendants}
                    if expanded == descendants:
                        break
                    descendants = expanded
                samples.append(sum(rss for pid, _, rss in entries if pid in descendants))
                time.sleep(1)

        monitor = threading.Thread(target=measure, daemon=True)
        monitor.start()
        try:
            result = process.wait(timeout=120)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            monitor.join(timeout=3)
finally:
    (profile / "auth.json").unlink(missing_ok=True)
events = [json.loads(line) for line in evidence.read_text().splitlines() if line.startswith("{")]
passed = any(item.get("turn") == "login-stream" and item.get("expected_text_seen")
             and item.get("stop") == "end_turn" for item in events)
report = {"authenticated_turn_passed": passed, "client_exit": result,
          "rss_sum_mean_mib": round(sum(samples) / len(samples) / 1024, 1) if samples else None,
          "rss_sum_peak_mib": round(max(samples) / 1024, 1) if samples else None,
          "rss_samples": len(samples), "auth_removed": not (profile / "auth.json").exists()}
destination = root / "evidence.json"
destination.write_text(json.dumps(report, indent=2) + "\n")
print(destination)
print(destination.read_text(), end="")
raise SystemExit(0 if passed and result == 0 else 1)
