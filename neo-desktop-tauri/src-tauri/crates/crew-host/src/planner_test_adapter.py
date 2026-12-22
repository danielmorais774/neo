"""Deterministic ACP peer for the Planner host test. No live provider or Zion."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from uuid import uuid4


def send(**message):
    print(json.dumps({"jsonrpc": "2.0", **message}), flush=True)


session = str(uuid4())
mode = None
for line in sys.stdin:
    message = json.loads(line)
    params = message["params"]
    method = message["method"]
    result = {}
    if method == "initialize":
        result["protocolVersion"] = 1
    elif method == "session/new":
        assert not params["mcpServers"]
        result["sessionId"] = session
    elif method == "session/set_config_option":
        mode = params["value"]
        result["configOptions"] = [{"id": "mode", "currentValue": params["value"]}]
        if params.get("additionalDirectories") and any(Path(item, ".git").is_file()
                                                      for item in params["additionalDirectories"]):
            assert params["_meta"]["claudeCode"]["options"]["sandbox"]["filesystem"]["allowWrite"] == [
                params["cwd"], *params["additionalDirectories"],
            ]
    elif method == "session/prompt":
        prompt = params["prompt"][0]["text"]
        path = Path("answer.txt")
        if "Implemente somente o acordo" in prompt:
            assert path.read_text() == "base\n"
            if "CODEX_HOME" in os.environ:
                policy = (Path(os.environ["CODEX_HOME"]) / "config.toml").read_text()
                assert mode == "permission-profile:oficina-write" and "enabled = false" in policy
            path.write_text("correto\n")
            answer = "Correção escrita."
        elif "Revise exclusivamente o commit" in prompt and "Referência do ticket:" in prompt:
            head = re.search(r"head_sha deve ser ([a-f0-9]+)", prompt)[1]
            assert path.read_text() == "correto\n" and "+correto" in Path("../.oficina.diff").read_text()
            assert not Path(".git").exists()
            answer = json.dumps({"verdict": "approve", "head_sha": head, "changes": [],
                                 "criteria": {"C1": "Diff e verificação confirmam answer.txt."}})
        elif "CODEX_HOME" in os.environ:
            if Path("../.oficina.diff").is_file():
                coordinated = "Revise toda a composição entregue:" in prompt
                if coordinated:
                    head = re.search(r"head_sha deve ser ([a-f0-9]+)", prompt)[1]
                    assert Path("../.oficina.diff").read_text().count("+correto") == 2
                    assert Path("../reference/reference.txt").read_text() == "correto\n"
                    assert not Path("../reference/.git").exists()
                else:
                    head = re.search(r"Revise exclusivamente o commit ([a-f0-9]+)", prompt)[1]
                    assert "+correto" in Path("../.oficina.diff").read_text()
                    assert Path("../reference/reference.txt").read_text() == "referência fixada\n"
                assert not Path(".git").exists()
                policy = (Path(os.environ["CODEX_HOME"]) / "config.toml").read_text()
                assert '":root" = "deny"' in policy and '":minimal" = "read"' in policy
            else:
                head = subprocess.check_output(["/usr/bin/git", "rev-parse", "HEAD"], text=True).strip()
            assert head in prompt and path.read_text() == "correto\n"
            answer = json.dumps({
                "verdict": "approve", "head_sha": head, "changes": [],
                "criteria": {"C1": "answer.txt contém o valor conferido pela suíte"},
            })
        else:
            assert "Corrija answer.txt" in prompt
            secondary = Path("../reference/reference.txt")
            if Path("../reference/.git").is_file():
                assert "Worktree de edição:" in prompt and path.read_text() == "correto\n"
                path = secondary
            assert path.read_text() == "errado\n"
            path.write_text("correto\n")
            answer = "Correção escrita no worktree isolado."
        send(method="session/update", params={
            "sessionId": session, "update": {
                "sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": answer},
            },
        })
        result["stopReason"] = "end_turn"
    send(id=message["id"], result=result)
