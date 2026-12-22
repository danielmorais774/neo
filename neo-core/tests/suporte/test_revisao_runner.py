"""G7 F4 — o job `revisao` de ponta a ponta, com GitHub, sandbox e modelo de mentira."""

from __future__ import annotations

import json
import uuid
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.suporte import estados
from core.suporte.conferencia import FALHOU, OK, Item
from core.suporte.github import GithubIndisponivel, PRVisto
from core.suporte.issue import texto_da_issue
from core.suporte.revisao import build_revisao_runner, corpo_da_review, novo_job_de_revisao, numero_do_pr
from core.suporte.revisor import Parecer, Veredito
from core.suporte.conferencia import Conferencia
from db.models.agent_job import AgentJob

FIX = json.loads((Path(__file__).parent / "fixtures" / "pr4.json").read_text())
PR_URL = "https://github.com/danielmorais774/forno-azul-demo/pull/4"
REMETENTE = "Maria Silva <maria.silva@cliente.test>"
FICHA = {
    "classe": "bug", "regra": "R2", "site_segue_a_regra": False,
    "resumo": "Pedido de R$ 80,00 exatos paga entrega de R$ 8,00.",
    "reproducao": ["Adicionar 1 Margherita e 1 Portuguesa", "Abrir o carrinho"],
    "esperado": "Entrega grátis", "atual": "Entrega R$ 8,00", "nomes_citados": ["Maria Silva"],
}
TITULO, _ = texto_da_issue(FICHA, REMETENTE)


def _cfg(**rev):
    revisao = dict(
        revisores=["neo"], github_credencial_review="gh-escrita", evento_review="comment", espera_ci_s=30,
        teto_diff_chars=60000, sufixos_de_teste=[".test.ts"], pasta_de_trabalho="/workspace/revisao",
        sandbox_timeout_s=60, arquivos_de_dependencia=["package.json", "package-lock.json"],
        arquivos_proibidos=[".github/", "vercel.json", "scripts/", "package.json"],
    )
    revisao.update(rev)
    return SimpleNamespace(suporte=SimpleNamespace(
        github_credencial="gh-leitura", repo_remoto="github.com/danielmorais774/forno-azul-demo",
        regras_arquivo="REGRAS.md", max_voltas_revisao=2, revisao=SimpleNamespace(**revisao),
    ))


CODERS: dict = {}


def _coder_de(chamado, status="completed", sessao="sess-1"):
    coder = AgentJob(
        kind="claude_code", title="Coder do chamado: R2: x", status=status, user_id=chamado.user_id, session_id=chamado.session_id,
        spec_json={"papel": "coder", "chamado_id": str(chamado.id), "pasta": "/coder", "device_id": "mac-1", "modelo": "sonnet",
                   "liberadas": ["Bash(npm test)"], "negadas": [".github/**"], "then": "x"},
        extra_metadata={"claude": {"session_id": sessao, "cwd": "/coder", "tarefa_id": "t1", "rodadas": 2}},
    )
    return coder


def _chamado(estado=estados.REVISANDO, voltas=0, com_coder=True):
    c = AgentJob(
        kind="chamado", title="Chamado: x", status="completed", user_id=uuid.uuid4(), session_id=uuid.uuid4(),
        spec_json={"uid": "7", "de": REMETENTE, "assunto": "Entrega"},
        extra_metadata={"chamado": {"estado": estado, "ficha": FICHA, "voltas": voltas, "historico": [], "pr_url": PR_URL}},
    )
    if com_coder:
        coder = _coder_de(c)
        CODERS[c.id] = coder
        c.extra_metadata["chamado"]["coder_job_id"] = str(coder.id)
    return c


class Db:
    def __init__(self, *jobs):
        self.jobs = {j.id: j for j in jobs}
        for j in jobs:
            if j.id in CODERS:
                self.jobs[CODERS[j.id].id] = CODERS[j.id]

    async def create_agent_job(self, job):
        self.jobs[job.id] = job
        return job

    async def get_agent_job(self, i):
        return self.jobs.get(i)

    async def update_agent_job(self, i, **campos):
        for k, v in campos.items():
            setattr(self.jobs[i], k, v)


class Store:
    def __init__(self, ausente=()):
        self.ausente = set(ausente)

    async def resolve(self, rotulo):
        if rotulo in self.ausente:
            return None
        return SimpleNamespace(kind="token"), f"segredo-{rotulo}"


def _pr(**kw):
    pr = PRVisto.de_respostas(FIX["pr"], FIX["files"], FIX["commits"], FIX["runs"], FIX["diff"])
    return replace(pr, estado="open", mergeado=False, **kw)


class Leitura:
    def __init__(self, token, repo, *, pr=None, issue_titulo=TITULO, sequencia=None):
        self.pr_ = pr or _pr()
        self.sequencia = list(sequencia or [])
        self.issue_titulo = issue_titulo

    async def ver(self, n):
        return self.sequencia.pop(0) if self.sequencia else self.pr_

    async def issue(self, n):
        if self.issue_titulo is None:
            raise GithubIndisponivel("404")
        return {"number": n, "title": self.issue_titulo}

    async def arquivo(self, caminho, ref):
        return f"# {caminho}\nconteudo"


class Escrita:
    postadas: list = []
    falha = False

    def __init__(self, token, repo):
        self.token = token

    async def postar_review(self, n, sha, evento, corpo):
        if Escrita.falha:
            raise GithubIndisponivel("403")
        Escrita.postadas.append((n, sha, evento, corpo, self.token))
        return {"id": 1, "html_url": f"https://github.com/x/y/pull/{n}#pullrequestreview-1"}


class Llm:
    def __init__(self, resposta):
        self.resposta = resposta

    async def complete(self, system, user, *, max_tokens):
        if isinstance(self.resposta, Exception):
            raise self.resposta
        return self.resposta


APROVA = '{"veredito":"aprovado","itens":[],"resumo":"Troca > por >= e testa os R$ 80,00.","verificacoes":[{"codigo":"C1","ok":true,"nota":"regra segue em src/regras/entrega.ts:8"}]}'
PEDE = '{"veredito":"ajustes","itens":[{"codigo":"C6","arquivo":"src/x.ts","linha":4,"problema":"refatorou fora do escopo"}],"resumo":"escopo"}'


PROVAS: list = []


def _montar(db, *, llm=APROVA, leitura=None, cfg=None, store=None, c4="ok", sandbox=object(), dorme=None):
    Escrita.postadas, Escrita.falha = [], False
    PROVAS.clear()

    async def provar(pr, leit, sb, **kw):
        PROVAS.append(pr.head_sha)
        return Item("C4", c4, "falhou na main e passou no PR" if c4 == OK else "sem medir")

    async def dormir(s):
        if dorme is not None:
            dorme.append(s)

    async def fab():
        return Llm(llm)

    return build_revisao_runner(
        db=db, get_store=lambda: store or Store(), ajustes=lambda: cfg or _cfg(), llm_factory=fab, sandbox=sandbox,
        dormir=dormir, leitura_de=leitura or Leitura, escrita_de=Escrita, provar=provar,
    )


def _job(chamado, volta=0):
    j = novo_job_de_revisao(chamado, volta=volta)
    return j


def _estado(c):
    return c.extra_metadata["chamado"]["estado"]


@pytest.mark.asyncio
async def test_pr_bom_e_aprovado_posta_comentario_e_espera_o_merge():
    c = _chamado()
    r = await _montar(Db(c))(_job(c))
    assert PROVAS == [_pr().head_sha]  # o C4 rodou
    assert r["status"] == "completed" and _estado(c) == estados.AGUARDANDO_MERGE
    [(n, sha, evento, corpo, token)] = Escrita.postadas
    assert (n, evento, token) == (4, "COMMENT", "segredo-gh-escrita") and sha == _pr().head_sha
    assert "APROVADO" in corpo and "maria" not in corpo.lower()
    assert "✅ **C1** — regra segue em src/regras/entrega.ts:8" in corpo
    info = c.extra_metadata["chamado"]
    assert info["issue_numero"] == 3 and info["revisoes"][0]["resultado"] == "aprovado"
    assert "APROVADO" in r["extra_metadata"]["texto_literal"] and "aguardando o seu merge" in r["extra_metadata"]["texto_literal"]
    assert r["user_id"] == c.user_id and r["session_id"] == c.session_id


@pytest.mark.asyncio
async def test_modo_approve_usa_approve_e_request_changes():
    cfg = _cfg(evento_review="approve")
    c = _chamado()
    await _montar(Db(c), cfg=cfg)(_job(c))
    assert Escrita.postadas[0][2] == "APPROVE"
    c = _chamado()
    await _montar(Db(c), cfg=cfg, llm=PEDE)(_job(c))
    assert Escrita.postadas[0][2] == "REQUEST_CHANGES"


@pytest.mark.asyncio
async def test_revisor_pede_ajuste_guarda_os_itens_e_a_volta_so_conta_quando_o_coder_ajusta():
    c = _chamado()
    r = await _montar(Db(c), llm=PEDE)(_job(c))
    info = c.extra_metadata["chamado"]
    assert info["estado"] == estados.AJUSTANDO and info["voltas"] == 0
    assert info["ajustes_pedidos"] == ["C6 src/x.ts:4 — refatorou fora do escopo"]
    assert "PEDE AJUSTES" in r["extra_metadata"]["texto_literal"] and "volta 1 de 2" in r["extra_metadata"]["texto_literal"]


@pytest.mark.asyncio
async def test_estourou_o_teto_de_voltas_pergunta_ao_daniel():
    c = _chamado(voltas=2)
    r = await _montar(Db(c), llm=PEDE)(_job(c, volta=2))
    assert _estado(c) == estados.AGUARDANDO_DANIEL and "aguardando você" in r["extra_metadata"]["texto_literal"]


@pytest.mark.asyncio
async def test_conferencia_reprovada_vence_o_revisor_que_aprovou():
    c = _chamado()
    pr = replace(_pr(), corpo="sem close")
    r = await _montar(Db(c), leitura=lambda t, rp: Leitura(t, rp, pr=pr))(_job(c))
    assert _estado(c) == estados.AJUSTANDO
    assert "C8" in r["extra_metadata"]["texto_literal"]


@pytest.mark.asyncio
async def test_issue_com_titulo_diferente_reprova_o_c8():
    c = _chamado()
    await _montar(Db(c), leitura=lambda t, rp: Leitura(t, rp, issue_titulo="Outra coisa"))(_job(c))
    assert _estado(c) == estados.AJUSTANDO
    assert any("C8" in i for i in c.extra_metadata["chamado"]["ajustes_pedidos"])


@pytest.mark.asyncio
async def test_pr_que_toca_dependencia_nao_roda_no_sandbox():
    c = _chamado()
    pr = replace(_pr(), arquivos=_pr().arquivos + ["package.json"])
    r = await _montar(Db(c), leitura=lambda t, rp: Leitura(t, rp, pr=pr))(_job(c))
    assert _estado(c) == estados.AJUSTANDO and PROVAS == []
    assert "não rodei o código do PR" in str(Escrita.postadas[0][3])


@pytest.mark.asyncio
async def test_nao_medir_o_c4_e_inconclusivo_nao_posta_nem_incomoda_o_coder():
    c = _chamado()
    r = await _montar(Db(c), c4="nao_medido")(_job(c))
    assert _estado(c) == estados.AGUARDANDO_DANIEL and Escrita.postadas == []
    assert "INCONCLUSIVO" in r["extra_metadata"]["texto_literal"]
    assert c.extra_metadata["chamado"]["ajustes_pedidos"] == []


@pytest.mark.asyncio
async def test_ci_pendente_espera_em_codigo_ate_ficar_verde():
    c = _chamado()
    rodando = replace(_pr(), runs=[{**_pr().runs[0], "status": "in_progress", "conclusion": None}])
    dorme: list = []
    await _montar(Db(c), leitura=lambda t, rp: Leitura(t, rp, pr=rodando, sequencia=[rodando, _pr()]), dorme=dorme)(_job(c))
    assert dorme == [15] and _estado(c) == estados.AGUARDANDO_MERGE


@pytest.mark.asyncio
async def test_ci_que_nao_termina_vira_inconclusivo():
    c = _chamado()
    rodando = replace(_pr(), runs=[{**_pr().runs[0], "status": "in_progress", "conclusion": None}])
    await _montar(Db(c), leitura=lambda t, rp: Leitura(t, rp, pr=rodando), cfg=_cfg(espera_ci_s=30))(_job(c))
    assert _estado(c) == estados.AGUARDANDO_DANIEL


@pytest.mark.asyncio
async def test_falha_do_nosso_lado_vai_ao_daniel_e_nunca_ao_coder():
    for kw in (
        dict(llm=RuntimeError("402 sem crédito")),
        dict(store=Store(ausente={"gh-leitura"})),
        dict(leitura=lambda t, rp: (_ for _ in ()).throw(GithubIndisponivel("fora"))),
    ):
        c = _chamado()
        r = await _montar(Db(c), **kw)(_job(c))
        assert r["status"] == "failed" and _estado(c) == estados.AGUARDANDO_DANIEL, kw
        assert "NÃO fechou" in r["extra_metadata"]["texto_literal"]
        assert c.extra_metadata["chamado"]["revisao_erro"]


@pytest.mark.asyncio
async def test_review_que_nao_posta_nao_derruba_a_revisao():
    c = _chamado()
    runner = _montar(Db(c))
    Escrita.falha = True
    r = await runner(_job(c))
    assert _estado(c) == estados.AGUARDANDO_MERGE and "não foi postada" in r["extra_metadata"]["texto_literal"]
    c = _chamado()
    r = await _montar(Db(c), store=Store(ausente={"gh-escrita"}))(_job(c))
    assert _estado(c) == estados.AGUARDANDO_MERGE and "não foi postada" in r["extra_metadata"]["texto_literal"]


@pytest.mark.asyncio
async def test_sem_credencial_de_escrita_so_avisa_no_chat():
    c = _chamado()
    r = await _montar(Db(c), cfg=_cfg(github_credencial_review=""))(_job(c))
    assert Escrita.postadas == [] and "não foi postada" in r["extra_metadata"]["texto_literal"]


@pytest.mark.asyncio
async def test_mesmo_commit_nao_e_revisado_duas_vezes_e_chamado_fora_de_revisando_nao_e_tocado():
    c = _chamado()
    runner = _montar(Db(c))
    await runner(_job(c))
    c.extra_metadata["chamado"]["estado"] = estados.REVISANDO  # simula reattach depois de reinício
    Escrita.postadas.clear()
    r = await runner(_job(c))
    assert Escrita.postadas == [] and "já foi revisado" in r["extra_metadata"]["texto_literal"]
    assert _estado(c) == estados.AGUARDANDO_MERGE  # não fica preso em `revisando`
    c2 = _chamado(estados.RESOLVIDO)
    r = await _montar(Db(c2))(_job(c2))
    assert r["notify_policy"] == "silent" and _estado(c2) == estados.RESOLVIDO and Escrita.postadas == []


@pytest.mark.asyncio
async def test_pr_fechado_ou_de_outro_repo_nao_e_revisado():
    c = _chamado()
    fechado = replace(_pr(), estado="closed", mergeado=True)
    r = await _montar(Db(c), leitura=lambda t, rp: Leitura(t, rp, pr=fechado))(_job(c))
    assert r["status"] == "failed" and "não está aberto" in r["extra_metadata"]["texto_literal"]
    c = _chamado()
    c.extra_metadata["chamado"]["pr_url"] = "https://github.com/outro/repo/pull/4"
    r = await _montar(Db(c))(_job(c))
    assert r["status"] == "failed" and _estado(c) == estados.AGUARDANDO_DANIEL


@pytest.mark.asyncio
async def test_job_sem_chamado_falha_calado():
    r = await _montar(Db())(AgentJob(kind="revisao", title="x", spec_json={"chamado_id": str(uuid.uuid4())}))
    assert r["status"] == "failed" and r["notify_policy"] == "silent"


def test_review_nao_leva_dado_de_cliente_mesmo_se_o_texto_do_revisor_trouxer():
    # a guarda final é do runner; aqui o corpo montado a partir de itens limpos fica limpo
    conf = Conferencia([Item("C5", OK, "CI verde")])
    p = Parecer(veredito="ajustes", itens=[{"codigo": "C6", "problema": "fora do escopo"}], revisor="neo", resumo="ok")
    corpo = corpo_da_review(Veredito("ajustes", ["x"], "o revisor pediu ajustes", "neo"), conf, p, volta=1, head_sha="a" * 40)
    assert "volta 2" in corpo and "C6" in corpo and "aaaaaaa" in corpo


@pytest.mark.asyncio
async def test_review_com_dado_de_cliente_apaga_so_o_trecho_e_mantem_a_analise():
    c = _chamado()
    vaza = '{"veredito":"ajustes","itens":[{"codigo":"C6","problema":"o cliente maria.silva@cliente.test reclamou do banner"}],"resumo":"Maria Silva citada"}'
    await _montar(Db(c), llm=vaza)(_job(c))
    corpo = Escrita.postadas[0][3]
    assert "maria.silva" not in corpo.lower() and "Maria Silva" not in corpo
    assert "reclamou do banner" in corpo and "Conferência em código" in corpo
    assert "ficaram no chat" not in corpo


@pytest.mark.asyncio
async def test_cliente_que_e_o_proprio_daniel_nao_apaga_a_review():
    """PR #6: o remetente do ensaio era 'Daniel Morais' e o cabeçalho citava o Daniel."""
    c = _chamado()
    c.spec_json["de"] = "Daniel Morais <d@x.test>"
    c.extra_metadata["chamado"]["ficha"] = {**FICHA, "nomes_citados": ["Daniel Morais"]}
    await _montar(Db(c), leitura=lambda t, rp: Leitura(t, rp, issue_titulo=texto_da_issue(FICHA, "Daniel Morais <d@x.test>")[0]))(_job(c))
    corpo = Escrita.postadas[0][3]
    assert "APROVADO" in corpo and "Conferência em código" in corpo and "ficaram no chat" not in corpo


def test_numero_do_pr():
    assert numero_do_pr(PR_URL) == 4
    with pytest.raises(GithubIndisponivel):
        numero_do_pr("https://exemplo.test/x")


@pytest.mark.asyncio
async def test_issue_que_nao_da_para_ler_e_inconclusivo_nao_reprova():
    """PR #6 (21/11/2026): token sem Issues: read deu 403 e o C8 reprovou um PR correto."""
    c = _chamado()
    r = await _montar(Db(c), leitura=lambda t, rp: Leitura(t, rp, issue_titulo=None))(_job(c))
    assert _estado(c) == estados.AGUARDANDO_DANIEL and Escrita.postadas == []
    assert c.extra_metadata["chamado"]["ajustes_pedidos"] == []
    texto = r["extra_metadata"]["texto_literal"]
    assert "C8" in texto and "INCONCLUSIVO" in texto
    assert "teto" not in texto and "revisa o PR de novo" in texto


# ── revisar de novo (sessão 65851bb3: sem esta tool o pedido foi parar no navegador) ──

from core.suporte.revisao import RevisaoRecusada, escolher_para_revisar, pedir_revisao


def test_pedir_revisao_volta_a_revisando_sem_contar_volta_e_forca_o_mesmo_commit():
    c = _chamado(estados.AJUSTANDO, voltas=1)
    c.extra_metadata["chamado"]["revisao_erro"] = "x"
    meta, job = pedir_revisao(c)
    assert meta["chamado"]["estado"] == estados.REVISANDO and meta["chamado"]["voltas"] == 1
    assert "revisao_erro" not in meta["chamado"]
    assert job.kind == "revisao" and job.spec_json["forcar"] is True and job.spec_json["volta"] == 1


def test_pedir_revisao_recusa_o_que_nao_tem_pr_ou_ja_esta_revisando():
    with pytest.raises(RevisaoRecusada, match="já está rodando"):
        pedir_revisao(_chamado(estados.REVISANDO))
    c = _chamado(estados.FICHA_PRONTA)
    with pytest.raises(RevisaoRecusada):
        pedir_revisao(c)


def test_escolher_sem_id_so_com_um_candidato():
    a, b = _chamado(estados.AJUSTANDO), _chamado(estados.ENCERRADO)
    assert escolher_para_revisar([a, b]) is a
    with pytest.raises(RevisaoRecusada, match="há 2"):
        escolher_para_revisar([a, _chamado(estados.AGUARDANDO_MERGE)])
    assert escolher_para_revisar([a, _chamado(estados.AGUARDANDO_MERGE)], str(a.id)[:8]) is a


@pytest.mark.asyncio
async def test_revisao_forcada_revisa_o_commit_ja_revisado():
    c = _chamado()
    runner = _montar(Db(c), llm=PEDE)
    await runner(_job(c))
    assert _estado(c) == estados.AJUSTANDO
    meta, job = pedir_revisao(c)
    c.extra_metadata = meta
    runner = _montar(Db(c))
    r = await runner(job)
    assert _estado(c) == estados.AGUARDANDO_MERGE and len(Escrita.postadas) == 1
    assert len(c.extra_metadata["chamado"]["revisoes"]) == 2


def test_gate_nega_chamado_revisar_em_turno_contaminado():
    from core.authority import NEGAR, PERMITIR, TurnAuthority, evaluate
    assert evaluate("chamado_revisar", TurnAuthority()).efeito == PERMITIR
    a = TurnAuthority()
    a.taint("colagem")
    assert evaluate("chamado_revisar", a).efeito == NEGAR


# ── G8: o laço revisor → coder ───────────────────────────────────────────

from core.suporte.ajuste import AjusteRecusado, ajustar_a_pedido, texto_do_ajuste


def _ajustes_criados(db):
    return [j for j in db.jobs.values() if j.kind == "claude_code" and (j.spec_json or {}).get("ajuste_de_revisao")]


@pytest.mark.asyncio
async def test_ajustes_do_revisor_viram_um_ajuste_do_coder_na_mesma_sessao():
    c = _chamado()
    db = Db(c)
    r = await _montar(db, llm=PEDE)(_job(c))
    [aj] = _ajustes_criados(db)
    s = aj.spec_json
    assert s["claude"]["session_id"] == "sess-1" and s["claude"]["sessao_iniciada"] is True
    from core.suporte.papeis import NEGADAS_DO_CODER, PERMITIDAS_DO_CODER
    assert s["pasta"] == "/coder" and s["liberadas"] == list(PERMITIDAS_DO_CODER) and s["negadas"] == list(NEGADAS_DO_CODER)
    assert "then" not in s and s["papel"] == "coder" and s["chamado_id"] == str(c.id)
    assert s["instrucao_inicial"].startswith("[Mensagem do Neo")
    assert "C6 src/x.ts:4 — refatorou fora do escopo" in s["instrucao_inicial"] and "PR #4" in s["instrucao_inicial"]
    assert "não faça merge" in s["instrucao_inicial"].lower() or "não faça merge" in s["instrucao_inicial"]
    assert aj.status == "queued" and aj.user_id == c.user_id and aj.session_id == c.session_id
    info = c.extra_metadata["chamado"]
    assert info["estado"] == estados.AJUSTANDO and info["coder_job_id"] == str(aj.id)
    assert "Mandei os itens acima ao coder" in r["extra_metadata"]["texto_literal"]


@pytest.mark.asyncio
async def test_sem_job_do_coder_o_ajuste_nao_sai_e_o_chamado_vai_ao_daniel_sem_ficar_parado():
    c = _chamado(com_coder=False)
    db = Db(c)
    r = await _montar(db, llm=PEDE)(_job(c))
    assert _estado(c) == estados.AGUARDANDO_DANIEL and _ajustes_criados(db) == []
    t = r["extra_metadata"]["texto_literal"]
    assert "NÃO chegaram ao coder" in t and "o ajuste NÃO chegou" in t


@pytest.mark.asyncio
async def test_coder_ainda_rodando_ou_sem_sessao_nao_recebe_ajuste():
    for status, sessao in (("running", "s"), ("completed", "")):
        c = _chamado()
        CODERS[c.id].status = status
        CODERS[c.id].extra_metadata = {"claude": {"session_id": sessao}}
        db = Db(c)
        await _montar(db, llm=PEDE)(_job(c))
        assert _estado(c) == estados.AGUARDANDO_DANIEL and _ajustes_criados(db) == [], status


@pytest.mark.asyncio
async def test_fim_do_coder_em_ajustando_volta_a_revisando_e_enfileira_a_revisao_nova():
    from core.suporte.ciclo import evento_do_coder, registrar_resultado_do_coder
    c = _chamado(estados.AJUSTANDO, voltas=1)
    db = Db(c)
    ajuste = SimpleNamespace(id="aj-1")
    sem_pr = SimpleNamespace(status="completed", pr_url="", resumo="ok")
    assert evento_do_coder(sem_pr, estados.AJUSTANDO) == "coder_ajustou"
    assert evento_do_coder(SimpleNamespace(status="failed", pr_url="", resumo=""), estados.AJUSTANDO) == "coder_falhou"
    com = lambda: SimpleNamespace(suporte=SimpleNamespace(github_credencial="gh", revisao=SimpleNamespace(revisores=["neo"])))  # noqa: E731
    await registrar_resultado_do_coder(db, str(c.id), ajuste, sem_pr, ajustes=com)
    assert _estado(c) == estados.REVISANDO and c.extra_metadata["chamado"]["voltas"] == 2  # o ajuste contou
    [rev] = [j for j in db.jobs.values() if j.kind == "revisao"]
    assert rev.spec_json["volta"] == 2 and rev.spec_json["chamado_id"] == str(c.id)


@pytest.mark.asyncio
async def test_coder_que_falha_no_ajuste_vai_ao_daniel():
    from core.suporte.ciclo import registrar_resultado_do_coder
    c = _chamado(estados.AJUSTANDO, voltas=1)
    await registrar_resultado_do_coder(Db(c), str(c.id), SimpleNamespace(id="aj"), SimpleNamespace(status="failed", pr_url="", resumo="npm test quebrou"))
    assert _estado(c) == estados.AGUARDANDO_DANIEL and "npm test quebrou" in c.extra_metadata["chamado"]["coder_erro"]


@pytest.mark.asyncio
async def test_teto_de_voltas_pergunta_e_ajusta_mesmo_assim_manda_de_novo():
    c = _chamado(voltas=2)
    db = Db(c)
    r = await _montar(db, llm=PEDE)(_job(c, volta=2))
    t = r["extra_metadata"]["texto_literal"]
    assert _estado(c) == estados.AGUARDANDO_DANIEL and _ajustes_criados(db) == []
    assert "ajusta mesmo assim" in t and "deixa" in t and "2 voltas" in t
    meta = await ajustar_a_pedido(db, c, max_voltas=2)
    assert meta["chamado"]["estado"] == estados.AJUSTANDO
    [aj] = _ajustes_criados(db)
    assert "O Daniel mandou ajustar" in aj.spec_json["instrucao_inicial"]
    assert meta["chamado"]["coder_job_id"] == str(aj.id)


@pytest.mark.asyncio
async def test_ajustar_a_pedido_recusa_o_que_nao_espera_decisao_ou_nao_tem_apontamento():
    with pytest.raises(AjusteRecusado, match="espera a sua decisão"):
        await ajustar_a_pedido(Db(), _chamado(estados.AGUARDANDO_MERGE), max_voltas=2)
    vazio = _chamado(estados.AGUARDANDO_DANIEL)
    with pytest.raises(AjusteRecusado, match="apontamentos"):
        await ajustar_a_pedido(Db(vazio), vazio, max_voltas=2)


def test_texto_do_ajuste_limita_e_trata_apontamento_como_lista_a_verificar():
    longo = "x" * 5000
    t = texto_do_ajuste(6, [longo, "C6 a.ts:1 — fora do escopo"] + ["i"] * 30, volta=1, max_voltas=2)
    assert len(t) < 7000 and t.count("\n- ") == 10
    assert "contradiz o REGRAS.md" in t and "MESMA branch" in t


@pytest.mark.asyncio
async def test_tool_chamado_ajustar_ajusta_ou_deixa():
    from core.jobs.executor import JobToolExecutor
    ex = object.__new__(JobToolExecutor)
    c = _chamado(estados.AGUARDANDO_DANIEL, voltas=2)
    c.extra_metadata["chamado"]["ajustes_pedidos"] = ["C6 a.ts:1 — fora do escopo"]
    db = Db(c)
    db.list_agent_jobs = lambda *a, **k: _async([c])
    ex.db = db
    r = await ex._chamado_ajustar({})
    assert r["ok"] and r["estado"] == estados.AJUSTANDO and len(_ajustes_criados(db)) == 1
    c2 = _chamado(estados.AGUARDANDO_DANIEL, voltas=2)
    db2 = Db(c2)
    db2.list_agent_jobs = lambda *a, **k: _async([c2])
    ex.db = db2
    r = await ex._chamado_ajustar({"deixar": True})
    assert r["ok"] and r["estado"] == estados.ENCERRADO and _estado(c2) == estados.ENCERRADO and _ajustes_criados(db2) == []
    db2.list_agent_jobs = lambda *a, **k: _async([])
    assert (await ex._chamado_ajustar({}))["ok"] is False


async def _async(valor):
    return valor


# ── revisão do F5 (Opus) ────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_coder_que_termina_o_ajuste_sem_commit_novo_nao_prende_o_chamado():
    c = _chamado()
    runner = _montar(Db(c), llm=PEDE)
    await runner(_job(c))
    assert _estado(c) == estados.AJUSTANDO
    # o coder termina sem push: volta a revisando e a revisão vê o MESMO commit
    c.extra_metadata["chamado"]["estado"] = estados.REVISANDO
    r = await runner(_job(c, volta=1))
    assert _estado(c) == estados.AGUARDANDO_DANIEL and r["status"] == "failed"
    t = r["extra_metadata"]["texto_literal"]
    assert "sem commit novo" in t and "ajusta mesmo assim" in t
    assert c.extra_metadata["chamado"]["ajustes_pedidos"]  # os itens continuam para o 'ajusta mesmo assim'


@pytest.mark.asyncio
async def test_ajuste_vai_para_o_bloco_do_chamado_e_manda_dar_pull(monkeypatch):
    # fai_20261209_529d: nada do chamado cai na conversa que estiver aberta.
    c = _chamado()
    db = Db(c)
    db.get_active_session = lambda user_id=None, service="neo-desktop": _async(
        SimpleNamespace(id="conversa-de-agora", last_activity_at=None, started_at=None) if service == "neo-desktop-tauri" else None
    )
    blocos = []

    async def session_for(store, user_id, block, **kw):
        blocos.append(block.key)
        return "bloco-do-chamado"

    monkeypatch.setattr("core.channels.store.ChannelStore.session_for", session_for)
    r = await _montar(db, llm=PEDE)(_job(c))
    [aj] = _ajustes_criados(db)
    assert aj.session_id == "bloco-do-chamado" and r["session_id"] == "bloco-do-chamado"
    assert set(blocos) == {f"chamado:{c.id}"}
    assert "git pull" in aj.spec_json["instrucao_inicial"]


@pytest.mark.asyncio
async def test_revisar_de_novo_com_o_coder_ajustando_e_recusado():
    from core.jobs.executor import JobToolExecutor
    c = _chamado(estados.AJUSTANDO, voltas=1)
    CODERS[c.id].status = "running"
    db = Db(c)
    db.list_agent_jobs = lambda *a, **k: _async([c])
    ex = object.__new__(JobToolExecutor)
    ex.db = db
    import core.suporte.ciclo as ciclo
    original = ciclo._revisao_ligada
    ciclo._revisao_ligada = lambda _a: True
    try:
        r = await ex._chamado_revisar({})
    finally:
        ciclo._revisao_ligada = original
    assert r["ok"] is False and "ainda está ajustando" in r["error"]
    assert _estado(c) == estados.AJUSTANDO and not [j for j in db.jobs.values() if j.kind == "revisao"]


# ── ensaio do F5 (21/11): o coder parou pedindo `git pull`, fora do perfil ──

def test_perfil_do_coder_libera_so_o_pull_que_avanca():
    from core.suporte.papeis import PERMITIDAS_DO_CODER
    assert "Bash(git pull --ff-only:*)" in PERMITIDAS_DO_CODER
    assert "Bash(git pull:*)" not in PERMITIDAS_DO_CODER
    assert "git pull --ff-only" in texto_do_ajuste(6, ["x"], volta=1, max_voltas=2)


@pytest.mark.asyncio
async def test_ajuste_usa_o_perfil_atual_do_codigo_e_retoma_coder_parado():
    from core.suporte.papeis import NEGADAS_DO_CODER, PERMITIDAS_DO_CODER
    c = _chamado(estados.REVISANDO)
    CODERS[c.id].status = "waiting"
    db = Db(c)
    await _montar(db, llm=PEDE)(_job(c))
    [aj] = _ajustes_criados(db)
    assert aj.spec_json["liberadas"] == list(PERMITIDAS_DO_CODER)
    assert aj.spec_json["negadas"] == list(NEGADAS_DO_CODER)
    assert CODERS[c.id].status == "continued"  # o parado não segue sozinho


@pytest.mark.asyncio
async def test_coder_parado_por_permissao_fora_do_perfil_leva_o_chamado_ao_daniel():
    from core.suporte.ciclo import evento_do_coder, registrar_resultado_do_coder
    recusa = SimpleNamespace(descricao=lambda: "rodar `git pull origin x`")
    parado = SimpleNamespace(status="waiting", pr_url="", resumo="precisa de pull", recusas=[recusa])
    assert evento_do_coder(parado, estados.AJUSTANDO) == "coder_falhou"
    assert evento_do_coder(SimpleNamespace(status="waiting", recusas=[]), estados.AJUSTANDO) is None
    c = _chamado(estados.AJUSTANDO, voltas=1)
    await registrar_resultado_do_coder(Db(c), str(c.id), SimpleNamespace(id="aj"), parado)
    info = c.extra_metadata["chamado"]
    assert info["estado"] == estados.AGUARDANDO_DANIEL and "fora do perfil fixo" in info["coder_erro"] and "git pull" in info["coder_erro"]


def test_pausa_de_tarefa_com_papel_nao_promete_botao():
    from core.claude_code.orquestrador import Orquestrador, Tarefa
    o = object.__new__(Orquestrador)
    o.tarefa = Tarefa(objetivo="x", pasta="/p", papel="coder")
    fim = SimpleNamespace(recusas=[object()], relatorio={})
    t = o._texto_da_pausa(fim, "")
    assert "Não há botão" in t and "Se você liberar" not in t
    o.tarefa = Tarefa(objetivo="x", pasta="/p")
    assert "Se você liberar" in o._texto_da_pausa(fim, "")
