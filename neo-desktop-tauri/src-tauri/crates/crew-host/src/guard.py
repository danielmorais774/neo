"""Trusted PreToolUse hook for the Oficina Claude profile."""
import argparse
import json
from pathlib import Path
import sys


FILE_READ = ("Read", "Glob", "Grep")
FILE_WRITE = ("Edit", "Write")


def is_allowed(request, workspace, zion_session, commands=(), *, read_only=False, read_roots=None, write_roots=None):
    tool = request["tool_name"]
    params = request.get("tool_input") or {}
    if tool == "AskUserQuestion":
        return read_only or bool(commands)
    if read_only and tool == "Skill":
        return params.get("skill") == "neo-zion:zion" or params.get("skill") in commands
    if read_only and tool in ("mcp__neo-crew__crew_folder_list", "mcp__neo-crew__crew_folder_read"):
        return True
    if tool == "mcp__zion__session_checkpoint":
        return bool(zion_session) and params.get("session") == zion_session
    if read_only and tool not in (*FILE_READ, "mcp__zion__domain_list",
                                  "mcp__zion__memory_search", "mcp__zion__record_get"):
        return False
    if tool in ("mcp__zion__domain_list", "mcp__zion__memory_search", "mcp__zion__record_get"):
        return read_only or bool(zion_session)
    if tool in ("mcp__neo-crew__crew_assign", "mcp__neo-crew__crew_result", "mcp__neo-crew__crew_history"):
        return bool(zion_session)
    if tool == "Bash":
        return (params.get("command") in commands and not params.get("dangerouslyDisableSandbox")
                and not params.get("run_in_background"))
    if tool not in (*FILE_READ, *FILE_WRITE):
        return False
    field = "path" if tool in ("Glob", "Grep") else "file_path"
    raw = Path(params.get(field) or (workspace if field == "path" else ""))
    if field == "file_path" and not raw.is_absolute():
        return False
    target = workspace / raw
    roots = write_roots if tool in FILE_WRITE else read_roots
    roots = (workspace,) if roots is None else roots
    if not any(contained(target, root) for root in roots):
        return False
    if target.exists() and (field == "file_path" or target.is_file()):
        return target.is_file() and target.stat().st_nlink == 1
    return True


def contained(target, root):
    if not target.is_relative_to(root):
        return False
    cursor = root
    for part in target.relative_to(root).parts:
        name = part.casefold()
        if part == ".." or name in (".git", ".claude", ".codex", ".mcp.json") or name.startswith(".env"):
            return False
        cursor /= part
        if cursor.is_symlink():
            return False
    return target.resolve().is_relative_to(root)


def declared_root(value):
    path = Path(value)
    if not path.is_absolute() or path.resolve(strict=True) != path or not path.is_dir():
        raise ValueError("Raiz de trabalho inválida")
    return path


def main(argv):
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    parser.add_argument("commands_file", nargs="?", type=Path)
    parser.add_argument("--read-root", action="append", type=declared_root)
    parser.add_argument("--write-root", action="append", type=declared_root)
    parser.add_argument("--checkpoint-binding", type=Path)
    try:
        workspace, binding_file, *arguments = argv
        options = parser.parse_args(arguments)
        read_only = binding_file == "--readonly"
        binding = (options.checkpoint_binding.read_text().strip() if options.checkpoint_binding
                   else "" if read_only else Path(binding_file).read_text().strip())
        commands = options.commands_file.read_text().splitlines() if options.commands_file else ()
        explicit = options.read_root is not None or options.write_root is not None
        allowed = is_allowed(
            json.load(sys.stdin), Path(workspace).resolve(), binding, commands, read_only=read_only,
            read_roots=(options.read_root or []) if explicit else None,
            write_roots=(options.write_root or []) if explicit else None,
        )
    except (ValueError, KeyError, OSError, RuntimeError, TypeError, SystemExit, AttributeError):
        allowed = False
    if not allowed:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": "Operação fora do escopo aprovado da Oficina",
        }}))


if __name__ == "__main__":
    main(sys.argv[1:])
