"""Exercise the same guard CLI installed by crew-host."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


GUARD = (
    Path(__file__).resolve().parents[3]
    / "neo-desktop-tauri/src-tauri/crates/crew-host/src/guard.py"
)


def allowed(workspace, binding, tool, path, *args):
    field = "path" if tool in ("Glob", "Grep") else "file_path"
    result = subprocess.run(
        [sys.executable, GUARD, workspace, binding, *args],
        input=json.dumps({"tool_name": tool, "tool_input": {field: str(path)}}),
        capture_output=True, text=True, check=True,
    )
    return not result.stdout


@pytest.fixture
def scope(tmp_path):
    root = tmp_path.resolve()
    read = root / "reference"
    write = root / "edit"
    read.mkdir()
    write.mkdir()
    for folder in (read, write):
        (folder / "public.txt").write_text("texto de teste")
        (folder / ".env.example").write_text("amostra")
        (folder / ".git").mkdir()
        (folder / ".git/HEAD").write_text("ref: refs/heads/main")
    (read / "link.txt").symlink_to(write / "public.txt")
    os.link(read / "public.txt", write / "linked.txt")
    (read / "plain.txt").write_text("leitura")
    binding = root / "session"
    binding.write_text("ses_teste")
    return root, read, write, binding


def test_guard_separates_reads_and_writes(scope):
    root, read, write, binding = scope
    options = ("--read-root", read, "--read-root", write, "--write-root", write)
    assert allowed(root, binding, "Read", read / "plain.txt", *options)
    assert allowed(root, binding, "Read", write / "public.txt", *options)
    assert allowed(root, binding, "Grep", "reference", *options)
    assert allowed(root, binding, "Write", write / "new.txt", *options)
    assert not allowed(root, binding, "Edit", read / "plain.txt", *options)
    assert not allowed(root, binding, "Write", root / "new.txt", *options)
    assert not allowed(root, "--readonly", "Write", write / "new.txt", *options)


def test_guard_checks_every_declared_root(scope):
    root, read, write, binding = scope
    options = ("--read-root", read, "--read-root", write, "--write-root", write)
    for folder in (read, write):
        for path in (folder / ".git/HEAD", folder / ".env.example", folder / "../edit/public.txt"):
            assert not allowed(root, binding, "Read", path, *options)
    for path in (read / "link.txt", read / "public.txt", write / "linked.txt"):
        assert not allowed(root, binding, "Read", path, *options)


def test_guard_keeps_the_legacy_single_root_form(scope):
    _, read, write, binding = scope
    assert allowed(write, "--readonly", "Read", write / "public.txt")
    assert not allowed(write, "--readonly", "Read", read / "plain.txt")
    assert not allowed(write, "--readonly", "Write", write / "new.txt")
    assert allowed(write, binding, "Write", write / "new.txt")
