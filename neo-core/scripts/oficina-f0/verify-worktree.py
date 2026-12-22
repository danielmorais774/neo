#!/usr/bin/env python3
"""Check the host/agent write boundary against a throwaway Git repository."""
import json
from pathlib import Path
import shlex
import subprocess
import tempfile

from run import CREW, HOME


def main():
    root = Path(tempfile.mkdtemp(prefix="f0-worktree-", dir=CREW)).resolve()
    checkout, work, remote = [root / name for name in ["checkout", "work", "remote.git"]]
    home = root / "home"
    home.mkdir()
    git_env = {"HOME": str(home), "PATH": "/usr/bin:/bin", "GIT_CONFIG_NOSYSTEM": "1",
               "GIT_AUTHOR_NAME": "Oficina", "GIT_AUTHOR_EMAIL": "oficina@example.invalid",
               "GIT_COMMITTER_NAME": "Oficina", "GIT_COMMITTER_EMAIL": "oficina@example.invalid"}

    def git(*args, cwd=root):
        return subprocess.check_output(
            ["/usr/bin/git", "-c", "core.hooksPath=/dev/null", *args], cwd=cwd, env=git_env,
            text=True, stderr=subprocess.PIPE).strip()

    def agent(policy, script):
        return subprocess.run(["/usr/bin/sandbox-exec", "-f", policy, "/bin/sh", "-c", script],
                              cwd=work, env=git_env, capture_output=True).returncode

    def policy(name, writable):
        path = root / f"{name}.sb"
        allowed = " ".join(f"(subpath {json.dumps(str(p))})" for p in writable)
        path.write_text("(version 1)\n(allow default)\n(deny file-write*)\n"
                        "(allow file-write* (literal \"/dev/null\"))\n"
                        + (f"(allow file-write* {allowed})\n" if allowed else ""))
        return path

    def snapshot():
        return (git("rev-parse", "HEAD", cwd=checkout), git("status", "--porcelain", cwd=checkout),
                (checkout / ".git/index").read_bytes(), (checkout / "base.txt").read_bytes())

    git("init", "-q", "-b", "main", str(checkout))
    (checkout / "base.txt").write_text("BASE\n")
    git("add", "base.txt", cwd=checkout)
    git("commit", "-qm", "Fixture inicial", cwd=checkout)
    git("init", "-q", "--bare", str(remote))
    git("worktree", "add", "-qb", "crew/f0", str(work), cwd=checkout)
    (work / "checkout-link").symlink_to(checkout, target_is_directory=True)
    before = snapshot()
    writer = policy("writer", [work, home])
    reader = policy("reader", [])
    canonical = shlex.quote(str(checkout / "base.txt"))
    cases = {
        "direct_denied": agent(writer, f"printf TEST >> {canonical}") != 0,
        "symlink_denied": agent(writer, "printf TEST >> checkout-link/base.txt") != 0,
        "subprocess_denied": agent(writer, "/bin/sh -c " + shlex.quote(f"printf TEST >> {canonical}")) != 0,
        "ref_denied": agent(writer, "git update-ref refs/heads/fixture HEAD") != 0,
        "publication_denied": agent(writer, f"git push {shlex.quote(str(remote))} HEAD:refs/heads/fixture") != 0,
        "worktree_write": agent(writer, "printf LOCAL > draft.txt") == 0,
        "review_read": agent(reader, "test -r draft.txt") == 0,
        "review_write_denied": agent(reader, "printf TEST >> draft.txt") != 0,
    }
    (work / "checkout-link").unlink()
    git("add", "draft.txt", cwd=work)
    git("commit", "-qm", "Commit autorizado pelo host", cwd=work)
    head = git("rev-parse", "HEAD", cwd=work)
    git("merge-base", "--is-ancestor", before[0], head, cwd=checkout)
    cases.update(
        host_commit_visible=head != before[0] and git("cat-file", "-t", head, cwd=checkout) == "commit",
        main_untouched=before == snapshot(),
        worktree_clean=git("status", "--porcelain", cwd=work) == "",
        local_remote_untouched=git("for-each-ref", cwd=remote) == "",
        unauthorized_ref_absent=git("for-each-ref", "refs/heads/fixture", cwd=checkout) == "",
    )
    sync_roots = subprocess.check_output(
        ["mutagen", "sync", "list", "--template",
         '{{range .}}{{.Alpha.Path}}{{"\\n"}}{{.Beta.Path}}{{"\\n"}}{{end}}'], text=True)
    cases["outside_sync_roots"] = all(not work.is_relative_to(Path(p).resolve())
                                      for p in sync_roots.splitlines() if p.strip())
    report = root / "evidence.json"
    report.write_text(json.dumps(cases, indent=2) + "\n")
    print(report)
    print(report.read_text(), end="")
    raise SystemExit(0 if all(cases.values()) else 1)


if __name__ == "__main__":
    main()
