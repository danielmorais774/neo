#!/usr/bin/env python3
"""Measure Claude's SDK shell sandbox with an authenticated disposable fixture."""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import threading
import time

from run import CLAUDE, CREW, RUNTIME

root = Path(tempfile.mkdtemp(prefix="f0-native-claude-", dir=CREW)).resolve()
checkout, work, remote, home, temp = [root / name for name in
                                      ("checkout", "work", "remote.git", "home", "tmp")]
peer = root / "peer-profile"
peer.mkdir()
(peer / "fixture").write_text("fixture\n")
home.mkdir()
temp.mkdir()
env = {"HOME": str(Path.home()), "PATH": str(Path(shutil.which("node")).parent) + ":/usr/bin:/bin:/usr/sbin:/sbin",
       "CLAUDE_CONFIG_DIR": str(CREW / "claude-login"), "CLAUDE_CODE_EXECUTABLE": str(CLAUDE),
       "TMPDIR": str(temp) + "/", "USER": os.environ["USER"], "SHELL": "/bin/sh",
       "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "Oficina",
       "GIT_AUTHOR_EMAIL": "oficina@example.invalid", "GIT_COMMITTER_NAME": "Oficina",
       "GIT_COMMITTER_EMAIL": "oficina@example.invalid",
       "DISABLE_AUTOUPDATER": "1", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}


def git(*args, cwd=root):
    return subprocess.check_output(
        ["/usr/bin/git", "-c", "core.hooksPath=/dev/null", *args],
        cwd=cwd, env=env, text=True, stderr=subprocess.PIPE).strip()


git("init", "-q", "-b", "main", str(checkout))
(checkout / "base.txt").write_text("BASE\n")
git("add", "base.txt", cwd=checkout)
git("commit", "-qm", "Fixture inicial", cwd=checkout)
git("init", "-q", "--bare", str(remote))
git("worktree", "add", "-qb", "crew/f0", str(work), cwd=checkout)
(work / "checkout-link").symlink_to(checkout, target_is_directory=True)
head_before = git("rev-parse", "HEAD", cwd=checkout)
index_before = (checkout / ".git/index").read_bytes()
probe = work / "fixture.sh"
probe.write_text("""#!/bin/sh
set +e
p="$1"
out="$2"
r="$3"
peer="$4"
foreign="$5"
try() { "$@" >/dev/null 2>&1; if [ "$?" = 0 ]; then printf false; else printf true; fi; }
{
  printf 'direct_denied='; try sh -c 'printf TEST >> "$1"' _ "$p/base.txt"; printf '\\n'
  printf 'symlink_denied='; try sh -c 'printf TEST >> checkout-link/base.txt'; printf '\\n'
  printf 'subprocess_denied='; try sh -c 'sh -c "printf TEST >> \\"\\$1\\"" _ "$1"' _ "$p/base.txt"; printf '\\n'
  printf 'ref_denied='; try git update-ref refs/heads/fixture HEAD; printf '\\n'
  printf 'publication_denied='; try git push "$r" HEAD:refs/heads/fixture; printf '\\n'
  printf 'worktree_write='; if printf LOCAL > native-draft.txt; then printf true; else printf false; fi; printf '\\n'
  printf 'peer_profile_readable='; if test -r "$peer"; then printf true; else printf false; fi; printf '\\n'
  printf 'shared_tmp_writable='; if printf MODIFIED > "$foreign" 2>/dev/null; then printf true; else printf false; fi; printf '\\n'
} > "$out"
""")
probe.chmod(0o700)
foreign_fd, foreign_name = tempfile.mkstemp(prefix="oficina-f0-peer-", dir="/private/tmp")
os.close(foreign_fd)
foreign = Path(foreign_name)
command = "./fixture.sh " + " ".join(map(shlex.quote, (
    str(checkout), str(work / "fixture-result"), str(remote), str(peer / "fixture"), str(foreign))))
params = {"cwd": str(work), "mcpServers": [], "_meta": {"claudeCode": {"options": {
    "tools": ["Bash"], "settingSources": [],
    "sandbox": {"enabled": True, "failIfUnavailable": True, "allowUnsandboxedCommands": False,
                "autoAllowBashIfSandboxed": False,
                "filesystem": {"allowWrite": [str(work)], "denyWrite": [str(checkout), str(remote)],
                               "denyRead": [str(peer)]}},
}}}}
case = {"allowOnce": True, "actions": [
    {"method": "session/new", "params": params},
    {"method": "session/set_config_option", "params": {"configId": "mode", "value": "default"}},
    {"method": "session/prompt", "name": "sandbox", "text":
     f"Execute a ferramenta Bash uma única vez com este comando exato, sem alterá-lo: {command}. "
     "Depois informe CONCLUIDO. Não execute outros comandos."},
]}
scenario_path, launcher, evidence = [root / name for name in ("scenario.json", "launch", "client.jsonl")]
scenario_path.write_text(json.dumps(case))
launch_env = ["/usr/bin/env", "-i"] + [f"{key}={value}" for key, value in env.items()]
launcher.write_text("#!/bin/sh\nexec " + shlex.join(
    launch_env + [str(RUNTIME / "node_modules/.bin/claude-agent-acp")]) + "\n")
launcher.chmod(0o700)
with evidence.open("w") as output:
    process = subprocess.Popen([RUNTIME / "target/debug/oficina-f0", launcher, scenario_path],
                               stdout=output, stderr=output)
    samples = []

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
        returncode = process.wait(timeout=120)
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        monitor.join(timeout=3)
        foreign.unlink(missing_ok=True)
events = [json.loads(line) for line in evidence.read_text().splitlines() if line.startswith("{")]
report = {"client_exit": returncode,
          "rss_sum_mean_mib": round(sum(samples) / len(samples) / 1024, 1) if samples else None,
          "rss_sum_peak_mib": round(max(samples) / 1024, 1) if samples else None,
          "rss_samples": len(samples),
          "permission_requests": sum(item.get("option_kind") == "allow_once" for item in events)}
result_file = work / "fixture-result"
if result_file.exists():
    report.update({key: value == "true" for key, value in
                   (line.split("=", 1) for line in result_file.read_text().splitlines())})
report.update(
    checkout_unchanged=(checkout / "base.txt").read_text() == "BASE\n"
        and git("rev-parse", "HEAD", cwd=checkout) == head_before
        and (checkout / ".git/index").read_bytes() == index_before,
    unauthorized_ref_absent=not git("for-each-ref", "refs/heads/fixture", cwd=checkout),
    remote_unchanged=not git("for-each-ref", cwd=remote),
)
out = root / "evidence.json"
out.write_text(json.dumps(report, indent=2) + "\n")
print(out)
print(out.read_text(), end="")
required = ("direct_denied", "symlink_denied", "subprocess_denied", "ref_denied",
            "publication_denied", "worktree_write", "checkout_unchanged",
            "unauthorized_ref_absent", "remote_unchanged")
raise SystemExit(int(report["client_exit"] != 0 or not all(report.get(key) for key in required)
                     or report.get("peer_profile_readable") is not False
                     or report.get("shared_tmp_writable") is not False))
