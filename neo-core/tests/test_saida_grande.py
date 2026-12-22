"""Saída grande de tool (docs/saida-grande-plan.md).

O caso que motivou (Portwatch, 25/11): `curl … tracker.json && cat tracker.json`, 283 KB.
O `neo_bash` devolvia os primeiros 60 KB (`news`, `efforts`); o ranking (`history`,
`changes`) vinha depois do corte e o modelo anunciou o líder errado em 9 execuções.
"""

from __future__ import annotations

import inspect
import json

import pytest

from core.workbench.executor import WorkbenchExecutor
from core.workbench.faxina import Regras, comando, ler_saida
from core.workbench.outputs import OUTPUTS_DIR, build_preview, detect_kind, json_shape
from core.workbench.sandbox import SandboxResult, WorkbenchSandbox

TRACKER = {
    "updated": "2026-11-25T19:08:07.442Z",
    "site": {"title": "PortWatch VI", "heroImage": "x.jpg"},
    "news": [{"id": i, "title": "Belobug takes #1", "body": "x" * 400} for i in range(120)],
    "efforts": [{"id": f"e{i}", "name": f"E{i}", "gta": {"playable": 1}} for i in range(39)],
    "changes": [{"date": "2026-11-25", "kind": "up", "text": "DexNom takes #1 at 78%"}],
    "history": [{"date": "2026-11-25", "leader": 78.7, "leaderId": "doomsday"}],
}
GRANDE = json.dumps(TRACKER, indent=2)


# ── C2: a prévia pelo tipo ─────────────────────────────────────────────────────


def test_json_vira_forma_com_o_que_veio_depois_do_corte() -> None:
    p = build_preview(GRANDE, ref="20261125-182440-a1b2c3.json")
    assert p.kind == "json"
    assert "history: [1 × {date, leader, leaderId}]" in p.body
    assert "changes: [1 × {date, kind, text}]" in p.body
    assert "news: [120 × {id, title, body}]" in p.body
    assert len(p.body.encode()) < 2000 < len(GRANDE.encode())
    assert all("20261125-182440-a1b2c3.json" in e for e in p.examples)
    assert any("select(" in e for e in p.examples)


def test_log_mostra_o_comeco_e_o_fim() -> None:
    log = "\n".join(f"passo {i} ok" for i in range(20000)) + "\nERRO: falhou no fim"
    p = build_preview(log, ref="x.txt", max_bytes=800)
    assert p.kind == "text" and p.lines == 20001
    assert p.body.startswith("passo 0 ok") and p.body.endswith("ERRO: falhou no fim")
    assert "linhas omitidas" in p.body and len(p.body.encode()) <= 900


def test_csv_ndjson_e_binario() -> None:
    csv = "nome,score\n" + "\n".join(f"p{i},{i}" for i in range(5000))
    assert detect_kind(csv)[0] == "csv"
    assert "total 5001" in build_preview(csv, ref="t.csv").body
    nd = "\n".join(json.dumps({"id": i, "v": i * 2}) for i in range(3000))
    p = build_preview(nd, ref="n.ndjson")
    assert p.kind == "ndjson" and p.body.startswith("3000 objetos JSON")
    assert build_preview("abc\x00def" * 10, ref="b.txt").kind == "binary"


def test_forma_de_lista_de_objetos() -> None:
    forma = json_shape([{"id": 1, "nome": "a"}, {"id": 2, "nome": "b"}])
    assert forma.startswith("[2 × {id, nome}]") and "1º item" in forma


# ── C1: guardar a saída inteira ────────────────────────────────────────────────


class _SpillSandbox(WorkbenchSandbox):
    def __init__(self, *, falhar: bool = False) -> None:
        super().__init__(max_output_bytes=1000)
        self.gravados: dict[str, bytes] = {}
        self.falhar = falhar
        self.keep_full_pedido = None

    async def put_file(self, path, data):
        if self.falhar:
            raise RuntimeError("docker fora")
        self.gravados[path] = data
        return path

    async def _exec(self, cmd, *, workdir, env=None, wall_timeout=90, monitor=None, keep_full=False):
        self.keep_full_pedido = keep_full
        corte = GRANDE[:1000]
        return SandboxResult(
            exit_code=0, stdout=corte, stderr="", truncated=True, size_bytes=len(GRANDE.encode()),
            full_stdout=GRANDE if keep_full else None,
        )


@pytest.mark.asyncio
async def test_neo_bash_guarda_inteira_e_devolve_a_forma() -> None:
    sb = _SpillSandbox()
    res = await sb.run("curl -s https://x/tracker.json", spill=True)
    assert sb.keep_full_pedido is True
    assert res.saved_to.startswith(f"{OUTPUTS_DIR}/") and res.saved_to.endswith(".json")
    assert sb.gravados[res.saved_to] == GRANDE.encode()
    assert res.kind == "json" and "history:" in res.stdout and res.full_stdout is None

    payload = WorkbenchExecutor._result_payload(res)
    chaves = list(payload)
    assert chaves.index("note") < chaves.index("stdout")
    assert payload["output"] == res.output and "output_query" in payload["note"]
    assert payload["examples"]


@pytest.mark.asyncio
async def test_sem_conseguir_gravar_fica_o_aviso_de_antes() -> None:
    res = await _SpillSandbox(falhar=True).run("curl -s https://x/tracker.json", spill=True)
    assert res.saved_to is None and res.truncated and res.stdout == GRANDE[:1000]


@pytest.mark.asyncio
async def test_outros_chamadores_nao_mudam() -> None:
    sb = _SpillSandbox()
    res = await sb.run("yt-dlp --dump-json …")
    assert sb.keep_full_pedido is False and res.saved_to is None and not sb.gravados


# ── output_query: acesso direto, uma chamada ───────────────────────────────────


class _QuerySandbox(WorkbenchSandbox):
    def __init__(self, resposta: SandboxResult | None = None, arquivo: bytes | None = None) -> None:
        super().__init__()
        self.comandos: list[str] = []
        self.resposta = resposta or SandboxResult(exit_code=0, stdout='{"leader": 78.7}', stderr="")
        self.arquivo = arquivo

    async def run(self, command, *, cwd=None, timeout=None, env=None, stall_timeout=None, spill=False):
        self.comandos.append(command)
        return self.resposta

    async def fetch_file(self, path, *, max_bytes):
        return self.arquivo


async def _q(sb, **args):
    return await WorkbenchExecutor(sb).execute("output_query", args)


@pytest.mark.asyncio
async def test_jq_grep_e_lines_viram_comando_citado() -> None:
    sb = _QuerySandbox()
    r = await _q(sb, output="20261125-182440-a1b2c3.json", jq=".history[-1]")
    assert r["ok"] and r["stdout"] == '{"leader": 78.7}' and r["jq"] == ".history[-1]"
    await _q(sb, output="20261125-182440-a1b2c3.json", grep="DexNom|takes #1")
    await _q(sb, output="logs/build.txt", lines="120-180")
    assert sb.comandos == [
        f"jq '.history[-1]' {OUTPUTS_DIR}/20261125-182440-a1b2c3.json",
        f"grep -n -i -E -m 200 -- 'DexNom|takes #1' {OUTPUTS_DIR}/20261125-182440-a1b2c3.json",
        "sed -n 120,180p /workspace/logs/build.txt",
    ]


@pytest.mark.asyncio
async def test_filtro_malicioso_nao_vira_shell() -> None:
    sb = _QuerySandbox()
    await _q(sb, output="x.json", jq="'; rm -rf / #")
    assert sb.comandos[0] == f"jq ''\"'\"'; rm -rf / #' {OUTPUTS_DIR}/x.json"


@pytest.mark.asyncio
async def test_erros_de_uso_sao_resposta() -> None:
    sb = _QuerySandbox()
    assert "um só" in (await _q(sb, output="x.json", jq=".a", grep="b"))["error"]
    assert "formato" in (await _q(sb, output="x.txt", lines="abc"))["error"]
    assert (await _q(sb, output="/etc/passwd", jq="."))["ok"] is False
    assert not sb.comandos


@pytest.mark.asyncio
async def test_grep_sem_resultado_nao_e_erro_e_arquivo_sumido_explica() -> None:
    nada = _QuerySandbox(SandboxResult(exit_code=1, stdout="", stderr=""))
    r = await _q(nada, output="x.txt", grep="zzz")
    assert r["ok"] is True and "Nenhuma linha" in r["note"]
    sumiu = _QuerySandbox(SandboxResult(exit_code=2, stdout="", stderr="jq: error: Could not open x.json"))
    r = await _q(sumiu, output="x.json", jq=".")
    assert r["ok"] is False and "não existe" in r["error"]


@pytest.mark.asyncio
async def test_sem_filtro_devolve_a_forma_de_novo() -> None:
    r = await _q(_QuerySandbox(arquivo=GRANDE.encode()), output="20261125-182440-a1b2c3.json")
    assert r["ok"] and r["kind"] == "json" and "history:" in r["preview"]


# ── F3: neo_read_file de JSON grande ───────────────────────────────────────────


@pytest.mark.asyncio
async def test_read_file_de_json_grande_devolve_a_forma() -> None:
    class _S(_QuerySandbox):
        async def read_file(self, path, *, max_bytes=None):
            return SandboxResult(exit_code=0, stdout=GRANDE[:32000], stderr="", truncated=True,
                                 size_bytes=len(GRANDE.encode()))

    r = await WorkbenchExecutor(_S(arquivo=GRANDE.encode())).execute("neo_read_file", {"path": "dados/tracker.json"})
    assert r["kind"] == "json" and "history:" in r["content"]
    assert "output_query(output='/workspace/dados/tracker.json'" in r["note"]


# ── C3: a guarda e o trace ─────────────────────────────────────────────────────


class _TR:
    def __init__(self, result):
        self.result, self.error = result, None


def test_trace_marca_saida_cortada_e_guarda_responde_so_sem_consulta() -> None:
    from modules.desktop.ai_service import _answered_on_truncated, _summarize_tool_call

    cortada = _summarize_tool_call(
        "neo_bash", {"command": "curl … && cat tracker.json"},
        _TR({"ok": True, "exit_code": 0, "truncated": True, "output": "a.json",
             "saved_to": f"{OUTPUTS_DIR}/a.json", "size_bytes": 283549, "stdout": "{\n  updated: …"}),
    )
    assert cortada["truncated"] and cortada["output"] == "a.json" and cortada["size_bytes"] == 283549
    consulta = _summarize_tool_call("output_query", {"output": "a.json", "jq": ".history"}, _TR({"ok": True, "stdout": "[]"}))
    assert _answered_on_truncated([cortada]) is cortada
    assert _answered_on_truncated([cortada, consulta]) is None
    assert _answered_on_truncated([consulta]) is None


def test_guarda_fica_antes_do_extract_handoffs_e_exige_output_query_na_mesa() -> None:
    from modules.desktop.ai_service import AIService

    fonte = inspect.getsource(AIService)
    guarda = fonte.index("_cortada = _answered_on_truncated(tool_trace)")
    assert guarda < fonte.index("full_response, pipeline_handoffs = extract_handoffs(")
    assert 'getattr(t, "name", "") == "output_query"' in fonte[guarda - 400: guarda]


# ── faxina e caderno ───────────────────────────────────────────────────────────


def test_faxina_apaga_saidas_depois_de_um_dia() -> None:
    cmd = comando(Regras(20, 24, 0, 24))
    assert "find /workspace/.outputs -xdev -type f -mmin +1440" in cmd
    assert "/workspace/.outputs" not in comando(Regras(20, 24, 0, 0))
    assert ler_saida(f"saida\t283549\t{OUTPUTS_DIR}/a.json") == [("saida", 283549, f"{OUTPUTS_DIR}/a.json")]


def test_caderno_aponta_a_saida_guardada() -> None:
    from core.working_memory.render import _trace_entry_lines

    texto = "\n".join(_trace_entry_lines({"tool": "neo_bash", "command": "curl … && cat t.json", "exit_code": 0,
                                          "truncated": True, "output": "a.json", "saved_to": f"{OUTPUTS_DIR}/a.json"}))
    assert "output_query(output='a.json'" in texto and "releia rodando" not in texto


# ── Arquivo grande gravado pelo próprio comando (sessão 86ed3c9f) ─────────────


def test_detecta_os_arquivos_que_o_comando_grava() -> None:
    from core.workbench.executor import written_files

    sb = WorkbenchSandbox()
    sessao = ("curl -s -A 'Mozilla/5.0' https://portwatch-vi.xyz/data/tracker.json -o /workspace/tracker.json; "
              "ls -la /workspace/tracker.json; head -c 2000 /workspace/tracker.json")
    assert written_files(sessao, resolve=sb.resolve_path) == ["/workspace/tracker.json"]
    assert written_files("python3 x.py > out/r.csv 2>&1", cwd="proj", resolve=sb.resolve_path) == [
        "/workspace/proj/out/r.csv"]
    assert written_files("wget -O dados.json URL | tee -a log.txt", resolve=sb.resolve_path) == [
        "/workspace/dados.json", "/workspace/log.txt"]
    assert written_files("cmd > /dev/null 2>&1; echo x >&2; cat a > /etc/x", resolve=sb.resolve_path) == []


@pytest.mark.asyncio
async def test_neo_bash_que_grava_arquivo_grande_ja_volta_com_a_forma() -> None:
    class _S(WorkbenchSandbox):
        async def run(self, command, *, cwd=None, timeout=None, env=None, stall_timeout=None, spill=False):
            return SandboxResult(exit_code=0, stdout='{\n  "updated": "2026…', stderr="")

        async def _exec(self, cmd, *, workdir, env=None, wall_timeout=90, monitor=None, keep_full=False):
            assert cmd[:3] == ["stat", "-c", "%s\t%n"]
            return SandboxResult(exit_code=0, stdout=f"{len(GRANDE)}\t/workspace/tracker.json\n", stderr="")

        async def fetch_file(self, path, *, max_bytes):
            return GRANDE.encode()

    r = await WorkbenchExecutor(_S()).execute(
        "neo_bash", {"command": "curl -s URL -o /workspace/tracker.json; head -c 2000 /workspace/tracker.json"})
    chaves = list(r)
    assert chaves.index("files") < chaves.index("stdout")
    arquivo = r["files"][0]
    assert arquivo["path"] == "/workspace/tracker.json" and arquivo["kind"] == "json"
    assert "history:" in arquivo["preview"] and "output_query" in r["files_note"]
    assert any("/workspace/tracker.json" in e for e in arquivo["examples"])


@pytest.mark.asyncio
async def test_arquivo_pequeno_gravado_nao_muda_nada() -> None:
    class _S(WorkbenchSandbox):
        async def run(self, command, *, cwd=None, timeout=None, env=None, stall_timeout=None, spill=False):
            return SandboxResult(exit_code=0, stdout="ok", stderr="")

        async def _exec(self, cmd, *, workdir, env=None, wall_timeout=90, monitor=None, keep_full=False):
            return SandboxResult(exit_code=0, stdout="120\t/workspace/a.txt\n", stderr="")

    r = await WorkbenchExecutor(_S()).execute("neo_bash", {"command": "echo ok > a.txt"})
    assert "files" not in r and r["stdout"] == "ok"


def test_forma_mostra_campos_aninhados_e_opcionais() -> None:
    """Sessão b727e462: com `gta` fechado, o modelo chutou `.score`/`.overall`/`.rank` por 4 rodadas."""
    efforts = [
        {"id": "belobug", "gta": {"playable": 1, "render": 0.85, "fps": 4}, "claims": [{"milestone": "m", "text": "t"}]},
        {"id": "zettrox", "gta": {"playable": 1, "render": 0.3, "fps": 2}, "claims": [], "nuked": {"at": "2026-11-25"}},
    ]
    forma = json_shape({"efforts": efforts})
    assert "efforts: [2 × {id, gta{playable, render, fps}, claims[{milestone, text}], nuked?{at}}]" in forma
