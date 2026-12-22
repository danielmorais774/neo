"""O lote dentro e fora do turno, com o JobManager de verdade (docs/busca-por-item-plan.md §4.4)."""
import asyncio
from datetime import datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest

from core.entrega.turno import ValidationGuard, desfecho_de
from core.jobs.manager import JobManager
from core.liveness import bind_andamento
from core.lote import recibo, servico as mod
from core.lote.gerente import Achado, NaoAchou, Transitorio
from core.lote.livro import ENTREGUE, FALHOU, NAO_ENCONTRADO, PENDENTE, Lote
from core.lote.servico import ServicoDeLote
from core.lote.tools import LOTE_TOOLS, LoteToolExecutor, resumo_para_o_historico
from db.models.agent_job import AgentJob, job_reatavel
from shared.ajustes import Ajustes
from shared.types import ToolCall

USER, SESSAO = uuid4(), uuid4()


class Banco:
    def __init__(self):
        self.jobs, self.historico = {}, []

    async def create_agent_job(self, job):
        job.created_at = datetime.utcnow()
        self.jobs[job.id] = job
        return job

    async def update_agent_job(self, job_id, **campos):
        self.historico.append(campos)
        for k, v in campos.items():
            setattr(self.jobs[job_id], k, v)
        return self.jobs[job_id]

    async def get_agent_job(self, job_id):
        return self.jobs.get(job_id)

    async def list_agent_jobs(self, user_id, limit=50):
        return [j for j in self.jobs.values() if j.user_id == user_id]


class Dispatcher:
    def __init__(self):
        self.avisos = []

    async def dispatch(self, job):
        if job.notify_policy != "silent":
            self.avisos.append(job)


class Adaptador:
    """Cada nome tem a sua regra: exceção, evento a esperar, ou nada (entrega na hora)."""

    fontes = ("a",)

    def __init__(self, regras):
        self.regras, self.buscados = regras, []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        pass

    def limite(self, fonte):
        return 9

    def retomar(self, fonte):
        pass

    async def preparar(self, nomes):
        pass

    async def tentar(self, fonte, nome, usadas):
        self.buscados.append(nome)
        regra = self.regras.get(nome)
        if isinstance(regra, asyncio.Event):
            await regra.wait()
        elif regra is not None:
            raise regra

        async def guardar():
            return {"file_id": str(uuid4()), "name": f"{nome}.jpg", "size_bytes": 1,
                    "licenca": "CC0", "licenca_conferida": nome != "sem licença"}

        return Achado(f"chave-{nome}", guardar)


@pytest.fixture
def mesa(monkeypatch):
    padrao = Ajustes().lote.model_dump()
    ajustes = SimpleNamespace(lote=SimpleNamespace(**{**padrao, "prazo_turno_s": 1.0, "espera_s": 0.0, "tentativa_s": 30.0}))
    monkeypatch.setattr(mod, "ajustes", lambda: ajustes)

    def montar(regras=None, banco=None):
        banco, saida = banco or Banco(), Dispatcher()
        jobs = JobManager(db=banco, sandbox=SimpleNamespace(), dispatcher=saida)
        ad = Adaptador(regras or {})
        svc = ServicoDeLote(db=banco, jobs=jobs, store=None, adaptador=lambda lote, job: ad)
        jobs.set_lote_runner(svc.rodar)
        return SimpleNamespace(
            banco=banco, saida=saida, jobs=jobs, ad=ad, svc=svc, cfg=ajustes.lote,
            tool=LoteToolExecutor(svc, user_id=USER, session_id=SESSAO, turn_id="t1"),
        )

    return montar


async def chamar(m, **args):
    r = await m.tool.execute_tool_call(ToolCall(id="1", name="neo_buscar_por_item", arguments=args))
    return r.result, r


async def assentar(m):
    for tarefa in list(m.jobs._active.values()):
        await asyncio.wait({tarefa}, timeout=2)


@pytest.mark.asyncio
async def test_termina_no_turno_e_so_o_turno_conta(mesa):
    m = mesa({"y": NaoAchou("sem_candidato")})
    r, _ = await chamar(m, itens=["x", "y", "z"], tipo="imagem", contexto="raça")
    await assentar(m)
    assert (r["ok"], r["entregues"], r["total"], r["em_segundo_plano"]) == (True, 2, 3, False)
    job = next(iter(m.banco.jobs.values()))
    assert job.status == "completed" and job.notify_policy == "silent" and m.saida.avisos == []
    assert Lote.de_json(job.extra_metadata["lote"]).terminado  # o livro gravado é o que o turno viu
    assert m.svc._esperas == {}


@pytest.mark.asyncio
async def test_passou_do_prazo_entrega_o_que_tem_e_avisa_so_o_resto(mesa):
    solta = asyncio.Event()
    m = mesa({"lento": solta, "nada": NaoAchou()})
    m.cfg.prazo_turno_s = 1.0
    r, _ = await chamar(m, itens=["x", "nada", "lento"], tipo="imagem")
    assert r["em_segundo_plano"] and r["entregues"] == 1 and "Tarefas" in r["desfecho"]["texto"]
    assert "tento de novo" not in r["desfecho"]["texto"]  # ainda não acabou
    assert m.saida.avisos == []
    solta.set()
    await assentar(m)
    (aviso,) = m.saida.avisos
    entrega = aviso.extra_metadata["entrega"]
    assert "2 de 3" in entrega["conclusao"]
    assert [f for f in entrega["fatos"] if "IMAGE" in f] == [f for f in entrega["fatos"] if "|lento]]" in f]
    assert not any("nada" in f for f in entrega["fatos"])  # a falta já tinha sido dita no turno
    assert [f["name"] for f in aviso.extra_metadata["files"]] == ["lento.jpg"]


@pytest.mark.asyncio
async def test_turno_cancelado_nao_perde_o_trabalho(mesa):
    solta = asyncio.Event()
    m = mesa({"lento": solta})
    turno = asyncio.create_task(chamar(m, itens=["x", "lento"], tipo="imagem"))
    await asyncio.sleep(0.1)
    turno.cancel()
    with pytest.raises(asyncio.CancelledError):
        await turno
    solta.set()
    await assentar(m)
    (aviso,) = m.saida.avisos
    assert len(aviso.extra_metadata["files"]) == 2  # nada foi mostrado: tudo vem no aviso


@pytest.mark.asyncio
async def test_job_cancelado_solta_o_turno_com_desfecho(mesa):
    m = mesa({"lento": asyncio.Event()})
    m.cfg.prazo_turno_s = 30.0
    turno = asyncio.create_task(chamar(m, itens=["x", "lento"], tipo="imagem"))
    await asyncio.sleep(0.1)
    next(iter(m.jobs._active.values())).cancel()
    r, _ = await asyncio.wait_for(turno, 3)
    assert {i["item"]: i["estado"] for i in r["itens"]} == {"x": ENTREGUE, "lento": FALHOU}
    assert "cancelada" in r["desfecho"]["texto"]


@pytest.mark.asyncio
async def test_reinicio_retoma_so_os_pendentes(mesa):
    lote = Lote.de_nomes("imagem", ["x", "y", "z"])
    lote.itens[0].estado, lote.itens[0].resultado = ENTREGUE, {"file_id": "f", "name": "x.jpg", "chave": "chave-x"}
    job = AgentJob(user_id=USER, session_id=SESSAO, kind="lote", title="t", status="running",
                   extra_metadata={"lote": lote.to_json()})
    assert job_reatavel(job)
    m = mesa()
    await m.banco.create_agent_job(job)
    m.jobs.iniciar(job)
    await assentar(m)
    assert sorted(m.ad.buscados) == ["y", "z"] and job.status == "completed"
    assert len(m.saida.avisos) == 1 and "Achei as" in job.extra_metadata["entrega"]["conclusao"]


@pytest.mark.asyncio
async def test_lote_nao_espera_atras_de_tres_jobs(mesa):
    m = mesa()
    for _ in range(3):
        await m.jobs._sem.acquire()  # as três vagas ocupadas por navegadores
    r, _ = await chamar(m, itens=["x"], tipo="imagem")
    assert r["entregues"] == 1


@pytest.mark.asyncio
async def test_runner_que_cai_nao_prende_o_turno(mesa):
    m = mesa()

    def quebra(lote, job):
        raise RuntimeError("adaptador fora")

    m.svc._adaptador = quebra
    r, _ = await asyncio.wait_for(chamar(m, itens=["x", "y"], tipo="imagem"), 3)
    await assentar(m)
    assert r["ok"] is False and all(i["estado"] == FALHOU for i in r["itens"])


@pytest.mark.asyncio
async def test_de_novo_so_o_que_faltou(mesa):
    regras = {"y": NaoAchou(), "z": Transitorio("queda")}
    m = mesa(regras)
    r, _ = await chamar(m, itens=["x", "y", "z"], tipo="imagem", contexto="raça")
    await assentar(m)
    m.ad.buscados.clear()
    regras.clear()
    m.ad.regras = {}
    r, _ = await chamar(m, itens=[], tipo="imagem", so_faltantes=True, lote_id="id-copiado-errado")
    await assentar(m)
    assert sorted(m.ad.buscados) == ["y", "z"] and r["entregues"] == 2
    assert (await chamar(m, itens=[], tipo="imagem", so_faltantes=True))[0]["erro"] == "nada_faltou"


@pytest.mark.asyncio
async def test_recusas_da_tool(mesa):
    m = mesa()
    assert (await chamar(m, itens=[], tipo="imagem"))[0]["erro"] == "itens_vazios"
    assert (await chamar(m, itens=[f"i{n}" for n in range(41)], tipo="imagem"))[0]["erro"] == "itens_demais"
    assert (await chamar(m, itens=[], tipo="imagem", so_faltantes=True))[0]["erro"] == "sem_lote"
    assert m.banco.jobs == {}
    r, _ = await chamar(m, itens="Poodle, Beagle; Boxer", tipo="imagem")  # a lista num texto só
    assert r["total"] == 3


@pytest.mark.asyncio
async def test_andamento_vai_para_a_bolha(mesa):
    linhas = []
    bind_andamento(lambda texto, tool: linhas.append((texto, tool)))
    try:
        await chamar(mesa({"lento": asyncio.Event()}), itens=["x", "lento"], tipo="imagem")
    finally:
        bind_andamento(None)
    assert linhas[0] == ("buscando item por item (0 de 2)", "neo_buscar_por_item")


# ── o que o usuário lê ──────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_modelo_que_omite_faltantes_e_fotos_nao_as_esconde(mesa):
    m = mesa({n: NaoAchou("sem_candidato") for n in ("Beagle", "Boxer", "Pug")})
    r, bruto = await chamar(m, itens=["Poodle", "Beagle", "Boxer", "Pug", "sem licença"], tipo="imagem")
    chave, desfecho = desfecho_de("neo_buscar_por_item", bruto)
    guarda = ValidationGuard(2)
    from core.entrega.turno import com_desfechos

    final, _ = com_desfechos("Prontinho, aqui estão todas as fotos.", [desfecho])
    for trecho in ("**2 de 5**", "Beagle", "Boxer", "Pug", "|Poodle]]", "Licença não conferida", "tento de novo"):
        assert trecho in final, trecho
    assert chave == f"lote:{r['lote_id']}" and guarda is not None
    # O que o modelo já disse com as próprias palavras não se repete.
    dito = "Achei 2 de 5 fotos. Faltaram Beagle, Boxer e Pug: não achei foto segura."
    assert com_desfechos(dito, [desfecho])[0].count("Beagle") == 1


def test_recibo_em_cada_desfecho():
    lote = Lote.de_nomes("imagem", ["a", "b"])
    assert recibo.partes(lote, segue=True)[0][0].startswith("Continuo buscando os itens (2)")
    for i in lote.itens:
        i.estado, i.motivo = NAO_ENCONTRADO, "ambiguo"
    textos = [t for t, _ in recibo.partes(lote)]
    assert textos[0] == "Não achei nenhuma das 2 imagens." and "mais de uma coisa" in textos[1]
    for n, i in enumerate(lote.itens):
        i.estado, i.resultado = ENTREGUE, {"file_id": f"0000000{n}", "licenca_conferida": True}
    lote.itens[0].nome = "a|b]]x"
    textos = [t for t, _ in recibo.partes(lote)]
    assert textos == ["Achei as **2 imagens**, uma busca por item.", "[[IMAGE:file:00000000|a b))x]]", "[[IMAGE:file:00000001|b]]"]
    assert lote.com(PENDENTE) == []


@pytest.mark.asyncio
async def test_cliente_sem_imagem_recebe_cartoes_e_nenhum_marcador(mesa):
    m = mesa()
    m.tool.mostra_imagens = False
    r, _ = await chamar(m, itens=["x"], tipo="imagem")
    assert len(r["cartoes"]) == 1 and "[[IMAGE" not in r["desfecho"]["texto"]


@pytest.mark.asyncio
async def test_resumo_do_historico_leva_os_arquivos(mesa):
    r, _ = await chamar(mesa({"y": NaoAchou()}), itens=["x", "y"], tipo="imagem")
    linha = resumo_para_o_historico(r)
    assert linha["summary"] == "1 de 2 itens entregues; faltou y" and linha["arquivos"][0]["item"] == "x"
    assert "async_job" not in linha and linha["recibo"] is True
    assert "recibo" not in resumo_para_o_historico({"ok": False, "erro": "itens_vazios"})
    assert resumo_para_o_historico({**r, "em_segundo_plano": True})["job_id"] == r["job_id"]


def test_a_tool_nao_entra_no_registro_do_classificador():
    from core.router.intent_router import SKILL_OWNED_TOOL_PREFIXES

    assert LOTE_TOOLS[0].name.startswith(SKILL_OWNED_TOOL_PREFIXES)


@pytest.mark.asyncio
async def test_link_de_markdown_para_o_catalogo_vira_texto():
    from core.composition.publication import screen_catalog_delivery

    fid = uuid4()

    class Catalogo:
        async def get(self, _):
            return SimpleNamespace(status="available", meta_json={}, user_id=USER)

    texto, _, _ = await screen_catalog_delivery(
        Catalogo(), USER, f"| Poodle | [Baixar](file:{fid}) |\n[site](https://x.com) [[IMAGE:file:{fid}|Poodle]]")
    assert texto == f"| Poodle | Baixar |\n[site](https://x.com) [[IMAGE:file:{fid}|Poodle]]"


# ── as guardas do laço conhecem o recibo ────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("cartoes", [True, False])
@pytest.mark.parametrize("fala", [
    "Estou buscando as bandeiras. Te aviso assim que o lote estiver pronto para download.",
    "Prontinho, aqui estão as fotos, é só baixar.",
])
async def test_fala_sobre_o_lote_nao_ganha_rodada_extra(mesa, monkeypatch, fala, cartoes):
    """session-4ce4614e: a guarda pediu `file_save` e o modelo se desculpou pelo que era verdade."""
    from tests.test_cognitive_tool_loop import _Resp, _ScriptedProvider, _svc  # o laço de verdade

    m = mesa({"lento": asyncio.Event()} if "aviso" in fala else {})
    m.tool.mostra_imagens = not cartoes
    chamada = ToolCall(id="1", name="neo_buscar_por_item", arguments={"itens": ["x", "lento"], "tipo": "imagem"})
    provedor = _ScriptedProvider([_Resp(tool_calls=[chamada]), _Resp(fala), _Resp("RODADA EXTRA"), _Resp("OUTRA")])
    texto = await _svc()._run_cognitive_tool_loop(
        provider=provedor, messages=[], req_model=None, model_name="m", provider_name="p",
        tools=list(LOTE_TOOLS), tool_executor=m.tool, slog=None, trace=None, tool_trace=[], produced_files=[],
    )
    assert texto.startswith(fala) and len(provedor.tool_flags) == 2
    assert ("Continuo buscando" in texto) is ("aviso" in fala)
    assert ("|x]]" in texto) is not cartoes


# ── a mesma lista outra vez (session-3cd719f8) ───────────────────────────────
@pytest.mark.asyncio
async def test_lista_ja_entregue_volta_sem_buscar_e_sem_repetir_as_fotos(mesa):
    m = mesa({"y": NaoAchou()})
    r1, _ = await chamar(m, itens=["Shih-tzu", "Pug", "Beagle"], tipo="imagem", contexto="raça")
    await assentar(m)
    r2, _ = await chamar(m, itens=["shih tzu", "PUG", "Beagle"], tipo="imagem", contexto="outra frase", midia="foto")
    assert r2["ja_entregue"] and "desfecho" not in r2 and len(m.banco.jobs) == 1 and len(m.ad.buscados) == 3
    assert [i["file_id"] for i in r2["itens"]] == [i["file_id"] for i in r1["itens"]]
    assert "composicao_fotos(ultima_busca=true)" in r2["proximo_passo"]
    resumo = resumo_para_o_historico(r2)
    assert resumo["ok"] and "arquivos" not in resumo and "recibo" not in resumo  # o registro já os tem
    # Só parte da lista também já foi entregue.
    assert (await chamar(m, itens=["Pug"], tipo="imagem"))[0]["ja_entregue"]


@pytest.mark.asyncio
async def test_o_que_nao_foi_entregue_assim_busca_de_verdade(mesa):
    m = mesa({"nada": NaoAchou()})
    await chamar(m, itens=["Pug", "nada"], tipo="imagem")
    await assentar(m)
    for args in (
        {"itens": ["Pug", "Husky"]},                     # um item novo
        {"itens": ["Pug", "nada"]},                      # um que faltou
        {"itens": ["Pug"], "midia": "logo"},             # outra coisa do mesmo nome
        {"itens": ["Pug"], "uso": "comercial"},          # exige licença conferida
    ):
        antes = len(m.banco.jobs)
        r, _ = await chamar(m, tipo="imagem", **args)
        await assentar(m)
        assert not r.get("ja_entregue") and len(m.banco.jobs) == antes + 1, args


@pytest.mark.asyncio
async def test_arquivo_apagado_do_catalogo_busca_de_novo(mesa):
    m = mesa()
    await chamar(m, itens=["Pug"], tipo="imagem")
    await assentar(m)

    async def get(fid):
        return SimpleNamespace(status="expired")

    m.svc.store = SimpleNamespace(get=get)
    r, _ = await chamar(m, itens=["Pug"], tipo="imagem")
    assert not r.get("ja_entregue") and len(m.banco.jobs) == 2
