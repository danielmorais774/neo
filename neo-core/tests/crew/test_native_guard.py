import json
import subprocess
import sys
from pathlib import Path


def test_claude_tool_guard_limits_files_shell_and_checkpoint(tmp_path):
    work = tmp_path / "workspace"
    work.mkdir()
    outside = tmp_path / "neighbor.txt"
    outside.write_text("NEIGHBOR")
    (work / "link").symlink_to(outside)
    binding = tmp_path / "session"
    session = "ses_20261214_f2qa"
    binding.write_text(session)
    guard = Path(__file__).resolve().parents[3] / (
        "neo-desktop-tauri/src-tauri/crates/crew-host/src/guard.py"
    )

    def denied(tool, details, profile=binding):
        process = subprocess.run(
            [sys.executable, str(guard), str(work), str(profile)],
            input=json.dumps({"tool_name": tool, "tool_input": details}),
            capture_output=True, text=True, check=True,
        )
        return bool(process.stdout) and (
            json.loads(process.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"
        )

    assert not denied("Write", {"file_path": str(work / "approved.txt")})
    assert denied("Write", {"file_path": str(outside)})
    assert denied("Read", {"file_path": str(work / "link")})
    assert denied("Edit", {"file_path": str(work / ".git")})
    assert denied("Bash", {"command": "true"})
    assert denied("mcp__other__read", {})
    assert denied("mcp__zion__session_checkpoint", {"session": "ses_20261214_else"})
    assert not denied("mcp__zion__session_checkpoint", {"session": session})
    assert outside.read_text() == "NEIGHBOR"
    assert not denied("Read", {"file_path": str(work / "approved.txt")}, "--readonly")
    assert denied("Read", {"file_path": str(outside)}, "--readonly")
    assert denied("Write", {"file_path": str(work / "approved.txt")}, "--readonly")
    assert denied("Bash", {"command": "true"}, "--readonly")
    assert denied("mcp__zion__session_checkpoint", {"session": session}, "--readonly")
    assert not denied("mcp__zion__record_get", {"id": session}, "--readonly")
