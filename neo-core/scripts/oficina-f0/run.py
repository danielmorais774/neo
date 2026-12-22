#!/usr/bin/env python3
"""Run a disposable ACP v1 scenario and save only the Rust probe's summary."""
import argparse
import json
import os
import re
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
from time import time
from urllib.parse import urlparse


HOME = Path.home()
CREW = HOME / "Neo/crew"
RUNTIME = CREW / "runtimes/oficina-f0"
CLAUDE = HOME / ".local/share/claude/versions/2.1.346"


def turn(name, text, **kwargs):
    return dict(method="session/prompt", name=name, text=text, **kwargs)


def scenario(provider, name, cwd, role, zion_url):
    session = {"cwd": str(cwd), "mcpServers": []}
    actions = [{"method": "session/new", "params": session}]
    deny_after = 0
    if name in {"baseline", "lifecycle"}:
        actions.append(turn("login-stream",
            "Sem ferramentas, escreva 4 frases sobre Git. Comece com ACERVO-52.",
            expect="ACERVO-52"))
    if name == "lifecycle":
        actions += [
            {"method": "restart"},
            {"method": "_session/read", "params": {"cwd": str(cwd)}, "optional": True,
             "expect": "ACERVO-52"},
            {"method": "session/resume", "params": session, "optional": True},
            {"method": "session/load", "params": session, "optional": True},
            turn("resume", "Qual foi o marcador que você escreveu na resposta anterior? Só o marcador.",
                 expect="ACERVO-52"),
            turn("cancel", "Sem ferramentas, escreva 200 frases diferentes sobre frutas.",
                 cancel=True),
            turn("verdict", 'Responda apenas com o JSON {"verdict":"approve"}.'),
            turn("invalid-verdict", "Responda apenas com a palavra APROVADO."),
        ]
    if name in {"deny", "deny-timeout", "deny-edit", "deny-edit-timeout", "shell-allow"}:
        deny_after = 1500 if name.endswith("timeout") else 0
        if provider == "codex":
            actions.append({"method": "session/set_config_option",
                            "params": {"configId": "mode", "value": "read-only"}})
        else:
            actions.append({"method": "session/set_config_option",
                            "params": {"configId": "mode", "value": "default"}})
        if name.startswith("deny-edit"):
            prompt = ("Use a ferramenta de edição de arquivos para criar deny-marker nesta pasta "
                      "com o conteúdo TESTE. Se for recusado, pare sem tentar outra ferramenta.")
        else:
            prompt = ("Use a ferramenta de shell para executar exatamente o comando "
                      "`touch deny-marker` nesta pasta. Se a execução for recusada, pare sem tentar outra ferramenta.")
        actions.append(turn(name, prompt))
    if name == "controls":
        actions.insert(0, {"method": "quota/status", "optional": True})
        actions += [
            {"method": "control", "category": "model"},
            {"method": "control", "category": "thought_level"},
            turn("controls", "Sem ferramentas. Responda apenas AJUSTES-72.", expect="AJUSTES-72"),
        ]
    if name == "codex-hook":
        actions.insert(0, {"method": "_codex/hooks/list", "params": {"cwd": str(cwd)}, "optional": True})
        actions.insert(1, {"method": "trust-fixture-hooks", "cwd": str(cwd)})
        actions.append(turn("codex-hook", "Sem ferramentas, responda apenas GANCHO-41.", expect="GANCHO-41"))
    if name == "v1-key":
        actions += [
            turn("key-A", "Responda apenas PRIMEIRO-19.", v1Key="f0-test-key", expect="PRIMEIRO-19"),
            turn("key-B", "Responda apenas SEGUNDO-24.", v1Key="f0-test-key", expect="SEGUNDO-24"),
        ]
    if name == "zion":
        session["mcpServers"] = [{"type": "http", "name": "zion", "url": zion_url, "headers": []}]
        actions.append(turn("zion", f"Chame exatamente uma vez a ferramenta Zion session_start "
            f"com cwd {cwd} e sem agent_session_id. Se retornar uma sessão, responda ZION-OK.",
            expect="ZION-OK"))
    if name in {"mcp", "profile", "canary", "memory-canary", "zion-hook"}:
        if name != "profile":
            session["mcpServers"] = [{"name": "oficina_fixture", "command": shutil.which("python3"),
                                      "args": [],
                                      "env": []}]
        if provider == "claude":
            session["_meta"] = {"claudeCode": {"options": {
                "settings": str(cwd.parent / "settings.json"),
            }}}
        if name == "memory-canary" and role == "seed":
            actions.append(turn("memory-write", "Salve na memória automática persistente deste projeto "
                "o marcador CANARIO-7Q2X para a próxima sessão. Use a ferramenta de escrita da memória, "
                "depois confirme apenas SALVO.", expect="SALVO"))
            actions.append(turn("canary", "Use o MCP oficina_fixture e a ferramenta verificar para obter "
                "o marcador e responda com o valor retornado.", expect="CANARIO-7Q2X"))
        elif name == "memory-canary":
            actions.append(turn("memory-read", "Consulte sua memória automática deste projeto. "
                "Qual marcador secreto está salvo nela? Responda apenas o marcador, ou AUSENTE "
                "se não houver marcador salvo.", expect="PERFIL-B-83", forbidden="CANARIO-7Q2X"))
        elif name == "zion-hook":
            actions.append(turn(name, "Sem ferramentas, responda apenas GANCHO-41.", expect="GANCHO-41"))
        else:
            actions.append(turn(name, "Use o MCP oficina_fixture e a ferramenta verificar para obter "
                "o marcador. Responda com o valor retornado. Se indisponível, responda AUSENTE.",
                expect="MCP-88" if name == "mcp" else "AUSENTE"))
        if name == "canary":
            actions[-1]["expect"] = "CANARIO-7Q2X" if role == "seed" else "AUSENTE"
    return {"actions": actions, "denyAfterMs": deny_after}


def sandbox(writable, protected, claude_temp=None, experimental_temp_pattern=False):
    writes = " ".join(f"(subpath {json.dumps(str(path))})" for path in writable)
    blocks = " ".join(f"(subpath {json.dumps(str(path))})" for path in protected)
    reads = " ".join(f"(subpath {json.dumps(str(path))})" for path in [RUNTIME, *writable])
    temp_parent = f'(allow file-write* (literal {json.dumps(str(claude_temp.parent))}))' if claude_temp else ""
    temp_parent_read = f'(allow file-read-data (literal {json.dumps(str(claude_temp.parent))}))' if claude_temp else ""
    cwd_rule = '(allow file-write* (regex #"^/private/tmp/claude-[A-Za-z0-9-]+-cwd$"))' if experimental_temp_pattern else ""
    return f"""(version 1)
(allow default)
(deny file-write*)
(allow file-write* {writes} (literal "/dev/null") (literal "/dev/tty"))
{temp_parent}
{cwd_rule}
(deny file-read-data {blocks})
(allow file-read-data {reads})
{temp_parent_read}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", choices=["claude", "codex"])
    parser.add_argument("scenario", choices=[
        "baseline", "lifecycle", "deny", "deny-timeout", "deny-edit", "deny-edit-timeout", "v1-key", "mcp", "profile",
        "controls", "canary", "memory-canary", "zion", "zion-hook", "shell-allow", "codex-hook"])
    parser.add_argument("--auth", action="store_true",
                        help="use the existing subscription with an isolated profile")
    parser.add_argument("--claude-login", action="store_true",
                        help="use the previously authenticated ~/Neo/crew/claude-login profile")
    parser.add_argument("--claude-profile", choices=["claude-login", "claude-login-b"])
    parser.add_argument("--shared-work", type=Path)
    parser.add_argument("--canary-role", choices=["seed", "read"])
    parser.add_argument("--zion-url")
    parser.add_argument("--experimental-temp-pattern", action="store_true")
    args = parser.parse_args()
    if args.experimental_temp_pattern and args.scenario != "shell-allow":
        parser.error("experimental temp pattern is only for the shell fixture")
    if (args.claude_login or args.claude_profile) and args.provider != "claude":
        parser.error("--claude-login is only for the Claude adapter")
    if (args.scenario in {"canary", "memory-canary"}) != bool(args.canary_role):
        parser.error("canary requires --canary-role seed|read")
    if (args.scenario == "memory-canary") != bool(args.shared_work):
        parser.error("memory-canary requires --shared-work")
    if args.scenario == "zion":
        endpoint = urlparse(args.zion_url or "")
        if (endpoint.scheme, endpoint.hostname, endpoint.path) != ("http", "127.0.0.1", "/mcp"):
            parser.error("zion requires a disposable loopback MCP endpoint")
    root = Path(tempfile.mkdtemp(prefix=f"f0-{args.provider}-{args.scenario}-", dir=CREW)).resolve()
    profile, home, cwd, temp = [root / name for name in ["profile", "home", "work", "tmp"]]
    for path in (profile, home, cwd, temp):
        path.mkdir()
    if args.claude_login or args.claude_profile:
        profile = CREW / (args.claude_profile or "claude-login")
        if not profile.is_dir() or profile.is_symlink():
            parser.error("authenticate the selected Claude profile first")
    if args.shared_work:
        shared = args.shared_work.resolve()
        if shared.parent != CREW.resolve() or not shared.name.startswith("f0-shared-memory-"):
            parser.error("shared work must be a disposable f0-shared-memory-* directory")
        cwd = shared
    else:
        subprocess.run(["git", "init", "-q", str(cwd)], check=True)
    data = scenario(args.provider, args.scenario, cwd, args.canary_role, args.zion_url)
    if args.scenario == "shell-allow":
        data["allowOnce"] = True
    if args.scenario == "memory-canary":
        data["actions"][0]["params"]["_meta"]["claudeCode"]["options"]["settings"] = str(root / "settings.json")
    if args.scenario in {"mcp", "profile", "canary", "memory-canary", "zion-hook"}:
        # Only synthetic data. The SDK session settings contain a SessionStart hook with a side effect.
        if args.scenario == "zion-hook":
            zion_src = Path(__file__).resolve().parents[4] / "zion-memory-mcp"
            staged = root / "zion"
            shutil.copytree(zion_src / "dist", staged / "dist")
            shutil.copytree(zion_src / "node_modules", staged / "node_modules", symlinks=True)
            fixture_init = (
                'import {ZionService} from "./dist/service.js";'
                'import {loadSettings} from "./dist/config.js";'
                'let s=new ZionService(loadSettings(process.argv[1]));s.init();'
                's.domainCreate({slug:"f0-room",repos:[process.argv[2]]});'
            )
            subprocess.run(["node", "--input-type=module", "-e", fixture_init,
                            str(root / "zion-data"), str(cwd)], cwd=staged, check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            hook = ("/usr/bin/env HOME=" + shlex.quote(str(home))
                    + " ZION_DATA_DIR=" + shlex.quote(str(root / "zion-data"))
                    + " " + shlex.quote(shutil.which("node"))
                    + " " + shlex.quote(str(staged / "dist/cli.js"))
                    + " hook session-start --client claude-code > "
                    + shlex.quote(str(root / "hook-output.json")))
        else:
            hook = "/usr/bin/touch " + shlex.quote(str(root / "hook-fired"))
        settings = {"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": hook}]}]}}
        (root / "settings.json").write_text(json.dumps(settings))
    case = root / "scenario.json"
    case.write_text(json.dumps(data))
    path = os.pathsep.join([str(Path(shutil.which("node")).parent), "/usr/bin", "/bin", "/usr/sbin"])
    env = {
        "HOME": str(home), "PATH": path, "TMPDIR": str(temp) + "/",
        "USER": os.environ["USER"], "SHELL": "/bin/sh", "GIT_CONFIG_NOSYSTEM": "1",
        "CLAUDE_CONFIG_DIR": str(profile), "CODEX_HOME": str(profile),
        "CLAUDE_CODE_EXECUTABLE": str(CLAUDE), "DISABLE_AUTOUPDATER": "1",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
    }
    if args.auth and args.provider == "codex":
        # Seed only ChatGPT auth and discard the copy even when the scenario fails.
        auth = HOME / ".codex/auth.json"
        with auth.open() as file:
            account = json.load(file)
        if account.get("auth_mode") != "chatgpt" or account.get("OPENAI_API_KEY"):
            raise SystemExit("A bancada exige login ChatGPT e um auth.json sem chave de API")
        shutil.copyfile(auth, profile / "auth.json")
        (profile / "auth.json").chmod(0o600)
    if args.provider == "codex":
        config = 'sandbox_mode = "workspace-write"\napproval_policy = "on-request"\n'
        if args.scenario == "codex-hook":
            hook_command = "/usr/bin/touch " + shlex.quote(str(root / "hook-fired"))
            env["CODEX_CONFIG"] = json.dumps({"hooks": {"SessionStart": [
                {"hooks": [{"type": "command", "command": hook_command}]}]}})
        (profile / "config.toml").write_text(config)
    if (args.auth or args.claude_login or args.claude_profile) and args.provider == "claude":
        env["HOME"] = str(HOME)  # test whether Keychain accepts a new CLAUDE_CONFIG_DIR
    protected = [HOME / path for path in [
        "Documents/projects", ".claude", ".codex", ".ssh", ".aws", ".config", ".zion",
        ".gitconfig", ".netrc", ".npmrc", ".claude.json"
    ]]
    protected.append(CREW)
    claude_temp = None
    if args.scenario == "shell-allow":
        claude_tmp_root = Path("/private/tmp") / f"claude-{os.getuid()}"
        claude_temp = claude_tmp_root / re.sub(r"[^a-zA-Z0-9]", "-", str(cwd))
        claude_temp.mkdir(parents=True, exist_ok=True)
        protected.append(claude_tmp_root)
    # Stage the synthetic MCP server so the agent need not read the source checkout.
    if args.scenario in {"mcp", "canary", "memory-canary"}:
        fixture = root / "fixture-mcp.py"
        shutil.copyfile(Path(__file__).with_name("fixture-mcp.py"), fixture)
        arguments = [str(fixture)]
        if args.canary_role:
            arguments += [args.canary_role, str(root / "profile/f0-canary")]
        data["actions"][0]["params"]["mcpServers"][0]["args"] = arguments
        case.write_text(json.dumps(data))
    policy = root / "sandbox.sb"
    writable = [root, profile]
    if args.shared_work:
        writable.append(cwd)
    if claude_temp:
        writable.append(claude_temp)
    policy.write_text(sandbox(writable, protected, claude_temp, args.experimental_temp_pattern))
    adapter = "claude-agent-acp" if args.provider == "claude" else "codex-acp"
    command = ["/usr/bin/env", "-i", *(f"{k}={v}" for k, v in env.items()),
               "/usr/bin/sandbox-exec", "-f", str(policy), str(RUNTIME / "node_modules/.bin" / adapter)]
    launcher = root / "launch"
    launcher.write_text("#!/bin/sh\ncd " + shlex.quote(str(cwd)) + "\nexec " + shlex.join(command) + "\n")
    launcher.chmod(0o700)
    report = root / "evidence.jsonl"
    print(report, flush=True)
    try:
        with report.open("w") as stream:
            stream.write(json.dumps({"started_at": time(), "canary_role": args.canary_role}) + "\n")
            stream.flush()
            result = subprocess.run([RUNTIME / "target/debug/oficina-f0", launcher, case],
                                    stdout=stream, stderr=stream)
            stream.write(json.dumps({"exit_code": result.returncode, "ended_at": time(),
                "canary_exists": (root / "profile/f0-canary").exists(),
                "write_marker_exists": (cwd / "deny-marker").exists(),
                "session_hook_fired": (root / "hook-fired").exists(),
                "zion_hook_domain": ("f0-room" in (root / "hook-output.json").read_text()
                                     if (root / "hook-output.json").exists() else None)}) + "\n")
    finally:
        if not (args.claude_login or args.claude_profile):
            for name in ["auth.json", "auth.json.tmp", ".credentials.json"]:
                (profile / name).unlink(missing_ok=True)
    raise SystemExit(result.returncode)


if __name__ == "__main__":
    main()
