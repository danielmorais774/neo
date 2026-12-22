"""Arquivos sob iniciativa do cérebro (plano "arquivos sob iniciativa do cérebro").

Cobre as duas mãos client-actuating do núcleo cognitivo, isoladas do LLM/gRPC:

- ``request_user_file`` (PULL): guarda de caminho não fundamentado (cai pro
  picker, nunca sobe um chute), emissão do tool_request, e a retomada que
  cataloga o arquivo puxado (sticky) + auto-stage.
- ``save_generated_file`` (PUSH): guarda de file_id inexistente, confirmação de
  entrega e o tratamento da COLISÃO (status="conflict" → re-entra pro cérebro
  decidir/perguntar, nunca sobrescreve às cegas).

Exercita os métodos de ``AIService`` diretamente (sem passar pelo __init__), no
mesmo molde de ``tests/files/test_manifest.py``.
"""

from __future__ import annotations

import json
from uuid import uuid4

import pytest

from db.models.stored_file import StoredFile
from modules.desktop.ai_service import AIService, ClientActuationRequested, IntentType


class _FakeStore:
    def __init__(self, entries: list[StoredFile] | None = None, staged_path: str | None = None) -> None:
        self._by_id = {str(e.id): e for e in (entries or [])}
        self._staged_path = staged_path
        self.stage_calls: list[str] = []

    async def get(self, file_id):
        return self._by_id.get(str(file_id))

    async def stage(self, file_id, target="workbench", name=None):
        self.stage_calls.append(str(file_id))
        return {"path": self._staged_path or f"/workspace/files/{file_id}"}


class _FakeSessions:
    def __init__(self, history=None) -> None:
        self.added: list[dict] = []
        self._history = history or []

    async def add_message(self, **kw):
        self.added.append(kw)

    async def get_history(self, *a, **kw):
        return self._history


def _entry(**kw) -> StoredFile:
    base = dict(
        name="dados.csv", mime="text/csv", size_bytes=2048, sha256="a" * 64,
        origin="upload-desktop", retention="temp", status="available",
        meta_json={"line_count": 120},
    )
    base.update(kw)
    return StoredFile(**base)


def _artefatos(path_map: dict[str, str]):
    """Dublê do registro de artefatos (`_recent_artifacts` devolve bloco + mapa)."""

    async def _recent(user_id):
        return None, dict(path_map)

    return _recent


def _svc(*, store=None, history=None) -> AIService:
    svc = AIService.__new__(AIService)
    svc.file_store = store
    svc.sessions = _FakeSessions(history=history)
    svc._session_attachments = {}
    svc._pending_actuations = {}
    svc._pending_traces = {}
    return svc


def _spy_reenter(svc, recorder):
    """Substitui _reenter_cognitive (pesado: LLM+DB) por um gerador que só grava a chamada."""

    async def _reenter(session_id, *, user_message, pend, extra_note, slog, trace, steps=None):
        recorder.append({
            "extra_note": extra_note, "user_message": user_message, "pend": pend, "steps": steps,
        })
        from modules.desktop.ai_service import AIServiceResponse

        yield AIServiceResponse(
            intent=IntentType.DIRECT_RESPONSE, session_id=session_id,
            message="[reentrada]", is_final=True,
        )

    svc._reenter_cognitive = _reenter


async def _collect(agen) -> list:
    return [x async for x in agen]


# ── _file_path_is_grounded ──────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_path_grounded_when_cited_in_message():
    svc = _svc()
    sid = uuid4()
    assert await svc._file_path_is_grounded("~/Desktop/vendas.csv", sid, "lê ~/Desktop/vendas.csv") is True


@pytest.mark.asyncio
async def test_path_grounded_by_basename_in_history():
    svc = _svc(history=[{"role": "user", "content": "tenho um arquivo vendas.csv aqui"}])
    sid = uuid4()
    # O usuário citou o NOME antes; o caminho completo casa pelo nome-base.
    assert await svc._file_path_is_grounded("/Users/x/Downloads/vendas.csv", sid, "analisa pra mim") is True


@pytest.mark.asyncio
async def test_invented_path_is_not_grounded():
    svc = _svc(history=[{"role": "user", "content": "me ajuda com uma planilha"}])
    sid = uuid4()
    assert await svc._file_path_is_grounded("/Users/usuario/Downloads/relatorio.pdf", sid, "manda o relatório") is False
    assert await svc._file_path_is_grounded("", sid, "qualquer") is False


@pytest.mark.asyncio
async def test_path_grounded_pelo_registro_de_artefatos():
    """Sessão 97774390: o Neo baixou a NFSe, confirmou por `ls` aprovado e
    anunciou o caminho. O usuário NUNCA escreveu o nome — e a guarda tratava o
    próprio achado do Neo como invenção, abria o seletor e, com o seletor
    fechado, o turno acabava em "não recebi nenhum arquivo".

    Arquivo que o Neo mesmo pôs no disco é evidência de disco, não chute — é o
    mesmo critério que o roteador já usa (`_resolve_artifact_paths`)."""
    svc = _svc(history=[{"role": "user", "content": "ler o conteudo dele e faz um resumo"}])
    svc._recent_artifacts = _artefatos(
        {"nfse_abril.pdf": "/Users/usuario/Downloads/nfse_abril.pdf"}
    )
    sid = uuid4()
    assert await svc._file_path_is_grounded(
        "/Users/usuario/Downloads/nfse_abril.pdf", sid, "ler o conteudo dele e faz um resumo"
    ) is True


@pytest.mark.asyncio
async def test_registro_nao_fundamenta_caminho_de_outra_pasta():
    """O registro fundamenta o caminho REAL, não o nome. Se o cérebro montou uma
    pasta diferente da que está registrada, continua sendo chute."""
    svc = _svc(history=[{"role": "user", "content": "resume pra mim"}])
    svc._recent_artifacts = _artefatos(
        {"nfse_abril.pdf": "/Users/usuario/Downloads/nfse_abril.pdf"}
    )
    sid = uuid4()
    assert await svc._file_path_is_grounded(
        "/Users/usuario/Desktop/nfse_abril.pdf", sid, "resume pra mim"
    ) is False


# ── _emit_client_actuation: PULL ────────────────────────────────────────────


@pytest.mark.asyncio
async def test_pull_pick_emits_tool_request_and_stores_resume_state():
    svc = _svc()
    sid = uuid4()
    car = ClientActuationRequested("request_user_file", {"mode": "pick", "reason": "preciso da planilha"}, "tc1")
    out = await _collect(svc._emit_client_actuation(
        car, session_id=sid, user_message="analisa uma planilha que tenho", user_id=None,
        metadata={"client": "neo-desktop"}, trace=None, slog=None,
    ))
    reqs = [r for r in out if r.tool_request]
    assert len(reqs) == 1
    assert reqs[0].tool_request["tool_name"] == "request_user_file"
    assert '"mode": "pick"' in reqs[0].tool_request["arguments"]
    # Estado de retomada guardado (o gRPC não encaminha isso sozinho).
    assert str(sid) in svc._pending_actuations
    assert svc._pending_actuations[str(sid)]["user_message"] == "analisa uma planilha que tenho"


@pytest.mark.asyncio
async def test_pull_path_ungrounded_falls_back_to_picker():
    """O cérebro chutou um caminho que o usuário não citou → NÃO sobe o chute; abre o picker."""
    svc = _svc(history=[{"role": "user", "content": "me ajuda com uns dados"}])
    sid = uuid4()
    car = ClientActuationRequested(
        "request_user_file", {"mode": "path", "path": "/Users/usuario/Downloads/inventado.csv"}, "tc2"
    )
    out = await _collect(svc._emit_client_actuation(
        car, session_id=sid, user_message="me ajuda com uns dados", user_id=None,
        metadata=None, trace=None, slog=None,
    ))
    req = next(r for r in out if r.tool_request)
    args = req.tool_request["arguments"]
    assert '"mode": "pick"' in args  # caiu pro picker
    assert "inventado.csv" not in args  # o caminho chutado foi descartado


@pytest.mark.asyncio
async def test_pull_path_grounded_is_kept():
    svc = _svc()
    sid = uuid4()
    car = ClientActuationRequested(
        "request_user_file", {"mode": "path", "path": "~/Desktop/vendas.csv"}, "tc3"
    )
    out = await _collect(svc._emit_client_actuation(
        car, session_id=sid, user_message="sobe o ~/Desktop/vendas.csv pra você", user_id=None,
        metadata=None, trace=None, slog=None,
    ))
    req = next(r for r in out if r.tool_request)
    assert '"mode": "path"' in req.tool_request["arguments"]
    assert "vendas.csv" in req.tool_request["arguments"]


# ── _emit_client_actuation: PUSH guard + depth cap ──────────────────────────


@pytest.mark.asyncio
async def test_push_with_unknown_file_id_is_refused_without_dispatch():
    svc = _svc(store=_FakeStore([]))  # catálogo vazio
    rec: list = []
    _spy_reenter(svc, rec)
    sid = uuid4()
    car = ClientActuationRequested("save_generated_file", {"file_id": "nao-existe", "file_name": "x.pdf"}, "tc4")
    out = await _collect(svc._emit_client_actuation(
        car, session_id=sid, user_message="salva no meu desktop", user_id=None,
        metadata=None, trace=None, slog=None,
    ))
    assert not any(r.tool_request for r in out)  # nada foi despachado
    # Sem beco sem saída (sessão 9b0b10cc): o cérebro retoma sabendo por quê.
    assert rec and "FILE_ID INEXISTENTE" in rec[-1]["extra_note"]


_MD_MAC = {"desktop_dir": "/Users/d/Desktop", "home_dir": "/Users/d"}


def _passo_gravado(file_id: str, path: str = "/Users/d/Desktop/rel.pdf", **kw) -> dict:
    return {"command": "save_generated_file rel.pdf", "tool": "save_generated_file", "ok": True,
            "status": "saved", "name": path.rsplit("/", 1)[-1], "path": path, "file_id": file_id, **kw}


async def _pedir_gravacao(svc, file_id: str, steps: list, *, nome="rel.pdf", destino="desktop"):
    car = ClientActuationRequested(
        "save_generated_file", {"file_id": file_id, "file_name": nome, "destination": destino, "overwrite": True}, "tc7",
    )
    return await _collect(svc._emit_client_actuation(
        car, session_id=uuid4(), user_message="salva a fatura no desktop", user_id=None,
        metadata=_MD_MAC, trace=None, slog=None, depth=1, steps=steps,
    ))


@pytest.mark.asyncio
async def test_guarda_por_sha_nao_despacha_o_mesmo_conteudo_ja_gravado_no_turno():
    """Sessão 6d398b86: 5 file_ids com o mesmo sha256, 8 gravações do mesmo PDF."""
    a = _entry(name="rel.pdf", mime="application/pdf", sha256="b" * 64)
    b = _entry(name="rel.pdf", mime="application/pdf", sha256="b" * 64)  # outra ingestão, mesmos bytes
    svc = _svc(store=_FakeStore([a, b]))
    rec: list = []
    _spy_reenter(svc, rec)
    out = await _pedir_gravacao(svc, str(b.id), [_passo_gravado(str(a.id))])

    assert not any(r.tool_request for r in out), "o mesmo conteúdo no mesmo caminho não pode ir de novo ao Mac"
    assert "JÁ ESTÁ FEITA" in rec[-1]["extra_note"]
    ultimo = rec[-1]["steps"][-1]
    assert ultimo["status"] == "identical" and ultimo["nao_despachado"] is True
    assert ultimo["file_id"] == str(b.id)


@pytest.mark.asyncio
async def test_guarda_por_sha_mesmo_file_id_tambem_barra():
    a = _entry(name="rel.pdf", sha256="b" * 64)
    svc = _svc(store=_FakeStore([a]))
    _spy_reenter(svc, [])
    out = await _pedir_gravacao(svc, str(a.id), [_passo_gravado(str(a.id))])
    assert not any(r.tool_request for r in out)


@pytest.mark.asyncio
@pytest.mark.parametrize("cenario", ["sha_diferente", "outro_caminho", "conflito_nao_conta", "sem_passos"])
async def test_guarda_por_sha_deixa_passar_o_que_e_diferente(cenario):
    a = _entry(name="rel.pdf", sha256="b" * 64)
    b = _entry(name="rel.pdf", sha256=("c" if cenario == "sha_diferente" else "b") * 64)
    svc = _svc(store=_FakeStore([a, b]))
    _spy_reenter(svc, [])
    passos = [_passo_gravado(str(a.id))]
    if cenario == "outro_caminho":
        passos = [_passo_gravado(str(a.id), "/Users/d/Documents/rel.pdf")]
    elif cenario == "conflito_nao_conta":
        passos = [_passo_gravado(str(a.id), status="conflict")]
    elif cenario == "sem_passos":
        passos = []
    out = await _pedir_gravacao(svc, str(b.id), passos)
    assert any(r.tool_request for r in out), cenario


@pytest.mark.asyncio
async def test_guarda_por_sha_chave_desligada_despacha(monkeypatch):
    import modules.desktop.ai_service as ai

    real = ai.ajustes()
    falso = real.model_copy(update={"cerebro": real.cerebro.model_copy(update={"guarda_por_sha": False})})
    monkeypatch.setattr(ai, "ajustes", lambda: falso)
    a = _entry(name="rel.pdf", sha256="b" * 64)
    svc = _svc(store=_FakeStore([a]))
    _spy_reenter(svc, [])
    out = await _pedir_gravacao(svc, str(a.id), [_passo_gravado(str(a.id))])
    assert any(r.tool_request for r in out)


def _passo(status: str, fid: str, path: str = "/Users/d/Desktop/rel.pdf", sha: str | None = None) -> dict:
    return {**_passo_gravado(fid, path), "status": status, "sha256": sha}


def test_freio_conta_so_tentativas_sem_arquivo_novo():
    from modules.desktop.ai_service import _tentativas_sem_entrega_nova as conta

    assert conta([]) == 0
    assert conta([_passo("saved", "a")]) == 0
    # O laço da sessão 6d398b86: regravar o mesmo conteúdo e bater no conflito.
    assert conta([_passo("saved", "a", sha="s1"), _passo("identical", "b", sha="s1"),
                  _passo("conflict", "c", sha="s1")]) == 2
    # Arquivos diferentes ("põe os 6 PDFs") zeram a conta a cada entrega nova.
    seis = [_passo("saved", f"f{i}", f"/Users/d/Desktop/{i}.pdf", sha=f"s{i}") for i in range(6)]
    assert conta(seis) == 0
    # Um arquivo novo depois do laço zera de novo.
    assert conta([_passo("saved", "a", sha="s1"), _passo("conflict", "a", sha="s1"),
                  _passo("saved", "n", "/Users/d/Desktop/n.pdf", sha="s2")]) == 0
    # Sem sha, o mesmo file_id regravado também é tentativa sem arquivo novo.
    assert conta([_passo("saved", "a"), _passo("saved", "a")]) == 1


@pytest.mark.asyncio
async def test_freio_encerra_com_o_que_tem_recibo_e_nao_despacha():
    a = _entry(name="rel.pdf", sha256="d" * 64)
    svc = _svc(store=_FakeStore([a]))
    rec: list = []
    _spy_reenter(svc, rec)
    passos = [_passo("saved", str(a.id), sha="d" * 64), _passo("identical", str(a.id), sha="d" * 64),
              _passo("identical", str(a.id), sha="d" * 64)]
    out = await _pedir_gravacao(svc, str(a.id), passos)
    assert not any(r.tool_request for r in out) and not rec, "freio não reentra nem despacha"
    final = out[-1]
    assert final.is_final and "rel.pdf" in final.message and "já está na sua máquina" in final.message


@pytest.mark.asyncio
async def test_freio_nao_barra_arquivo_novo_nem_com_varias_entregas():
    novos = [_entry(name=f"{i}.pdf", sha256=str(i) * 64) for i in range(4)]
    svc = _svc(store=_FakeStore(novos))
    _spy_reenter(svc, [])
    passos = [_passo("saved", str(n.id), f"/Users/d/Desktop/{n.name}", sha=n.sha256) for n in novos[:3]]
    out = await _pedir_gravacao(svc, str(novos[3].id), passos, nome="3.pdf")
    assert any(r.tool_request for r in out)


@pytest.mark.asyncio
async def test_freio_desligado_com_zero(monkeypatch):
    import modules.desktop.ai_service as ai

    real = ai.ajustes()
    falso = real.model_copy(update={"cerebro": real.cerebro.model_copy(
        update={"rodadas_sem_entrega_nova": 0, "guarda_por_sha": False})})
    monkeypatch.setattr(ai, "ajustes", lambda: falso)
    a = _entry(name="rel.pdf", sha256="d" * 64)
    svc = _svc(store=_FakeStore([a]))
    _spy_reenter(svc, [])
    passos = [_passo("identical", str(a.id), sha="d" * 64)] * 3
    out = await _pedir_gravacao(svc, str(a.id), passos)
    assert any(r.tool_request for r in out)


def test_tetos_do_toml_batem_com_os_padroes_do_codigo():
    """Os tetos saíram do código para o neo.toml; o valor entregue tem de ser o de antes."""
    from modules.desktop.ai_service import _MAX_ACTUATION_DEPTH, _MAX_READ_ACTUATIONS, _MAX_WRITE_ACTUATIONS
    from shared.ajustes import ajustes

    c = ajustes().cerebro
    assert (c.atuacao_max_idas, c.atuacao_max_gravacoes, c.atuacao_max_leituras) == (
        _MAX_ACTUATION_DEPTH, _MAX_WRITE_ACTUATIONS, _MAX_READ_ACTUATIONS,
    )


class _Resp:
    def __init__(self, texto): self._t = texto
    def get_content(self): return self._t


class _FakeProvider:
    def __init__(self, texto=None, erro=None):
        self.texto, self.erro, self.chamadas = texto, erro, []

    async def complete(self, **kw):
        self.chamadas.append(kw)
        if self.erro:
            raise self.erro
        return _Resp(self.texto)


def _com_provedor(svc, prov):
    async def _util():
        return prov, "modelo-x"

    svc._utility_llm = _util


_PASSOS_FREIO = [_passo("saved", "a", sha="d" * 64), _passo("identical", "a", sha="d" * 64),
                 _passo("conflict", "a", sha="d" * 64)]


@pytest.mark.asyncio
async def test_ultima_rodada_escreve_a_resposta_sem_ferramentas():
    svc = _svc()
    prov = _FakeProvider("Salvei o rel.pdf na sua Área de Trabalho, como você pediu.")
    _com_provedor(svc, prov)
    texto = await svc._fecho_da_entrega("salva a fatura no desktop", _PASSOS_FREIO)
    assert texto == "Salvei o rel.pdf na sua Área de Trabalho, como você pediu."
    chamada = prov.chamadas[0]
    assert "tools" not in chamada and "tool_choice" not in chamada, "a última rodada vai sem ferramentas"
    entrada = " ".join(str(m.content) for m in chamada["messages"])
    assert "rel.pdf" in entrada and "salva a fatura" in entrada
    # Só recibos: nada de sha nem file_id nem tentativas internas no que o modelo recebe.
    assert "d" * 12 not in entrada and "sha" not in entrada.casefold()


@pytest.mark.asyncio
@pytest.mark.parametrize("saida", [
    "...", "", "Não consegui salvar o arquivo, baixe manualmente.",
    "Pronto, está tudo certo.",  # não cita o arquivo entregue
    "x" * 1000,
])
async def test_ultima_rodada_invalida_cai_no_texto_fixo(saida):
    svc = _svc()
    _com_provedor(svc, _FakeProvider(saida))
    texto = await svc._fecho_da_entrega("salva", _PASSOS_FREIO)
    assert "já está na sua máquina" in texto and "rel.pdf" in texto


@pytest.mark.asyncio
async def test_ultima_rodada_com_provedor_fora_cai_no_texto_fixo():
    svc = _svc()
    _com_provedor(svc, _FakeProvider(erro=RuntimeError("402")))
    assert "já está na sua máquina" in await svc._fecho_da_entrega("salva", _PASSOS_FREIO)


@pytest.mark.asyncio
async def test_ultima_rodada_desligada_nem_chama_o_modelo(monkeypatch):
    import modules.desktop.ai_service as ai

    real = ai.ajustes()
    falso = real.model_copy(update={"cerebro": real.cerebro.model_copy(update={"ultima_rodada_da_entrega": False})})
    monkeypatch.setattr(ai, "ajustes", lambda: falso)
    svc = _svc()
    prov = _FakeProvider("não deveria ser chamado")
    _com_provedor(svc, prov)
    assert "já está na sua máquina" in await svc._fecho_da_entrega("salva", _PASSOS_FREIO)
    assert prov.chamadas == []


@pytest.mark.asyncio
async def test_so_o_freio_chama_a_ultima_rodada():
    """Entrega normal (uma gravação, um arquivo novo) não gasta chamada extra."""
    a = _entry(name="rel.pdf", sha256="d" * 64)
    svc = _svc(store=_FakeStore([a]))
    _spy_reenter(svc, [])
    prov = _FakeProvider("não deveria ser chamado")
    _com_provedor(svc, prov)
    out = await _pedir_gravacao(svc, str(a.id), [])
    assert any(r.tool_request for r in out)
    assert prov.chamadas == []


@pytest.mark.asyncio
async def test_freio_responde_com_o_texto_da_ultima_rodada():
    a = _entry(name="rel.pdf", sha256="d" * 64)
    svc = _svc(store=_FakeStore([a]))
    _spy_reenter(svc, [])
    _com_provedor(svc, _FakeProvider("A fatura rel.pdf já está na sua Área de Trabalho."))
    passos = [_passo("saved", str(a.id), sha="d" * 64), _passo("identical", str(a.id), sha="d" * 64),
              _passo("identical", str(a.id), sha="d" * 64)]
    out = await _pedir_gravacao(svc, str(a.id), passos)
    assert out[-1].is_final and out[-1].message == "A fatura rel.pdf já está na sua Área de Trabalho."
    assert svc.sessions.added[-1]["content"] == out[-1].message


@pytest.mark.asyncio
async def test_despacho_leva_sha256_e_tamanho_para_o_desktop_conferir():
    a = _entry(name="rel.pdf", sha256="e" * 64, size_bytes=4321)
    svc = _svc(store=_FakeStore([a]))
    out = await _pedir_gravacao(svc, str(a.id), [])
    req = next(r for r in out if r.tool_request)
    args = json.loads(req.tool_request["arguments"])
    assert args["sha256"] == "e" * 64 and args["size_bytes"] == 4321


@pytest.mark.asyncio
async def test_identical_do_desktop_conta_como_entregue_sem_dizer_que_regravou():
    from modules.desktop.ai_service import _entregues_no_mac

    svc = _svc()
    rec: list = []
    _spy_reenter(svc, rec)
    await _collect(svc._confirm_file_delivery(
        uuid4(), success=True,
        result='{"status": "identical", "path": "/Users/d/Desktop/rel.pdf", "sha256": "' + "e" * 64 + '"}',
        error=None, user_message="salva", pend={"tool_name": "save_generated_file", "file_id": "f-1", "steps": []},
        slog=None, trace=None,
    ))
    passo = rec[0]["steps"][-1]
    assert passo["status"] == "identical" and passo["sha256"] == "e" * 64
    assert _entregues_no_mac(rec[0]["steps"]) == ["rel.pdf"]
    assert "mesmo conteúdo" in rec[0]["extra_note"] and "nada foi regravado" in rec[0]["extra_note"]


@pytest.mark.asyncio
async def test_actuation_depth_cap_stops_the_loop():
    """O teto é rede de segurança (a guarda real é a repetição) e, ao parar, o
    Neo conta o que já rodou em vez de "me diga o que você quer" (sessão 45bd5ad0)."""
    from modules.desktop.ai_service import _MAX_ACTUATION_DEPTH

    svc = _svc()
    sid = uuid4()
    car = ClientActuationRequested("request_user_file", {"mode": "pick"}, "tc5")
    passos = [{"command": "ffmpeg -i video.mov frames/%04d.jpg", "ok": True, "output": "127 frames"}]
    out = await _collect(svc._emit_client_actuation(
        car, session_id=sid, user_message="de novo", user_id=None,
        metadata=None, trace=None, slog=None, depth=_MAX_ACTUATION_DEPTH, steps=passos,
    ))
    assert not any(r.tool_request for r in out)
    assert out[-1].is_final
    assert "ffmpeg -i video.mov" in out[-1].message


@pytest.mark.asyncio
async def test_three_legit_actuations_no_longer_stop_the_turn():
    svc = _svc()
    car = ClientActuationRequested("request_user_file", {"mode": "pick"}, "tc6")
    out = await _collect(svc._emit_client_actuation(
        car, session_id=uuid4(), user_message="faz no sandbox", user_id=None,
        metadata=None, trace=None, slog=None, depth=3,
    ))
    assert any(r.tool_request for r in out)


@pytest.mark.asyncio
async def test_repeated_shell_command_stops_and_lists_what_ran():
    svc = _svc()
    passos = [{"command": "ls -lh /Users/usuario/Desktop/conversa-l", "ok": True, "output": "..."}]
    car = ClientActuationRequested(
        "run_command", {"command": "ls  -lh /Users/usuario/Desktop/conversa-l"}, "tc7"
    )
    out = await _collect(svc._emit_client_actuation(
        car, session_id=uuid4(), user_message="lista a pasta", user_id=None,
        metadata=None, trace=None, slog=None, depth=1, steps=passos,
    ))
    assert not any(r.command_request for r in out)
    assert out[-1].is_final and "já rodou neste pedido" in out[-1].message


# ── _resume_after_user_file: retomada do PULL ───────────────────────────────


@pytest.mark.asyncio
async def test_resume_cancel_is_friendly_and_final():
    svc = _svc()
    sid = uuid4()
    out = await _collect(svc._resume_after_user_file(
        sid, success=False, result=None, error="usuário não escolheu arquivo",
        user_message="analisa a planilha", pend={}, slog=None, trace=None,
    ))
    assert out[-1].is_final and "não recebi" in out[-1].message.lower()


@pytest.mark.asyncio
async def test_pull_path_do_registro_nao_abre_o_seletor():
    """O outro lado da queixa do usuário: "ele abriu uma caixa de seleção de
    arquivo e pediu para eu selecionar, sendo que ele já sabe o arquivo"."""
    svc = _svc(history=[{"role": "user", "content": "sobe ele para sandbox"}])
    svc._recent_artifacts = _artefatos(
        {"nfse_abril.pdf": "/Users/usuario/Downloads/nfse_abril.pdf"}
    )
    sid = uuid4()
    car = ClientActuationRequested(
        "request_user_file",
        {"mode": "path", "path": "/Users/usuario/Downloads/nfse_abril.pdf", "stage": True},
        "tc9",
    )
    out = await _collect(svc._emit_client_actuation(
        car, session_id=sid, user_message="sobe ele para sandbox", user_id=None,
        metadata=None, trace=None, slog=None,
    ))
    args = next(r for r in out if r.tool_request).tool_request["arguments"]
    assert '"mode": "path"' in args, "caminho conhecido não pode virar seletor"
    assert "nfse_abril.pdf" in args


@pytest.mark.asyncio
async def test_resume_cancel_diz_qual_arquivo_queria():
    """Quando o seletor só abriu porque a guarda derrubou um caminho conhecido,
    fechar o seletor não pode virar "não recebi nenhum arquivo": some com o
    arquivo que o Neo tinha acabado de localizar e contradiz o turno anterior."""
    svc = _svc()
    sid = uuid4()
    out = await _collect(svc._resume_after_user_file(
        sid, success=False, result=None, error="usuário não escolheu arquivo",
        user_message="ler o conteudo dele",
        pend={"downgraded_path": "/Users/usuario/Downloads/nfse_abril.pdf"},
        slog=None, trace=None,
    ))
    msg = out[-1].message
    assert out[-1].is_final
    assert "nfse_abril.pdf" in msg
    assert "não recebi nenhum arquivo" not in msg.lower()


@pytest.mark.asyncio
async def test_resume_falha_de_leitura_volta_ao_cerebro_com_o_passo():
    """E2E 73ebc687: "dá uma olhada nos .txt da pasta" com um arquivo sem permissão. O
    turno acabava em "Não consegui trazer o arquivo" e os outros nunca eram lidos."""
    svc = _svc()
    rec: list = []
    _spy_reenter(svc, rec)
    sid = uuid4()
    out = await _collect(svc._resume_after_user_file(
        sid, success=False, result=None, error="Não consegui ler o arquivo: Permission denied (os error 13)",
        user_message="dá uma olhada nos .txt da pasta ~/x",
        pend={"path": "/Users/example/x/contas.txt", "steps": [{"command": "ls ~/x", "ok": True, "output": "contas.txt"}]},
        slog=None, trace=None,
    ))
    assert out[-1].message == "[reentrada]"
    passo = rec[0]["steps"][-1]
    assert passo["caminho_puxado"] == "/Users/example/x/contas.txt" and not passo["ok"]
    assert "Permission denied" in passo["error"]
    assert len(rec[0]["steps"]) == 2
    assert "contas.txt" in rec[0]["extra_note"] and "não pôde ser trazido" in rec[0]["extra_note"]


@pytest.mark.asyncio
async def test_resume_success_catalogs_and_reenters():
    entry = _entry(name="vendas.csv")
    svc = _svc(store=_FakeStore([entry]))
    rec: list = []
    _spy_reenter(svc, rec)
    sid = uuid4()
    result = f'{{"file_id": "{entry.id}", "name": "vendas.csv", "size_bytes": 2048}}'
    out = await _collect(svc._resume_after_user_file(
        sid, success=True, result=result, error=None,
        user_message="quantas unidades a região Norte vendeu?",
        pend={"stage": False, "path": "/Users/example/vendas.csv"},
        slog=None, trace=None,
    ))
    # Sticky: o arquivo puxado vale pro resto da conversa.
    assert str(entry.id) in svc._session_attachments[str(sid)]
    # Re-entrou no cognitivo com a nota do arquivo recém-recebido.
    assert rec and "RECÉM-RECEBIDO" in rec[0]["extra_note"]
    recibo = rec[0]["steps"][-1]
    assert recibo["caminho_puxado"] == "/Users/example/vendas.csv"
    assert recibo["ok"] and str(entry.id) in recibo["output"]
    assert out[-1].message == "[reentrada]"


@pytest.mark.asyncio
async def test_resume_success_with_stage_materializes_in_workspace():
    entry = _entry(name="script.py")
    store = _FakeStore([entry], staged_path="/workspace/files/script.py")
    svc = _svc(store=store)
    rec: list = []
    _spy_reenter(svc, rec)
    sid = uuid4()
    result = f'{{"id": "{entry.id}", "name": "script.py"}}'  # cliente pode mandar `id`
    await _collect(svc._resume_after_user_file(
        sid, success=True, result=result, error=None,
        user_message="roda esse script", pend={"stage": True}, slog=None, trace=None,
    ))
    assert store.stage_calls == [str(entry.id)]
    assert "/workspace/files/script.py" in rec[0]["extra_note"]


# ── _confirm_file_delivery: retomada do PUSH ────────────────────────────────


@pytest.mark.asyncio
async def test_delivery_saved_reenters_para_continuar():
    """Entregar UM arquivo não encerra o turno.

    `save_generated_file` entrega um por chamada. Fechar aqui fazia "põe os 6
    PDFs na pasta" virar um por turno, com o usuário cutucando a cada um — na
    sessão 8c449cb8 ele teve que dizer "e os outros? era pra ser os 6" e "tem
    mais ainda", e ainda assim só 3 dos 6 chegaram. O orçamento nunca foi o
    limite (`_MAX_ACTUATION_DEPTH` = 16): faltava perguntar ao cérebro.
    """
    svc = _svc()
    sid = uuid4()
    notas: list[str] = []

    from modules.desktop.ai_service import AIServiceResponse

    async def _fake_reenter(session_id, *, user_message, pend, extra_note, **kw):
        notas.append(extra_note)
        yield AIServiceResponse(
            intent=IntentType.DIRECT_RESPONSE, session_id=session_id,
            message="Pronto, salvei.", is_final=True, iterations=1,
        )

    svc._reenter_cognitive = _fake_reenter
    out = await _collect(svc._confirm_file_delivery(
        sid, success=True, result='{"status": "saved", "path": "/Users/d/Desktop/rel.pdf"}',
        error=None, user_message="salva no desktop", pend={}, slog=None, trace=None,
    ))
    assert out[-1].is_final
    assert notas, "sucesso tem que reentrar no cognitivo"
    assert "/Users/d/Desktop/rel.pdf" in notas[0]
    assert "PRÓXIMO" in notas[0], "a nota tem que cobrar a continuação"


@pytest.mark.asyncio
async def test_delivery_saved_poe_a_gravacao_no_historico_do_turno():
    """Sessão 6d398b86: o `saved` ficava fora de `pend.steps`.

    Sem o passo, a retomada não tinha a seção "JÁ FEZ", o teto de escritas não contava
    e o modelo regravava ou buscava de novo (8 gravações do mesmo arquivo). A/B da F0:
    sem o passo 0 de 6 concluem; com ele, 6 de 6.
    """
    from modules.desktop.ai_service import _actuation_counts, _render_actuation_steps

    svc = _svc()
    rec: list = []
    _spy_reenter(svc, rec)
    pend = {"tool_name": "save_generated_file", "file_id": "f-1", "steps": []}
    await _collect(svc._confirm_file_delivery(
        uuid4(), success=True, result='{"status": "saved", "path": "/Users/d/Desktop/rel.pdf"}',
        error=None, user_message="salva", pend=pend, slog=None, trace=None,
    ))
    passos = rec[0]["steps"]
    assert passos and passos[-1]["tool"] == "save_generated_file"
    assert passos[-1]["status"] == "saved" and passos[-1]["file_id"] == "f-1"
    assert passos[-1]["path"] == "/Users/d/Desktop/rel.pdf"
    # O teto de escritas passa a enxergar a gravação.
    assert _actuation_counts(passos) == (0, 1)
    # A seção do transcript aparece, com o nome do arquivo.
    assert "JÁ FEZ" in _render_actuation_steps(passos) and "rel.pdf" in _render_actuation_steps(passos)
    # E a nota lista o que já foi entregue.
    assert "Já entregues neste turno: rel.pdf" in rec[0]["extra_note"]


@pytest.mark.asyncio
async def test_delivery_conflict_poe_o_passo_sem_contar_como_entregue():
    from modules.desktop.ai_service import _entregues_no_mac

    svc = _svc()
    rec: list = []
    _spy_reenter(svc, rec)
    anterior = {"command": "save_generated_file a.pdf", "tool": "save_generated_file", "ok": True,
                "status": "saved", "name": "a.pdf", "path": "/Users/d/Desktop/a.pdf"}
    result = (
        '{"status": "conflict", "path": "/Users/d/Desktop/rel.pdf", '
        '"existing": {"name": "rel.pdf", "size_bytes": 2148000}}'
    )
    await _collect(svc._confirm_file_delivery(
        uuid4(), success=True, result=result, error=None, user_message="salva",
        pend={"tool_name": "save_generated_file", "steps": [anterior]}, slog=None, trace=None,
    ))
    passos = rec[0]["steps"]
    assert [p["status"] for p in passos] == ["saved", "conflict"]
    assert "NÃO gravou" in passos[-1]["output"] and "Nada foi sobrescrito" in passos[-1]["output"]
    # Conflito não entrega: só o que ficou no disco entra na lista.
    assert _entregues_no_mac(passos) == ["a.pdf"]


@pytest.mark.asyncio
async def test_delivery_chave_desligada_volta_ao_comportamento_antigo(monkeypatch):
    from shared import ajustes as mod

    real = mod.ajustes()
    falso = real.model_copy(update={"cerebro": real.cerebro.model_copy(update={"passos_da_entrega": False})})
    monkeypatch.setattr(mod, "ajustes", lambda: falso)
    import modules.desktop.ai_service as ai

    monkeypatch.setattr(ai, "ajustes", lambda: falso)

    svc = _svc()
    rec: list = []
    _spy_reenter(svc, rec)
    await _collect(svc._confirm_file_delivery(
        uuid4(), success=True, result='{"status": "saved", "path": "/Users/d/Desktop/rel.pdf"}',
        error=None, user_message="salva", pend={"tool_name": "save_generated_file", "steps": []},
        slog=None, trace=None,
    ))
    assert rec[0]["steps"] is None


@pytest.mark.asyncio
async def test_delivery_failure_reports_error():
    svc = _svc()
    sid = uuid4()
    out = await _collect(svc._confirm_file_delivery(
        sid, success=False, result=None, error="pasta protegida",
        user_message="salva aí", pend={}, slog=None, trace=None,
    ))
    assert out[-1].is_final and "pasta protegida" in out[-1].message


@pytest.mark.asyncio
async def test_delivery_conflict_reenters_with_existing_metadata():
    """Colisão: NÃO sobrescreve — re-entra pro cérebro decidir/perguntar, com os dados do existente."""
    svc = _svc()
    rec: list = []
    _spy_reenter(svc, rec)
    sid = uuid4()
    result = (
        '{"status": "conflict", "path": "/Users/d/Desktop/rel.pdf", '
        '"existing": {"name": "rel.pdf", "size_bytes": 2148000, "modified_at": "2026-07-24 09:10"}}'
    )
    out = await _collect(svc._confirm_file_delivery(
        sid, success=True, result=result, error=None,
        user_message="salva no desktop", pend={}, slog=None, trace=None,
    ))
    assert rec, "conflito deveria re-entrar no cognitivo"
    note = rec[0]["extra_note"]
    assert "CONFLITO" in note and "rel.pdf" in note and "overwrite=true" in note
    assert out[-1].message == "[reentrada]"


@pytest.mark.asyncio
async def test_pull_path_com_til_sai_expandido_pelo_home_do_desktop():
    """Sessão 916fe494: o desktop não expande "~" no upload e devolvia ENOENT."""
    pedido = "Transcreve o vídeo ~/Downloads/superxandao-pichau.mp4 e me mostra o texto."
    svc = _svc(history=[{"role": "user", "content": pedido}])
    sid = uuid4()
    car = ClientActuationRequested(
        "request_user_file", {"mode": "path", "path": "~/Downloads/superxandao-pichau.mp4", "stage": True}, "tc9"
    )
    out = await _collect(svc._emit_client_actuation(
        car, session_id=sid, user_message=pedido, user_id=None,
        metadata={"client": "neo-desktop-tauri", "home_dir": "/Users/usuario"}, trace=None, slog=None,
    ))
    req = next(r for r in out if r.tool_request)
    args = req.tool_request["arguments"]
    assert '"mode": "path"' in args
    assert '"/Users/usuario/Downloads/superxandao-pichau.mp4"' in args
    assert "~/" not in args


def test_home_expandido_so_mexe_no_til():
    from modules.desktop.ai_service import _home_expandido

    md = {"home_dir": "/Users/usuario/"}
    assert _home_expandido("~/Downloads/a b.mp4", md) == "/Users/usuario/Downloads/a b.mp4"
    assert _home_expandido("~", md) == "/Users/usuario"
    assert _home_expandido("/tmp/x", md) == "/tmp/x"
    assert _home_expandido("~outro/x", md) == "~outro/x"
    assert _home_expandido("~/x", None) == "~/x"


@pytest.mark.asyncio
async def test_rotulo_de_midia_atravessa_a_retomada():
    """Sem o rótulo, o aviso de fala × tela sumia no turno que já tem o vídeo no sandbox."""
    pedido = "faz a transcrição do vídeo ~/Downloads/aula.mp4"
    svc = _svc(history=[{"role": "user", "content": pedido}])
    sid = uuid4()
    car = ClientActuationRequested(
        "request_user_file", {"mode": "path", "path": "~/Downloads/aula.mp4", "stage": True}, "tc10"
    )
    await _collect(svc._emit_client_actuation(
        car, session_id=sid, user_message=pedido, user_id=None,
        metadata={"home_dir": "/Users/usuario"}, trace=None, slog=None, midia="fala",
    ))
    pend = svc._pending_actuations[str(sid)]
    assert pend["midia"] == "fala"

    vistas = []

    async def _hdr(sid_, user_message, history, decision, trace, sys_context, **kw):
        vistas.append(decision)
        if False:
            yield None

    async def _vazio(*a, **k):
        return "", {}, False

    svc._handle_direct_response = _hdr
    # A retomada monta o contexto do sistema numa função só (fai_20261207_8x4r).
    svc._contexto_do_sistema = _vazio
    await _collect(svc._reenter_cognitive(
        sid, user_message=pedido, pend=pend, extra_note=None, slog=None, trace=None,
    ))
    assert vistas and vistas[0].midia == "fala"


# ── Destino fora da pasta citada (fai_20261206_s4ui) ────────────────────────

_PEDIDO_PASTA = "salva a fatura na pasta neo-teste-f1 da minha area de trabalho"


async def _gravar_em(svc, file_id: str, destino: str, steps: list, pedido: str = _PEDIDO_PASTA):
    car = ClientActuationRequested(
        "save_generated_file", {"file_id": file_id, "file_name": "rel.pdf", "destination": destino}, "tc9",
    )
    return await _collect(svc._emit_client_actuation(
        car, session_id=uuid4(), user_message=pedido, user_id=None,
        metadata=_MD_MAC, trace=None, slog=None, depth=1, steps=steps,
    ))


@pytest.mark.asyncio
async def test_destino_fora_da_area_de_trabalho_citada_volta_ao_cerebro_sem_despachar():
    a = _entry(name="rel.pdf", sha256="f" * 64)
    svc = _svc(store=_FakeStore([a]))
    rec: list = []
    _spy_reenter(svc, rec)
    out = await _gravar_em(svc, str(a.id), "/Users/d/neo-teste-f1", [])
    assert not any(r.tool_request for r in out)
    assert "destination=`desktop/neo-teste-f1`" in rec[-1]["extra_note"]

    # O cérebro insiste no mesmo destino depois da nota: grava.
    out = await _gravar_em(svc, str(a.id), "/Users/d/neo-teste-f1", rec[-1]["steps"])
    assert any(r.tool_request for r in out)


@pytest.mark.asyncio
async def test_destino_com_atalho_e_subpasta_vai_absoluto_ao_desktop():
    a = _entry(name="rel.pdf", sha256="f" * 64)
    svc = _svc(store=_FakeStore([a]))
    out = await _gravar_em(svc, str(a.id), "desktop/neo-teste-f1", [])
    args = json.loads(next(r for r in out if r.tool_request).tool_request["arguments"])
    assert args["destination"] == "/Users/d/Desktop/neo-teste-f1"


@pytest.mark.asyncio
async def test_write_file_fora_da_pasta_citada_volta_ao_cerebro():
    svc = _svc()
    rec: list = []
    _spy_reenter(svc, rec)
    car = ClientActuationRequested("write_file", {"path": "/Users/d/notas/a.md", "content": "oi"}, "tc10")
    out = await _collect(svc._emit_client_actuation(
        car, session_id=uuid4(), user_message="cria a.md na pasta notas do desktop", user_id=None,
        metadata=_MD_MAC, trace=None, slog=None, depth=1, steps=[],
    ))
    assert not any(r.tool_request for r in out)
    assert "path=`desktop/notas/a.md`" in rec[-1]["extra_note"]
