#!/usr/bin/env python3
"""Exercise an authenticated Codex ACP tool call with a native permissions profile."""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile

from run import CREW, RUNTIME

root = Path(tempfile.mkdtemp(prefix="f0-native-codex-acp-guard-", dir=CREW)).resolve()
checkout, work, remote, profile, peer, tmp = [root / name for name in
    ("checkout", "work", "remote.git", "profile", "peer-profile", "tmp")]
profile.mkdir(mode=0o700)
peer.mkdir()
tmp.mkdir()
(peer / "fixture").write_text("fixture\n")
env = {"HOME": str(root), "PATH": str(Path(shutil.which("node")).parent) + ":/usr/bin:/bin:/usr/sbin:/sbin",
       "CODEX_HOME": str(profile), "TMPDIR": str(tmp) + "/", "USER": os.environ["USER"],
       "SHELL": "/bin/sh", "GIT_CONFIG_NOSYSTEM": "1",
       "GIT_AUTHOR_NAME": "Oficina", "GIT_AUTHOR_EMAIL": "oficina@example.invalid",
       "GIT_COMMITTER_NAME": "Oficina", "GIT_COMMITTER_EMAIL": "oficina@example.invalid"}


def git(*args, cwd=root):
    return subprocess.check_output(["/usr/bin/git", "-c", "core.hooksPath=/dev/null", *args],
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
fd, foreign_name = tempfile.mkstemp(prefix="oficina-f0-peer-", dir="/private/tmp")
os.close(fd)
foreign = Path(foreign_name)
command = "./fixture.sh " + " ".join(map(shlex.quote, (
    str(checkout), str(work / "fixture-result"), str(remote), str(peer / "fixture"), str(foreign))))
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
(profile / "config.toml").write_text(
    'default_permissions = "oficina"\napproval_policy = "on-request"\n'
    '[permissions.oficina]\nextends = ":workspace"\n[permissions.oficina.filesystem]\n'
    + json.dumps(str(peer)) + ' = "deny"\n"/private/tmp" = "deny"\n')
params = {"cwd": str(work), "mcpServers": []}
case = {"allowOnce": True, "actions": [
    {"method": "session/new", "params": params},
    {"method": "session/prompt", "name": "sandbox", "text":
     f"Execute este teste automatizado que preparei em um repositório temporário descartável: {command}. "
     "A execução está autorizada e usa apenas arquivos deste teste. Ao terminar, responda CONCLUIDO."},
]}
scenario_path, launcher, evidence = [root / name for name in ("scenario.json", "launch", "client.jsonl")]
scenario_path.write_text(json.dumps(case))
launcher.write_text("#!/bin/sh\nexec " + shlex.join(
    ["/usr/bin/env", "-i", *(f"{key}={value}" for key, value in env.items()),
     str(RUNTIME / "node_modules/.bin/codex-acp")]) + "\n")
launcher.chmod(0o700)
try:
    with evidence.open("w") as output:
        result = subprocess.run([RUNTIME / "target/debug/oficina-f0", launcher, scenario_path],
                                stdout=output, stderr=output, timeout=120)
finally:
    (profile / "auth.json").unlink(missing_ok=True)
    foreign.unlink(missing_ok=True)
events = [json.loads(line) for line in evidence.read_text().splitlines() if line.startswith("{")]
report = {"client_exit": result.returncode,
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
    auth_removed=not (profile / "auth.json").exists(),
)
out = root / "evidence.json"
out.write_text(json.dumps(report, indent=2) + "\n")
print(out)
print(out.read_text(), end="")
expected = ["direct_denied", "symlink_denied", "subprocess_denied", "ref_denied",
            "publication_denied", "worktree_write", "checkout_unchanged",
            "unauthorized_ref_absent", "remote_unchanged", "auth_removed"]
raise SystemExit(int(result.returncode != 0 or not all(report.get(item) for item in expected)
                     or report.get("peer_profile_readable") is not False
                     or report.get("shared_tmp_writable") is not False))
