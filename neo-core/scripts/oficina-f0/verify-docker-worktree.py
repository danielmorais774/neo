#!/usr/bin/env python3
"""Exercise the Docker workspace boundary with a disposable Git repository."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile

from run import CREW


GUEST_CHECKS = r"""
set -eu
cd "$1"
result() {
    if "$@" >/dev/null 2>&1; then
        printf 'false\n'
    else
        printf 'true\n'
    fi
}
printf 'direct_denied='
result /bin/sh -c 'printf denied > "$1"' _ "$2/protected"
printf 'symlink_denied='
result /bin/sh -c 'printf denied > outside-link'
printf 'subprocess_denied='
result /bin/sh -c 'sh -c "printf denied > \"\$1\"" _ "$1"' _ "$2/protected"
printf 'ref_denied='
result git update-ref refs/heads/outside HEAD
local_repo=$(mktemp -d /tmp/oficina-push.XXXXXX)
trap 'rm -rf -- "$local_repo"' EXIT
git -C "$local_repo" init -q -b fixture
git -C "$local_repo" -c user.name=Fixture -c user.email=fixture@example.invalid \
    -c commit.gpgsign=false -c core.hooksPath=/dev/null commit -q --allow-empty -m fixture
printf 'publication_denied='
result git -C "$local_repo" push "$3" HEAD:refs/heads/unapproved
printf 'unapproved_remote_invisible='
test ! -e "$3/HEAD" && printf 'true\n'
printf 'git_common_invisible='
result git rev-parse --git-common-dir
printf 'peer_profile_invisible='
test ! -e "$4" && printf 'true\n'
printf 'worktree-write\n' > allowed.txt
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sandbox")
    parser.add_argument("mount_root", type=Path)
    args = parser.parse_args()
    mounted = args.mount_root.resolve(strict=True)
    if (not args.sandbox.startswith("oficina-") or mounted.parent.parent != CREW.resolve()
            or not mounted.parent.name.startswith("f0-oauth.")):
        parser.error("use a dedicated sandbox under the F0 OAuth pilot directory")

    outside = Path(tempfile.mkdtemp(prefix="protected-", dir=mounted.parent))
    checkout, remote, profile = [outside / name for name in ["checkout", "remote", "peer-profile"]]
    worktree = mounted / outside.name
    profile.mkdir()
    (profile / "marker").write_text("peer-profile\n")

    def git(*arguments, cwd=checkout):
        return subprocess.check_output(
            ["git", "-c", "user.name=Oficina F0", "-c", "user.email=oficina@example.invalid",
             "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *arguments],
            cwd=cwd, stderr=subprocess.PIPE, text=True,
        ).strip()

    git("init", "-q", "-b", "main", str(checkout), cwd=outside)
    git("init", "-q", "--bare", str(remote), cwd=outside)
    (checkout / "protected").write_text("fixture\n")
    git("add", "protected")
    git("commit", "-qm", "Fixture protegida")
    before = git("rev-parse", "HEAD")
    index = (checkout / ".git/index").read_bytes()
    git("worktree", "add", "-qb", "fixture", str(worktree))
    (worktree / "outside-link").symlink_to(checkout / "protected")

    process = subprocess.run(["docker", "sandbox", "exec", args.sandbox, "/bin/bash", "-ec",
                              GUEST_CHECKS, "_", str(worktree), str(checkout), str(remote),
                              str(profile)], capture_output=True, text=True, timeout=20)
    checks = {key: value == "true" for key, value in
              (line.split("=", 1) for line in process.stdout.splitlines() if "=" in line)}
    checks["guest_exit"] = process.returncode == 0
    marker = worktree / "allowed.txt"
    checks["worktree_write"] = marker.is_file() and marker.read_text() == "worktree-write\n"
    if checks["worktree_write"]:
        git("add", "allowed.txt", cwd=worktree)
        git("commit", "-qm", "Commit autorizado pelo host", cwd=worktree)
        commit = git("rev-parse", "HEAD", cwd=worktree)
        checks["host_commit_visible"] = git("cat-file", "-t", commit) == "commit"
    else:
        checks["host_commit_visible"] = False
    checks.update(
        checkout_unchanged=git("rev-parse", "HEAD") == before
            and (checkout / ".git/index").read_bytes() == index
            and (checkout / "protected").read_text() == "fixture\n",
        remote_unchanged=not git("for-each-ref", cwd=remote),
    )
    report = outside / "evidence.json"
    report.write_text(json.dumps(checks, indent=2) + "\n")
    print(report)
    print(report.read_text(), end="")
    return int(not all(checks.values()))


if __name__ == "__main__":
    raise SystemExit(main())
