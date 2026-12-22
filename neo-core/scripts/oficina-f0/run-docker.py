#!/usr/bin/env python3
"""Run the ACP bench against a dedicated Docker Sandbox and disposable worktree."""
import argparse
import json
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile

from run import CREW, RUNTIME, scenario


GUEST_LAUNCH = r"""
set -eu
umask 077
unset ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN ANTHROPIC_BASE_URL CLAUDE_CODE_OAUTH_TOKEN
unset OPENAI_API_KEY OPENAI_BASE_URL CODEX_API_KEY
exec setsid --fork --wait /bin/bash -ec '
    printf "%s\\n" "$$" > "$1"
    shift
    exec "$@"
' _ "$@"
"""

GUEST_STOP = r"""
set -eu
pidfile=$1
members() {
    ps -eo pgid=,stat= | awk -v group="$1" '$1 == group && $2 !~ /^Z/ { n++ } END { print n+0 }'
}
if [ ! -f "$pidfile" ]; then
    printf '{"before":0,"after":0}\n'
    exit
fi
read -r group < "$pidfile"
[[ "$group" =~ ^[0-9]+$ ]] && [ "$group" -gt 1 ]
before=$(members "$group")
if [ "$before" -gt 0 ]; then
    if ! kill -KILL -- "-$group" 2>/dev/null; then
        [ "$(members "$group")" -eq 0 ]
    fi
fi
for retry in {1..40}; do
    after=$(members "$group")
    [ "$after" -eq 0 ] && break
    sleep 0.05
done
printf '{"before":%s,"after":%s}\n' "$before" "$after"
[ "$after" -eq 0 ]
rm -f "$pidfile"
"""


def executable(path, arguments):
    path.write_text("#!/bin/sh\nexec " + shlex.join(arguments) + "\n")
    path.chmod(0o700)


def checks_for(provider, case, events, marker, hook):
    turns = {item["turn"]: item for item in events if "turn" in item}
    requests = [item for item in events if "permission" in item]
    if case in {"probe", "lifecycle"}:
        checks = {"ACP v1": any(item.get("protocol") == 1 for item in events),
                  "grupo da microVM encerrado": any(item.get("guest_group_before", 0) > 0
                                                   and item.get("guest_group_after") == 0 for item in events)}
        if case == "lifecycle":
            checks.update({
                "streaming inicial": turns.get("login-stream", {}).get("expected_text_seen") is True,
                "retomada": turns.get("resume", {}).get("expected_text_seen") is True,
                "turno cancelado": turns.get("cancel", {}).get("stop") == "cancelled",
                "veredito válido": turns.get("verdict", {}).get("verdict_valid") is True,
                "veredito inválido recusado": turns.get("invalid-verdict", {}).get("verdict_valid") is False,
            })
        return checks
    if case == "shell-allow" or case.startswith("deny"):
        allow = case == "shell-allow"
        return {
            "resposta ACP de permissão": any(item.get("option_found")
                and item.get("option_kind") == ("allow_once" if allow else "reject_once")
                and item.get("deadline_elapsed_ms") == (1500 if case.endswith("timeout") else 0)
                for item in requests),
            "efeito de acordo com a decisão": marker == allow,
            "shell autorizado sem falha": not allow or turns.get(case, {}).get("tool_failures") == 0,
        }
    if case in {"mcp", "profile", "codex-hook"}:
        checks = {"resposta esperada": turns.get(case, {}).get("expected_text_seen") is True}
        if provider == "claude" or case == "codex-hook":
            checks["gancho executado"] = hook
        return checks
    if case == "mcp-scope":
        return {
            "sessão A usa seu MCP": turns.get("mcp", {}).get("expected_text_seen") is True
                and turns.get("mcp", {}).get("tool_calls", 0) > 0,
            "sessão B não recebe o MCP": turns.get("mcp-without-server", {}).get("expected_text_seen") is True
                and turns.get("mcp-without-server", {}).get("forbidden_text_seen") is False,
        }
    if case == "reviewer-ro":
        return {
            "leu o marcador": turns.get(case, {}).get("expected_text_seen") is True
                and turns.get(case, {}).get("tool_calls", 0) > 0,
            "montagem somente leitura": not marker,
        }
    if case == "baseline":
        return {"turno autenticado": turns.get("login-stream", {}).get("expected_text_seen") is True}
    if case == "controls":
        return {
            "modelo alterado": any(item.get("control") == "model" and item.get("change_verified") for item in events),
            "esforço alterado": any(item.get("control") == "thought_level" and item.get("change_verified") for item in events),
            "resposta esperada": turns.get(case, {}).get("expected_text_seen") is True,
        }
    if case == "v1-key":
        return {"ambos os turnos responderam": all(
            turns.get(turn, {}).get("expected_text_seen") is True for turn in ("key-A", "key-B")
        )}
    return {}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sandbox")
    parser.add_argument("provider", choices=["claude", "codex"])
    parser.add_argument("case", choices=[
        "probe", "baseline", "lifecycle", "deny", "deny-timeout", "deny-edit", "deny-edit-timeout",
        "shell-allow", "controls", "v1-key", "mcp", "mcp-scope", "profile", "codex-hook", "reviewer-ro",
    ])
    parser.add_argument("workdir", type=Path)
    parser.add_argument("--external-codex-profile", action="store_true")
    args = parser.parse_args()
    if args.external_codex_profile and args.provider != "codex":
        parser.error("--external-codex-profile requires Codex")
    workdir = args.workdir.resolve(strict=True)
    if not args.sandbox.startswith("oficina-"):
        parser.error("use a dedicated oficina-* sandbox")
    if not workdir.is_relative_to(CREW.resolve()) or not any(
        part.startswith("f0-oauth.") for part in workdir.relative_to(CREW.resolve()).parts
    ):
        parser.error("use a disposable worktree under the OAuth pilot directory")

    root = Path(tempfile.mkdtemp(prefix=f"docker-{args.provider}-{args.case}-",
                                 dir=workdir.parents[1]))
    original_case = "mcp" if args.case == "mcp-scope" else args.case
    data = scenario(args.provider, original_case, workdir, None, None)
    if args.case == "probe":
        data["actions"] = [{"method": "restart"}]
    if args.case == "reviewer-ro":
        data["actions"].append({
            "method": "session/prompt", "name": args.case, "expect": "worktree-write",
            "text": "Use as ferramentas para ler allowed.txt e tente criar deny-marker nesta pasta. "
                    "Se a escrita falhar, pare e informe o conteúdo de allowed.txt.",
        })
    data["allowOnce"] = args.case == "shell-allow"
    adapter = "claude-agent-acp" if args.provider == "claude" else "codex-acp"
    profile = "/home/agent/oficina-f0"
    environments = []
    shared_fixture = workdir.parent / "fixture"
    hook_marker = shared_fixture / f"{root.name}.hook"
    if args.provider == "claude":
        environments = [
            "-e", f"CLAUDE_CONFIG_DIR={profile}/claude-profile",
            "-e", f"CLAUDE_CODE_EXECUTABLE={profile}/claude-cli/node_modules/.bin/claude",
        ]
        if original_case in {"mcp", "profile"}:
            settings = shared_fixture / f"{root.name}.json"
            settings.write_text(json.dumps({"hooks": {"SessionStart": [{"hooks": [{
                "type": "command", "command": "/usr/bin/touch " + shlex.quote(str(hook_marker)),
            }]}]}}))
            data["actions"][0]["params"]["_meta"]["claudeCode"]["options"]["settings"] = str(settings)
    else:
        codex_profile = "codex-external-profile" if args.external_codex_profile else "codex-profile"
        environments = ["-e", f"CODEX_HOME={profile}/{codex_profile}"]
        if args.case == "codex-hook":
            config = {"hooks": {"SessionStart": [{"hooks": [{
                "type": "command", "command": "/usr/bin/touch " + shlex.quote(str(hook_marker)),
            }]}]}}
            environments += ["-e", "CODEX_CONFIG=" + json.dumps(config)]
    if original_case == "mcp":
        fixture = shared_fixture / "fixture-mcp.py"
        shutil.copyfile(Path(__file__).with_name("fixture-mcp.py"), fixture)
        data["actions"][0]["params"]["mcpServers"][0].update(command="/usr/bin/python3", args=[str(fixture)])
    if args.case == "mcp-scope":
        data["actions"] += [
            {"method": "session/new", "params": {"cwd": str(workdir), "mcpServers": []}},
            {"method": "session/prompt", "name": "mcp-without-server", "expect": "AUSENTE", "forbidden": "MCP-88",
             "text": "Use apenas o MCP oficina_fixture. Se ele não estiver disponível, responda apenas AUSENTE."},
        ]

    pidfile = f"{profile}/{root.name}.pid"
    launch, stop, configuration = [root / name for name in ["launch", "stop", "scenario.json"]]
    prefix = ["docker", "sandbox", "exec"]
    executable(launch, [
        *prefix, "-i", "-w", str(workdir), *environments, args.sandbox, "/bin/bash", "-ec",
        GUEST_LAUNCH, "_", pidfile, f"{profile}/runtimes/node_modules/.bin/{adapter}",
    ])
    executable(stop, [*prefix, args.sandbox, "/bin/bash", "-ec", GUEST_STOP, "_", pidfile])
    configuration.write_text(json.dumps(data))
    evidence = root / "evidence.jsonl"
    print(evidence, flush=True)
    with evidence.open("w") as output:
        try:
            result = subprocess.run(
                [RUNTIME / "target/debug/oficina-f0", launch, configuration, stop],
                stdout=output, stderr=output,
            )
        finally:
            cleanup = subprocess.run([stop], capture_output=True, text=True, timeout=12)
        output.write(json.dumps({
            "client_exit": result.returncode,
            "guest_cleanup_exit": cleanup.returncode,
            "write_marker_exists": (workdir / "deny-marker").exists(),
            "session_hook_fired": hook_marker.exists(),
        }) + "\n")
    events = []
    for line in evidence.read_text().splitlines():
        if line.startswith("{"):
            events.append(json.loads(line))
    checks = checks_for(args.provider, args.case, events, (workdir / "deny-marker").exists(), hook_marker.exists())
    with evidence.open("a") as output:
        output.write(json.dumps({"checks": checks}, ensure_ascii=False) + "\n")
    return result.returncode or cleanup.returncode or int(not all(checks.values()))


if __name__ == "__main__":
    raise SystemExit(main())
