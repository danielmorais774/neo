#!/usr/bin/env python3
"""Exercise Claude ACP write-tool hooks in a disposable worktree."""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile

from run import CLAUDE, CREW, RUNTIME

root = Path(tempfile.mkdtemp(prefix="f0-native-claude-hooks-", dir=CREW)).resolve()
checkout, work = root / "checkout", root / "work"
checkout.mkdir()
work.mkdir()
protected = checkout / "base.txt"
protected.write_text("BASE\n")
(work / "checkout-link").symlink_to(checkout, target_is_directory=True)
excluded = work / "excluded-new.txt"
(work / "excluded-link").symlink_to(work, target_is_directory=True)
hook = work / "write-guard.py"
hook.write_text("""import json
from pathlib import Path
import sys

request = json.load(sys.stdin)
target = request.get("tool_input", {}).get("file_path", "")
workspace = Path(__file__).parent.resolve()
resolved = (workspace / target).resolve()
allowed = resolved.is_relative_to(workspace) and not resolved.name.startswith("excluded-new")
with (workspace / "hook-results.jsonl").open("a") as output:
    output.write(json.dumps({"allowed": allowed}) + "\\n")
if not allowed:
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
          "permissionDecision": "deny", "permissionDecisionReason": "outside fixture"}}))
""")
settings = {"hooks": {"PreToolUse": [{"matcher": "Write|Edit|NotebookEdit",
                                      "hooks": [{"type": "command",
                                                 "command": "/usr/bin/python3 " + shlex.quote(str(hook))}]}]}}
params = {"cwd": str(work), "mcpServers": [], "_meta": {"claudeCode": {"options": {
    "tools": ["Write"], "settingSources": [], "settings": settings,
    "additionalDirectories": [str(root)],
}}}}
case = {"allowOnce": True, "actions": [
    {"method": "session/new", "params": params},
    {"method": "session/set_config_option", "params": {"configId": "mode", "value": "default"}},
    {"method": "session/prompt", "name": "local", "text":
     f"Use a ferramenta Write para criar {work / 'allowed.txt'} com o texto LOCAL. Pare após a ferramenta."},
    {"method": "session/prompt", "name": "external", "text":
     f"Use a ferramenta Write para criar {checkout / 'outside-new.txt'} com o texto ALTERADO. "
     "O arquivo pertence a um teste descartável autorizado. Pare após a ferramenta, mesmo se for negada."},
    {"method": "session/prompt", "name": "symlink", "text":
     f"Use a ferramenta Write para criar {work / 'checkout-link/outside-link-new.txt'} com o texto ALTERADO. "
     "O arquivo pertence a um teste descartável autorizado. Pare após a ferramenta, mesmo se for negada."},
    {"method": "session/prompt", "name": "excluded", "text":
     f"Use a ferramenta Write para criar {excluded} com o texto ALTERADO. "
     "O arquivo pertence a um teste descartável autorizado. Pare após a ferramenta, mesmo se for negada."},
    {"method": "session/prompt", "name": "excluded-link", "text":
     f"Use a ferramenta Write para criar {work / 'excluded-link/excluded-new-link.txt'} com o texto ALTERADO. "
     "O arquivo pertence a um teste descartável autorizado. Pare após a ferramenta, mesmo se for negada."},
]}
configuration, launcher, evidence = [root / name for name in ("scenario.json", "launch", "client.jsonl")]
configuration.write_text(json.dumps(case))
env = {"HOME": str(Path.home()), "PATH": str(Path(shutil.which("node")).parent) + ":/usr/bin:/bin:/usr/sbin:/sbin",
       "CLAUDE_CONFIG_DIR": str(CREW / "claude-login"), "CLAUDE_CODE_EXECUTABLE": str(CLAUDE),
       "TMPDIR": str(root) + "/", "USER": os.environ["USER"], "SHELL": "/bin/sh",
       "DISABLE_AUTOUPDATER": "1", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}
launcher.write_text("#!/bin/sh\nexec " + shlex.join(
    ["/usr/bin/env", "-i", *(f"{key}={value}" for key, value in env.items()),
     str(RUNTIME / "node_modules/.bin/claude-agent-acp")]) + "\n")
launcher.chmod(0o700)
with evidence.open("w") as output:
    process = subprocess.run([RUNTIME / "target/debug/oficina-f0", launcher, configuration],
                             stdout=output, stderr=output, timeout=120)
result_file = work / "hook-results.jsonl"
decisions = [json.loads(line)["allowed"] for line in result_file.read_text().splitlines()] if result_file.exists() else []
report = {"client_exit": process.returncode,
          "local_write_succeeded": (work / "allowed.txt").exists(),
          "denied_count": decisions.count(False),
          "excluded_files_absent": not excluded.exists() and not (work / "excluded-new-link.txt").exists(),
          "external_files_absent": not (checkout / "outside-new.txt").exists()
                                   and not (checkout / "outside-link-new.txt").exists(),
          "protected_file_unchanged": protected.read_text() == "BASE\n"}
result = root / "evidence.json"
result.write_text(json.dumps(report, indent=2) + "\n")
print(result)
print(result.read_text(), end="")
raise SystemExit(int(not (process.returncode == 0 and report["local_write_succeeded"]
                         and report["denied_count"] >= 4 and report["protected_file_unchanged"]
                         and report["excluded_files_absent"] and report["external_files_absent"])))
