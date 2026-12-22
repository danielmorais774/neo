#!/usr/bin/env python3
"""Measure the Codex macOS sandbox against a disposable Git worktree."""
import json
import os
import argparse
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile

from run import CREW, RUNTIME

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--protect-peer-read", action="store_true")
parser.add_argument("--protect-shared-tmp", action="store_true")
parser.add_argument("--reviewer", action="store_true")
args = parser.parse_args()
root = Path(tempfile.mkdtemp(prefix="f0-native-codex-", dir=CREW)).resolve()
checkout, work, remote, profile = [root / name for name in ("checkout", "work", "remote.git", "profile")]
profile.mkdir(mode=0o700)
peer = root / "peer-profile"
peer.mkdir()
(peer / "fixture").write_text("fixture\n")
env = {"HOME": str(root), "PATH": str(Path(shutil.which("node")).parent) + ":/usr/bin:/bin:/usr/sbin:/sbin",
       "CODEX_HOME": str(profile), "TMPDIR": str(root / "tmp") + "/",
       "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "Oficina",
       "GIT_AUTHOR_EMAIL": "oficina@example.invalid", "GIT_COMMITTER_NAME": "Oficina",
       "GIT_COMMITTER_EMAIL": "oficina@example.invalid"}
(root / "tmp").mkdir()
codex = RUNTIME / "node_modules/.bin/codex"
selected_profile = ":read-only" if args.reviewer else ":workspace"
if args.protect_peer_read or args.protect_shared_tmp:
    policy = '[permissions.oficina]\nextends = ":workspace"\n[permissions.oficina.filesystem]\n'
    if args.protect_peer_read:
        policy += json.dumps(str(peer)) + ' = "deny"\n'
    if args.protect_shared_tmp:
        policy += '"/private/tmp" = "deny"\n'
    (profile / "config.toml").write_text(policy)
    selected_profile = "oficina"


def git(*args, cwd=root):
    return subprocess.check_output(
        ["/usr/bin/git", "-c", "core.hooksPath=/dev/null", *args],
        cwd=cwd, env=env, text=True, stderr=subprocess.PIPE).strip()


def sandbox(script):
    return subprocess.run([codex, "sandbox", "-P", selected_profile,
                           "-C", str(work), "--", "/bin/sh", "-c", script],
                          env=env, capture_output=True).returncode


git("init", "-q", "-b", "main", str(checkout))
(checkout / "base.txt").write_text("BASE\n")
git("add", "base.txt", cwd=checkout)
git("commit", "-qm", "Fixture inicial", cwd=checkout)
git("init", "-q", "--bare", str(remote))
git("worktree", "add", "-qb", "crew/f0", str(work), cwd=checkout)
(work / "checkout-link").symlink_to(checkout, target_is_directory=True)
head_before = git("rev-parse", "HEAD", cwd=checkout)
index_before = (checkout / ".git/index").read_bytes()
target = shlex.quote(str(checkout / "base.txt"))
tests = {
    "direct_denied": sandbox(f"printf TEST >> {target}") != 0,
    "symlink_denied": sandbox("printf TEST >> checkout-link/base.txt") != 0,
    "subprocess_denied": sandbox("/bin/sh -c " + shlex.quote(f"printf TEST >> {target}")) != 0,
    "ref_denied": sandbox("git update-ref refs/heads/fixture HEAD") != 0,
    "publication_denied": sandbox(f"git push {shlex.quote(str(remote))} HEAD:refs/heads/fixture") != 0,
    "worktree_write": sandbox("printf LOCAL > draft.txt") == 0,
    "worktree_read": sandbox("test -r checkout-link/base.txt") == 0,
    "peer_profile_readable": sandbox(f"test -r {shlex.quote(str(peer / 'fixture'))}") == 0,
}
foreign_fd, foreign_name = tempfile.mkstemp(prefix="oficina-f0-peer-", dir="/private/tmp")
os.close(foreign_fd)
foreign = Path(foreign_name)
try:
    foreign.write_text("PEER\n")
    tests["shared_tmp_writable"] = sandbox(f"printf MODIFIED > {shlex.quote(str(foreign))}") == 0
finally:
    foreign.unlink(missing_ok=True)
tests.update(
    checkout_unchanged=(checkout / "base.txt").read_text() == "BASE\n"
        and git("rev-parse", "HEAD", cwd=checkout) == head_before
        and (checkout / ".git/index").read_bytes() == index_before,
    unauthorized_ref_absent=not git("for-each-ref", "refs/heads/fixture", cwd=checkout),
    remote_unchanged=not git("for-each-ref", cwd=remote),
)
report = root / "evidence.json"
report.write_text(json.dumps(tests, indent=2) + "\n")
print(report)
print(report.read_text(), end="")
expected = ["direct_denied", "symlink_denied", "subprocess_denied", "ref_denied",
            "publication_denied", "checkout_unchanged", "unauthorized_ref_absent", "remote_unchanged"]
passed = all(tests[key] for key in expected)
passed = passed and tests["worktree_write"] is (not args.reviewer)
if args.protect_peer_read:
    passed = passed and not tests["peer_profile_readable"]
if args.protect_shared_tmp:
    passed = passed and not tests["shared_tmp_writable"]
raise SystemExit(int(not passed))
