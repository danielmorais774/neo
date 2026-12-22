"""Progresso do turno depois de uma ida ao Mac (F0 de docs/progresso-na-retomada-plan.md).

fai_20261207_sgj5, session-72e2a568, interação 5: o Neo achou o índice do Codex e
leu o esquema SQLite. Depois alternou releituras do caderno com variações de
script que devolviam os mesmos dados. Foram 28 rodadas, nove `wm_read` executadas,
seis duplicatas barradas e nove comandos (o Mac rodou oito). O laço cognitivo
zera a memória de chamadas (`seen`) a cada retomada, e a guarda de quase repetição
do shell não enxerga o que um script consulta.

O replay roda o código real de ponta a ponta, menos o LLM e o Mac:

* o laço cognitivo (`_run_cognitive_tool_loop`) com um modelo que segue um roteiro;
* `ClientActuationRequested` → `_emit_client_actuation` (tetos, comando repetido,
  quase repetido, estado de retomada) → card → `_resume_after_command`;
* a retomada volta ao laço com as mensagens que o `_handle_direct_response` monta
  para ela: o pedido e o transcript dos passos (`_render_actuation_steps`). Esta é
  a única parte imitada; a ligação dos passos com o laço dentro do handler tem
  teste próprio na F1.

Antes da F1 o incidente só parava no teto de leituras do Mac (28 rodadas, 12
comandos, 11 `wm_read`), a releitura sem escrita rodava de novo e a segunda consulta
de "lista e lê" era empurrada como quase repetida. ``pytest -s`` imprime a régua.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

import pytest

from modules.desktop import ai_service as mod
from modules.desktop.ai_service import (
    AIService,
    AIServiceResponse,
    ClientActuationRequested,
    IntentType,
    _AVISO_FIM_DAS_RODADAS,
    _mac_mudou_no_turno,
    _render_actuation_steps,
)
from modules.desktop.tools import DESKTOP_TOOLS
from modules.working_memory.tools import WORKING_MEMORY_TOOLS
from shared import ToolCall, ToolResult
from shared.types import Message, MessageRole

from tests.test_actuation_transcript import _FakeSessions

_RUN_COMMAND = next(t for t in DESKTOP_TOOLS if t.name == "run_command")
_MESA = [*WORKING_MEMORY_TOOLS, _RUN_COMMAND]
_FINAL = "Resposta com o que apurei."
_TETO_DE_SEGMENTOS = 40  # rede do próprio replay: o código real tem os tetos dele


# ── o modelo e o Mac ─────────────────────────────────────────────────────────


class _Resp:
    def __init__(self, content: str = "", tool_calls: list[ToolCall] | None = None) -> None:
        self._content = content
        self._tc = tool_calls or []

    def get_content(self) -> str:
        return self._content

    def get_tool_calls(self) -> list[ToolCall]:
        return self._tc


Chamada = tuple[str, dict[str, Any]]


class _Modelo:
    """Segue o roteiro, uma lista de chamadas por rodada, sem ler o que volta.

    É o comportamento do incidente: o modelo ignora o aviso e repete. Quem tem que
    parar o turno é o código. Rodada sem tools na mesa, ou roteiro acabado, vira
    resposta em texto.
    """

    def __init__(self, roteiro: list[list[Chamada]]) -> None:
        self.roteiro = list(roteiro)
        self.rodadas = 0
        self.pedidas: list[Chamada] = []
        self.ultimas_mensagens: list[Message] = []
        self.ultima_sem_tools = False

    async def complete(self, *, messages, tools=None, **_kw):
        self.rodadas += 1
        self.ultimas_mensagens = list(messages)
        self.ultima_sem_tools = tools is None
        if tools is None or not self.roteiro:
            return _Resp(content=_FINAL)
        chamadas = self.roteiro.pop(0)
        self.pedidas.extend(chamadas)
        return _Resp(tool_calls=[
            ToolCall(id=f"c{self.rodadas}_{i}", name=nome, arguments=dict(args))
            for i, (nome, args) in enumerate(chamadas)
        ])


class _Servidor:
    """As tools do servidor do roteiro: o caderno (`wm_read`/`wm_write`)."""

    def __init__(self, cadernos: dict[str, str] | None = None) -> None:
        self.cadernos = dict(cadernos or {})
        self.chamadas: list[Chamada] = []

    async def execute_tool_call(self, tc: ToolCall) -> ToolResult:
        self.chamadas.append((tc.name, dict(tc.arguments or {})))
        nota = str((tc.arguments or {}).get("note") or "")
        if tc.name == "wm_write":
            self.cadernos[nota] = self.cadernos.get(nota, "") + "\n" + str(tc.arguments.get("content") or "")
            resultado: Any = {"ok": True, "note": nota}
        elif tc.name == "wm_read":
            resultado = {"note": nota, "content": self.cadernos.get(nota, "(vazio)")}
        else:
            resultado = {"error": f"tool fora do roteiro: {tc.name}"}
        return ToolResult(tool_call_id=tc.id, name=tc.name, result=resultado, execution_time=0.0)

    def leituras(self, nota: str) -> int:
        return sum(1 for nome, args in self.chamadas if nome == "wm_read" and args.get("note") == nota)


# ── a régua ──────────────────────────────────────────────────────────────────


@dataclass
class Medida:
    rodadas: int = 0                    # chamadas ao modelo
    retomadas: int = 0                  # voltas do Mac (ou do empurrão) ao laço
    comandos: list[str] = field(default_factory=list)   # cards que chegaram ao desktop
    empurroes: int = 0                  # quase repetidos devolvidos sem rodar
    leituras_executadas: int = 0        # wm_read que rodaram no servidor
    leituras_barradas: int = 0          # wm_read que voltaram com o aviso de repetição
    motivo: str = ""                    # resposta | repetição | fim das rodadas | teto | repetido | quase repetido
    resposta: str = ""

    def linha(self, nome: str) -> str:
        return (
            f"[régua] {nome}: rodadas={self.rodadas} retomadas={self.retomadas} "
            f"comandos={len(self.comandos)} empurrões={self.empurroes} "
            f"wm_read executadas={self.leituras_executadas} barradas={self.leituras_barradas} "
            f"motivo={self.motivo!r}"
        )


def _svc() -> AIService:
    svc = AIService.__new__(AIService)

    class _S:
        cognitive_max_tool_rounds = 32
        default_max_tokens = 1024
        cognitive_stream_enabled = False
        cognitive_reasoning_enabled = False
        working_memory_enabled = False

    svc.settings = _S()
    svc.file_store = None
    svc.db = None
    svc.sessions = _FakeSessions()
    svc._session_attachments = {}
    svc._pending_actuations = {}
    svc._pending_traces = {}
    svc._live_sessions = set()
    svc._image_capable_sessions = set()
    svc._session_registers = {}
    svc._session_disk_evidence = {}
    svc._fix_command_quoting = lambda comando, *_a, **_k: comando
    return svc


async def _replay(
    roteiro: list[list[Chamada]],
    mac: dict[str, str],
    *,
    pedido: str,
    cadernos: dict[str, str] | None = None,
    nome: str = "",
) -> tuple[Medida, _Servidor, _Modelo]:
    """Um pedido inteiro: laço → Mac → retomada → laço, até a resposta ou uma parada."""
    svc, sid = _svc(), uuid4()
    modelo, servidor, medida = _Modelo(roteiro), _Servidor(cadernos), Medida()
    paradas: list[str] = []
    reentradas: list[dict[str, Any]] = []

    async def _answer_from_steps(session_id, user_message, steps, *, motivo, slog=None, **_kw):
        paradas.append(motivo)
        yield AIServiceResponse(
            intent=IntentType.DIRECT_RESPONSE, session_id=session_id, message=_FINAL, is_final=True,
        )

    async def _reenter_cognitive(session_id, *, user_message, pend, extra_note, slog, trace, steps=None):
        reentradas.append({"pend": pend, "steps": list(steps or []), "nota": extra_note})
        return
        yield  # pragma: no cover — gerador assíncrono

    svc._answer_from_steps = _answer_from_steps
    svc._reenter_cognitive = _reenter_cognitive

    metadata = {"_operation_turn_id": str(uuid4())}
    passos: list[dict[str, Any]] = []
    nota: str | None = None
    depth = 0
    for _ in range(_TETO_DE_SEGMENTOS):
        mensagens = [Message(role=MessageRole.USER, content=pedido)]
        transcript = _render_actuation_steps(passos)
        if transcript:
            mensagens.append(Message(role=MessageRole.SYSTEM, content=transcript))
        if nota:
            mensagens.append(Message(role=MessageRole.SYSTEM, content=nota))
        do_servidor: list[dict[str, Any]] = []
        # O que o `_handle_direct_response` passa ao laço (ver o teste de ligação abaixo).
        estado = svc._estado_do_laco(sid, metadata, passos)
        try:
            texto = await svc._run_cognitive_tool_loop(
                provider=modelo, messages=mensagens, req_model=None, model_name="m", provider_name="p",
                tools=_MESA, tool_executor=servidor, slog=None, trace=None,
                server_steps=do_servidor, pedido=pedido,
                mac_mudou_no_turno=_mac_mudou_no_turno(passos),
                passos_do_pedido=[*passos, *do_servidor], estado_do_laco=estado,
            )
        except ClientActuationRequested as car:
            reentradas.clear()
            respostas = [r async for r in svc._emit_client_actuation(
                car, session_id=sid, user_message=pedido, user_id=None, metadata=metadata,
                trace=None, slog=None, depth=depth, steps=[*passos, *do_servidor],
            )]
            card = next((r.command_request for r in respostas if r.command_request), None)
            if card is not None:
                comando = card["command"]
                medida.comandos.append(comando)
                pend = svc._pending_actuations.pop(str(sid))
                saida = mac.get(comando)
                async for _r in svc._resume_after_command(
                    sid, success=saida is not None, result=saida,
                    error=None if saida is not None else "comando fora do roteiro do Mac",
                    user_message=pedido, pend=pend, slog=None, trace=None,
                ):
                    pass
            if reentradas:
                volta = reentradas[-1]
                medida.retomadas += 1
                medida.empurroes += int(card is None)
                passos, nota = volta["steps"], volta["nota"]
                depth = int(volta["pend"].get("depth", 0)) + 1
                continue
            final = next((r.message for r in respostas if r.is_final), "")
            medida.motivo = (
                "teto" if paradas == [] and final else
                "quase repetido" if paradas and "terceira volta" in paradas[-1] else
                "repetido" if paradas else "sem resposta"
            )
            medida.resposta = final
            break
        else:
            ultima = modelo.ultimas_mensagens[-1].content if modelo.ultimas_mensagens else ""
            if modelo.ultima_sem_tools and (
                "MESMA chamada" in (ultima or "") or "não trouxeram nada novo" in (ultima or "")
            ):
                medida.motivo = "repetição"
            elif modelo.ultima_sem_tools and ultima == _AVISO_FIM_DAS_RODADAS:
                medida.motivo = "fim das rodadas"
            else:
                medida.motivo = "resposta"
            medida.resposta = texto
            break
    else:
        medida.motivo = "teto do replay"

    medida.rodadas = modelo.rodadas
    medida.leituras_executadas = sum(1 for n, _ in servidor.chamadas if n == "wm_read")
    # Nos roteiros, `wm_read` nunca divide a rodada com `run_command`: a pedida que
    # não rodou foi barrada pela guarda de repetição.
    pedidas = sum(1 for n, _ in modelo.pedidas if n == "wm_read")
    medida.leituras_barradas = pedidas - medida.leituras_executadas
    if nome:
        print(medida.linha(nome))
    return medida, servidor, modelo


def _cmd(comando: str) -> Chamada:
    return ("run_command", {"command": comando, "reason": "conferir"})


def _ler(nota: str) -> Chamada:
    return ("wm_read", {"note": nota})


# ── caso 1: o incidente ──────────────────────────────────────────────────────

_NOTA = "busca-sessao-codex"
_DB = "/Users/fulano/.codex/state_5.sqlite"
_LINHAS = "019ab|Plano de progresso|2026-12-07\n019ac|Revisão do plano|2026-12-06"


def _script(i: int) -> str:
    """Variações de script que consultam as mesmas tabelas e devolvem o mesmo.

    No incidente o Mac rodou oito scripts, então eles passaram pela guarda de quase
    repetição. A guarda parte o comando nos `;` e só vê como alvo um token com `/`
    que não seja o primeiro do segmento: com `c=sqlite3.connect('/…')` colado o
    código fica sem alvo e passa. Com espaços (`c = sqlite3.connect('/…')`) o
    caminho vira alvo e o mesmo script é empurrado (ver o caso 4, `python`).
    """
    colunas = ["id,title,updated_at", "id,title,updated_at,cwd", "id,title"][i % 3]
    return (
        f"python3 -c \"import sqlite3;c=sqlite3.connect('{_DB}');"
        f"print(c.execute('select {colunas} from threads order by updated_at desc limit {5 + i}').fetchall())\""
    )


def _roteiro_do_incidente(voltas: int = 12) -> tuple[list[list[Chamada]], dict[str, str]]:
    roteiro: list[list[Chamada]] = [[_cmd("ls -la /Users/fulano/.codex")], [_cmd(f"sqlite3 {_DB} .schema")]]
    mac = {
        "ls -la /Users/fulano/.codex": "state_5.sqlite\nsessions\nhistory.jsonl",
        f"sqlite3 {_DB} .schema": "CREATE TABLE threads (id TEXT, title TEXT, updated_at TEXT, cwd TEXT);",
    }
    for i in range(voltas):
        roteiro.append([_ler(_NOTA)])
        if i % 3 == 1:
            roteiro.append([_ler(_NOTA)])  # a duplicata no mesmo segmento, que hoje já é barrada
        roteiro.append([_cmd(_script(i))])
        mac[_script(i)] = _LINHAS
    return roteiro, mac


_CADERNO = {_NOTA: "Índice do Codex em ~/.codex/state_5.sqlite; tabela threads."}


@pytest.mark.asyncio
async def test_incidente_encerra_por_repeticao_e_nao_pelo_teto():
    roteiro, mac = _roteiro_do_incidente()
    medida, servidor, _ = await _replay(
        roteiro, mac, pedido="qual foi a última resposta do Codex?", cadernos=_CADERNO,
        nome="incidente",
    )
    assert medida.motivo not in {"teto", "teto do replay"}
    assert servidor.leituras(_NOTA) == 1
    assert medida.resposta == _FINAL


def _roteiro_so_de_scripts() -> tuple[list[list[Chamada]], dict[str, str]]:
    """O incidente sem as releituras do caderno: só scripts que devolvem o mesmo."""
    roteiro, mac = _roteiro_do_incidente()
    return [r for r in roteiro if r[0][0] != "wm_read"], mac


@pytest.mark.asyncio
async def test_scripts_que_devolvem_o_mesmo_encerram_sem_o_teto():
    """A medição da "decisão após o teste": antes do ajuste, 12 comandos até o teto."""
    roteiro, mac = _roteiro_so_de_scripts()
    medida, _, modelo = await _replay(
        roteiro, mac, pedido="qual foi a última resposta do Codex?", nome="só scripts",
    )
    assert medida.motivo == "repetição"
    # ls, esquema, o 1º script (dado novo) e três com a mesma saída
    assert len(medida.comandos) == 6
    assert "não trouxeram nada novo" in modelo.ultimas_mensagens[-1].content


# ── caso 2: a mesma leitura depois de mais de oito chamadas do servidor ──────


def _roteiro_da_releitura(com_escrita: bool) -> tuple[list[list[Chamada]], dict[str, str]]:
    primeiro: list[Chamada] = [_ler(_NOTA)]
    if com_escrita:
        primeiro.append(("wm_write", {"note": _NOTA, "content": "Achei a sessão 019ab."}))
    # nove leituras distintas: a primeira sai da janela de oito do transcript
    roteiro: list[list[Chamada]] = [primeiro, *[[_ler(f"outra-{i}")] for i in range(9)]]
    roteiro += [[_cmd("ls /Users/fulano/.codex")], [_ler(_NOTA)]]
    return roteiro, {"ls /Users/fulano/.codex": "state_5.sqlite"}


@pytest.mark.asyncio
async def test_releitura_sem_escrita_reaproveita_a_saida():
    """Só as entradas automáticas mudariam o caderno: elas já estão no transcript."""
    roteiro, mac = _roteiro_da_releitura(com_escrita=False)
    medida, servidor, _ = await _replay(
        roteiro, mac, pedido="acha a sessão do Codex", cadernos=_CADERNO, nome="releitura sem escrita",
    )
    assert servidor.leituras(_NOTA) == 1
    assert medida.leituras_barradas == 1


@pytest.mark.asyncio
async def test_releitura_depois_de_escrita_le_de_novo():
    roteiro, mac = _roteiro_da_releitura(com_escrita=True)
    medida, servidor, modelo = await _replay(
        roteiro, mac, pedido="acha a sessão do Codex", cadernos=_CADERNO, nome="releitura com escrita",
    )
    assert servidor.leituras(_NOTA) == 2
    assert any("Achei a sessão 019ab." in (m.content or "") for m in modelo.ultimas_mensagens)
    assert medida.motivo == "resposta"


# ── caso 3: o PDF na última pasta ────────────────────────────────────────────

_PASTAS = ["Documents/contratos", "Documents/notas", "Desktop", "Downloads/2025", "Downloads/2026"]


@pytest.mark.asyncio
async def test_pdf_na_ultima_pasta_chega_mesmo_com_saidas_vazias():
    roteiro = [[_cmd(f"ls /Users/fulano/{p}/*.pdf")] for p in _PASTAS]
    mac = {f"ls /Users/fulano/{p}/*.pdf": "" for p in _PASTAS}
    mac["ls /Users/fulano/Downloads/2026/*.pdf"] = "/Users/fulano/Downloads/2026/contrato-aluguel.pdf"
    medida, _, modelo = await _replay(roteiro, mac, pedido="acha o contrato de aluguel em pdf", nome="pdf")
    assert len(medida.comandos) == len(_PASTAS)
    assert medida.motivo == "resposta"
    assert any("contrato-aluguel.pdf" in (m.content or "") for m in modelo.ultimas_mensagens)


# ── caso 4: lista IDs e lê o texto de um deles na mesma fonte ────────────────

_LISTA_E_LE = [
    pytest.param(
        f"sqlite3 {_DB} \"select id, title from threads order by updated_at desc limit 5\"",
        f"sqlite3 {_DB} \"select text from messages where thread_id = '019ab' order by ts desc limit 1\"",
        "A última resposta foi: o plano está aprovado.",
        id="sqlite3",
    ),
    pytest.param(
        "grep -rn 'thread_id' /Users/fulano/.codex/sessions",
        "grep -rn '019ab' /Users/fulano/.codex/sessions",
        "rollout-019ab.jsonl: A última resposta foi: o plano está aprovado.",
        id="grep",
    ),
    pytest.param(
        f"python3 -c \"import sqlite3; c = sqlite3.connect('{_DB}'); print(c.execute('select id from threads').fetchall())\"",
        f"python3 -c \"import sqlite3; c = sqlite3.connect('{_DB}'); "
        "print(c.execute(\\\"select text from messages where thread_id = '019ab'\\\").fetchall())\"",
        "A última resposta foi: o plano está aprovado.",
        id="python",
    ),
]


@pytest.mark.parametrize(("lista", "le", "texto"), _LISTA_E_LE)
@pytest.mark.asyncio
async def test_lista_ids_e_le_o_texto_de_um_deles(lista, le, texto):
    mac = {lista: "019ab|Plano de progresso\n019ac|Revisão", le: texto}
    medida, _, modelo = await _replay(
        [[_cmd(lista)], [_cmd(le)]], mac, pedido="me traz a última resposta do Codex", nome="lista e lê",
    )
    assert medida.comandos == [lista, le]
    assert medida.empurroes == 0
    assert any(texto in (m.content or "") for m in modelo.ultimas_mensagens)


# ── as peças, uma a uma ──────────────────────────────────────────────────────

from modules.desktop.ai_service import (  # noqa: E402
    _EstadoDoLaco,
    _actuation_shape,
    _chamadas_ja_feitas,
    _near_repeated_actuation,
    _server_step,
)


def _tr(resultado: Any = "ok", erro: str | None = None) -> ToolResult:
    return ToolResult(tool_call_id="x", name="t", result=resultado, error=erro, execution_time=0.0)


def _chaves(vistas: dict) -> set[str]:
    return {f"{nome} {args}" for nome, args in vistas}


def test_wm_write_invalida_so_a_leitura_da_mesma_nota():
    passos = [
        _server_step("wm_read", {"note": "a"}, _tr("velho")),
        _server_step("wm_read", {"note": "b"}, _tr("b")),
        _server_step("wm_write", {"note": "a", "content": "novo"}, _tr({"ok": True})),
    ]
    assert _chaves(_chamadas_ja_feitas(passos)) == {
        'wm_read {"note": "b"}', 'wm_write {"content": "novo", "note": "a"}',
    }


def test_leitura_depois_da_escrita_volta_a_valer():
    passos = [
        _server_step("wm_write", {"note": "a", "content": "x"}, _tr({"ok": True})),
        _server_step("wm_read", {"note": "a"}, _tr("com x")),
    ]
    assert _chamadas_ja_feitas(passos)[("wm_read", '{"note": "a"}')] == "Result: com x"


def test_arquivo_que_chegou_do_mac_invalida_as_leituras_do_acervo():
    passos = [
        _server_step("file_list", {}, _tr("[]")),
        _server_step("search_pks", {"query": "x"}, _tr("r")),
        {"command": "request_user_file ~/a.pdf", "caminho_puxado": "~/a.pdf", "ok": True, "output": "chegou"},
    ]
    assert _chaves(_chamadas_ja_feitas(passos)) == {'search_pks {"query": "x"}'}


def test_estado_vivo_roda_de_novo_e_falha_tambem_vale():
    passos = [
        _server_step("job_status", {"job_id": "j"}, _tr({"status": "running"})),
        _server_step("zion_search", {"query": "x"}, _tr(erro="fora do ar")),
    ]
    assert _chamadas_ja_feitas(passos) == {("zion_search", '{"query": "x"}'): "Error: fora do ar"}


def test_passo_antigo_sem_argumentos_le_o_rotulo():
    passo = _server_step("zion_search", {"query": "x"}, _tr("r"))
    del passo["argumentos"]
    assert ("zion_search", '{"query": "x"}') in _chamadas_ja_feitas([passo])


@pytest.mark.asyncio
async def test_no_mesmo_segmento_a_escrita_libera_a_releitura():
    """A mesma classe dentro de uma passada: ler, escrever e ler de novo a nota."""
    servidor = _Servidor(_CADERNO)
    modelo = _Modelo([
        [_ler(_NOTA)],
        [("wm_write", {"note": _NOTA, "content": "Achei a 019ab."})],
        [_ler(_NOTA)],
    ])
    await _svc()._run_cognitive_tool_loop(
        provider=modelo, messages=[Message(role=MessageRole.USER, content="acha")],
        req_model=None, model_name="m", provider_name="p", tools=_MESA,
        tool_executor=servidor, slog=None, trace=None,
    )
    assert servidor.leituras(_NOTA) == 2


def _passo_mac(comando: str, saida: str, ok: bool = True, **extra) -> dict:
    return {"tool": "run_command", "command": comando, "ok": ok, "output": saida, **extra}


def test_saida_ja_vista_conta_como_rodada_sem_avanco_e_saida_nova_zera():
    estado = _EstadoDoLaco("t", rodadas_repetidas=2, esgotadas={"wm_read"})
    passos = [_passo_mac("a", "linhas 1 e 2")]
    estado.absorver(passos)
    assert estado.rodadas_repetidas == 0  # a primeira vez é dado novo
    assert not estado.conferir_na_volta

    estado.rodadas_repetidas = 1
    estado.esgotadas.add("wm_read")
    passos.append(_passo_mac("b", "linhas   1 e 2"))  # mesma saída, outro espaçamento
    assert estado.absorver(passos) == ["b"]
    assert estado.rodadas_repetidas == 2 and estado.sem_dado_no_mac == 1
    assert estado.esgotadas == {"wm_read", "run_command"} and estado.conferir_na_volta

    passos.append(_passo_mac("c", ""))  # pasta nova sem o arquivo: é dado
    estado.absorver(passos)
    assert estado.rodadas_repetidas == 0 and estado.sem_dado_no_mac == 0 and not estado.esgotadas


def test_falha_e_empurrao_nao_mexem_na_conta():
    estado = _EstadoDoLaco("t", rodadas_repetidas=2)
    estado.absorver([
        _passo_mac("a", "", ok=False, error="exit 1"),
        _passo_mac("b", "", ok=False, kind="nudge"),
        _server_step("wm_read", {"note": "a"}, _tr("x")),
    ])
    assert estado.rodadas_repetidas == 2 and estado.passos_contados == 2


def test_estado_do_laco_continua_so_no_mesmo_turno():
    svc, sid = _svc(), uuid4()
    turno = {"_operation_turn_id": "t1"}
    comeco = svc._estado_do_laco(sid, turno, [])
    comeco.rodadas_repetidas = 2
    assert svc._estado_do_laco(sid, turno, [_passo_mac("a", "x")]) is comeco
    assert svc._estado_do_laco(sid, {"_operation_turn_id": "t2"}, [_passo_mac("a", "x")]) is not comeco
    assert svc._estado_do_laco(sid, turno, []) is not comeco  # pedido novo
    sem_turno = svc._estado_do_laco(sid, {}, [_passo_mac("a", "x")])
    assert svc._estado_do_laco(sid, {}, [_passo_mac("a", "x")]) is not sem_turno


def test_forma_le_heredoc_aspas_e_redirecionamento():
    corpo = "import sqlite3\nprint('/a/b.db'); print(2)"
    forma = _actuation_shape(f"python3 - <<'PY' > /tmp/saida.txt\n{corpo}\nPY")
    # Um segmento só: o `;` e a quebra de linha do corpo não são do shell, e o
    # destino do redirecionamento não é o que o comando lê.
    assert len(forma) == 1
    verbo, _opcoes, alvos, argumentos = forma[0]
    assert verbo == "python3"
    assert alvos | argumentos == {corpo, "-"}
    assert _actuation_shape("ls -la X/a.md 2>/dev/null; echo fim") == [
        ("ls", frozenset("la"), frozenset({"x/a.md"}), frozenset()),
        ("echo", frozenset(), frozenset(), frozenset({"fim"})),
    ]


def test_quase_repetido_ainda_pega_o_reembaralho_de_alvos():
    """Sessão 0e2fcc86: 3 de 4 alvos iguais continuam sendo empurrão."""
    passos = [_passo_mac("ls -la X/*.md X/*.pdf X/*.csv X/*.json", "...")]
    assert _near_repeated_actuation(passos, "ls -la X/*.md X/*.csv X/*.json X/fontes/") == [1]


def test_outro_padrao_no_mesmo_lugar_e_pergunta_nova():
    passos = [_passo_mac('find ~/Docs -name "*.pdf"', "...")]
    assert _near_repeated_actuation(passos, 'find ~/Docs -name "*.docx"') == []
    assert _near_repeated_actuation(passos, 'find ~/Docs -name "*.pdf" 2>/dev/null') == [1]


def test_o_handler_passa_os_passos_e_o_estado_em_toda_chamada_do_laco():
    """O replay imita a montagem do `_handle_direct_response`; isto prende a ligação real."""
    import ast
    import inspect

    arvore = ast.parse(inspect.getsource(mod))
    chamadas = [
        no for no in ast.walk(arvore)
        if isinstance(no, ast.Call) and getattr(no.func, "attr", None) == "_drive_cognitive_loop"
    ]
    assert len(chamadas) >= 4
    for chamada in chamadas:
        nomes = {k.arg for k in chamada.keywords}
        assert {"passos_do_pedido", "estado_do_laco"} <= nomes, ast.unparse(chamada)[:200]


@pytest.mark.parametrize("na_volta", [True, False])
@pytest.mark.asyncio
async def test_so_a_volta_do_mac_confere_o_limite_antes_da_primeira_rodada(na_volta):
    """As passadas corretivas do mesmo turno (anti-promessa, agenda) usam o mesmo estado
    e vêm para chamar uma tool nova: elas não podem nascer encerradas."""
    estado = _EstadoDoLaco("t", rodadas_repetidas=3, sem_dado_no_mac=1, conferir_na_volta=na_volta)
    modelo = _Modelo([[_ler(_NOTA)]])
    servidor = _Servidor(_CADERNO)
    await _svc()._run_cognitive_tool_loop(
        provider=modelo, messages=[Message(role=MessageRole.USER, content="acha")],
        req_model=None, model_name="m", provider_name="p", tools=_MESA,
        tool_executor=servidor, slog=None, trace=None, estado_do_laco=estado,
    )
    assert servidor.leituras(_NOTA) == (0 if na_volta else 1)
    assert not estado.conferir_na_volta
