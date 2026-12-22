"""G5 + G6 — a issue sem dado de cliente, o papel de coder e o "abre a correção"."""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from core.authority import NEGAR, PERMITIR, PRINCIPAL_AGENDA, PRINCIPAL_EXTERNO, TurnAuthority, evaluate
from core.claude_code.corpo_local import CorpoLocal
from core.jobs.executor import JobToolExecutor
from core.suporte import estados
from core.suporte.abrir import AberturaRecusada, escolher_chamado, meta_depois_de_abrir, preparar
from core.suporte.ciclo import evento_do_coder, registrar_resultado_do_coder
from core.suporte.issue import IssueRecusada, conferir_sem_dado_de_cliente, texto_da_issue
from core.suporte.papeis import MODO_DO_CODER, NEGADAS_DO_CODER, PERMITIDAS_DO_CODER, prompt_do_coder
from db.models.agent_job import AgentJob

REMETENTE = "Mariana Lopes <mariana.lopes@cliente.test>"
FICHA = {
    "classe": "bug", "regra": "R2", "site_segue_a_regra": False,
    "resumo": "Carrinho de R$ 80,00 exatos paga entrega de R$ 8,00.",
    "reproducao": ["Adicionar 1 Margherita e 1 Portuguesa", "Abrir o carrinho"],
    "esperado": "Entrega grátis", "atual": "Entrega R$ 8,00",
}
CFG = SimpleNamespace(coder_pasta="/Users/d/Neo/forno-azul/coder", coder_modelo="sonnet")


def _chamado(estado=estados.FICHA_PRONTA, ficha=None, de=REMETENTE, assunto="Cobraram entrega"):
    return AgentJob(
        kind="chamado", title="Chamado: x", status="completed",
        spec_json={"uid": "7", "de": de, "assunto": assunto},
        extra_metadata={"chamado": {"estado": estado, "ficha": FICHA if ficha is None else ficha, "voltas": 0, "historico": []}},
    )


# ── a issue (G5) ─────────────────────────────────────────────────────────

def test_issue_de_bug_sai_sem_dado_de_cliente():
    ficha = {**FICHA, "resumo": "Mariana Lopes fez o pedido #1047 e pagou R$ 8,00 de entrega com R$ 80,00.",
             "reproducao": ["Mariana adiciona 1 Margherita (tel 85 98888-7777)", "Fecha o pedido"]}
    titulo, corpo = texto_da_issue(ficha, REMETENTE)
    tudo = titulo + corpo
    for vazou in ("Mariana", "Lopes", "1047", "98888", "@"):
        assert vazou not in tudo, vazou
    assert titulo.startswith("R2: ") and "## Como reproduzir" in corpo and "1. " in corpo


def test_titulo_da_issue_e_curto():
    titulo, _ = texto_da_issue({**FICHA, "resumo": "x" * 400}, REMETENTE)
    assert len(titulo) <= 90


@pytest.mark.parametrize("ficha,trecho", [
    ({**FICHA, "classe": "nao_e_bug"}, "só um chamado classificado como bug"),
    ({**FICHA, "classe": "suspeito", "motivos_suspeita": ["x"]}, "só um chamado classificado como bug"),
    ({**FICHA, "reproducao": []}, "passos de reprodução"),
])
def test_ficha_que_nao_e_bug_ou_sem_passos_nao_vira_issue(ficha, trecho):
    with pytest.raises(IssueRecusada, match=trecho):
        texto_da_issue(ficha, REMETENTE)


@pytest.mark.parametrize("texto", [
    "fale com maria@x.test", "pedido 1047 atrasou", "ligue (85) 98888-7777",
])
def test_a_guarda_final_recusa_o_que_sobrou(texto):
    with pytest.raises(IssueRecusada):
        conferir_sem_dado_de_cliente(texto, REMETENTE)


def test_a_guarda_final_recusa_o_nome_do_cliente():
    with pytest.raises(IssueRecusada, match="nome"):
        conferir_sem_dado_de_cliente("a Mariana reclamou", REMETENTE)


def test_dinheiro_e_cupom_passam_na_guarda():
    conferir_sem_dado_de_cliente("Margherita R$ 42,00 com BEMVINDO10, total R$ 80,00", REMETENTE)


# ── o papel de coder (G6) ────────────────────────────────────────────────

def test_o_coder_nao_pode_fazer_merge_nem_revisar_nem_mexer_nas_regras():
    for proibida in ("Bash(gh pr merge:*)", "Bash(gh pr review:*)", "Edit(REGRAS.md)", "Write(NORMAS.md)",
                     "Edit(.github/**)", "Edit(package.json)", "Bash(git push --force:*)", "WebFetch",
                     "Bash(npm install:*)", "Bash(curl:*)"):
        assert proibida in NEGADAS_DO_CODER, proibida


def test_nada_e_permitido_e_negado_ao_mesmo_tempo():
    assert not set(PERMITIDAS_DO_CODER) & set(NEGADAS_DO_CODER)


def test_o_coder_pode_o_que_precisa():
    for ok in ("Edit", "Bash(npm test:*)", "Bash(gh pr create:*)", "Bash(gh issue create:*)", "Bash(git push:*)"):
        assert ok in PERMITIDAS_DO_CODER, ok
    assert MODO_DO_CODER == "acceptEdits"


def test_prompt_do_coder_leva_a_issue_e_o_que_nao_muda():
    p = prompt_do_coder("R2: entrega", "## Problema\n\nalgo {com chaves}")
    assert "R2: entrega" in p and "{com chaves}" in p
    assert "Closes #N" in p and "NÃO faça: pare" in p and "Não faça merge" in p


def test_flags_com_negadas_vao_antes_das_liberadas():
    flags = CorpoLocal(None, "mac", modo_permissao="acceptEdits").flags_de_permissao(["Edit", "Read"], ["WebFetch"])
    assert flags == [
        "--permission-mode", "acceptEdits", "--permission-prompts", "none",
        "--disallowedTools", "WebFetch", "--allowedTools", "Edit", "Read",
    ]


def test_flags_sem_negadas_ficam_como_sempre():
    assert CorpoLocal(None, "mac").flags_de_permissao(["Read"]) == [
        "--permission-mode", "auto", "--permission-prompts", "none", "--allowedTools", "Read",
    ]


# ── escolher e preparar (G5 + G6) ────────────────────────────────────────

def test_sem_id_so_abre_se_houver_um_esperando():
    a, b = _chamado(), _chamado()
    assert escolher_chamado([a], "") is a
    with pytest.raises(AberturaRecusada, match="2 chamados esperando"):
        escolher_chamado([a, b], "")
    with pytest.raises(AberturaRecusada, match="não há chamado"):
        escolher_chamado([_chamado(estados.SUSPEITO)], "")


def test_id_por_prefixo():
    a, b = _chamado(), _chamado()
    assert escolher_chamado([a, b], str(b.id)[:8]) is b
    with pytest.raises(AberturaRecusada, match="não achei"):
        escolher_chamado([a], "zzzzzzzz")
    with pytest.raises(AberturaRecusada, match="pelo menos"):
        escolher_chamado([a], "ab")


@pytest.mark.parametrize("estado,trecho", [
    (estados.SUSPEITO, "SUSPEITO"),
    (estados.RESPOSTA_PRONTA, "não é bug"),
    (estados.CODANDO, "já está nele"),
])
def test_so_ficha_pronta_abre(estado, trecho):
    with pytest.raises(AberturaRecusada, match=trecho):
        preparar(_chamado(estado), cfg=CFG, device_id="mac", autoridade=None)


def test_preparo_monta_o_spec_do_coder_sem_o_email():
    prep = preparar(_chamado(), cfg=CFG, device_id="mac-1", autoridade={"principal": "daniel"})
    s = prep.spec_do_coder
    assert s["pasta"] == CFG.coder_pasta and s["device_id"] == "mac-1" and s["papel"] == "coder"
    assert s["modo_permissao"] == "acceptEdits" and s["modelo"] == "sonnet"
    assert s["liberadas"] == list(PERMITIDAS_DO_CODER) and s["negadas"] == list(NEGADAS_DO_CODER)
    assert s["chamado_id"] and s["autoridade"] == {"principal": "daniel"}
    assert prep.titulo in s["objetivo"] and "Mariana" not in s["objetivo"] and "@" not in s["objetivo"]


def test_sem_coder_pasta_recusa():
    with pytest.raises(AberturaRecusada, match="coder_pasta"):
        preparar(_chamado(), cfg=SimpleNamespace(coder_pasta="", coder_modelo="sonnet"), device_id="m", autoridade=None)


def test_ficha_que_vira_issue_recusada_vira_abertura_recusada():
    with pytest.raises(AberturaRecusada, match="não dá para montar a issue"):
        preparar(_chamado(ficha={**FICHA, "reproducao": []}), cfg=CFG, device_id="m", autoridade=None)


def test_meta_depois_de_abrir_anda_ate_codando():
    c = _chamado()
    meta = meta_depois_de_abrir(c, "job-1")
    assert meta["chamado"]["estado"] == estados.CODANDO and meta["chamado"]["coder_job_id"] == "job-1"
    assert meta["chamado"]["ficha"] == FICHA  # a ficha continua lá


# ── o fim do coder (G6) ──────────────────────────────────────────────────

class _Db:
    def __init__(self, *jobs):
        self.jobs = {j.id: j for j in jobs}

    async def get_agent_job(self, job_id):
        return self.jobs.get(job_id)

    async def update_agent_job(self, job_id, **campos):
        for k, v in campos.items():
            setattr(self.jobs[job_id], k, v)

    async def list_agent_jobs(self, user_id=None, *, statuses=None, limit=20, kind=None):
        return [j for j in self.jobs.values() if (kind is None or j.kind == kind)
                and (not statuses or j.status in statuses)]

    async def create_agent_job(self, job):
        self.jobs[job.id] = job
        return job


_SEM_REVISAO = lambda: SimpleNamespace(suporte=SimpleNamespace(github_credencial="", revisao=SimpleNamespace(revisores=[])))  # noqa: E731
_COM_REVISAO = lambda: SimpleNamespace(suporte=SimpleNamespace(github_credencial="gh-leitura", revisao=SimpleNamespace(revisores=["neo"])))  # noqa: E731


def _fim(status="completed", pr_url="", resumo="feito"):
    return SimpleNamespace(status=status, pr_url=pr_url, resumo=resumo)


def test_eventos_do_fim_do_coder():
    assert evento_do_coder(_fim(pr_url="https://github.com/a/b/pull/3")) == "pr_aberto"
    assert evento_do_coder(_fim()) == "coder_falhou"          # terminou sem PR
    assert evento_do_coder(_fim("failed")) == "coder_falhou"
    assert evento_do_coder(_fim("waiting")) is None           # parou numa pergunta: ainda não acabou


@pytest.mark.asyncio
async def test_pr_aberto_grava_a_url_e_o_estado():
    c = _chamado(estados.CODANDO)
    db = _Db(c)
    await registrar_resultado_do_coder(db, str(c.id), SimpleNamespace(id="j1"), _fim(pr_url="https://github.com/a/b/pull/3"), ajustes=_SEM_REVISAO)
    info = c.extra_metadata["chamado"]
    assert info["estado"] == estados.PR_ABERTO and info["pr_url"].endswith("/pull/3") and info["coder_job_id"] == "j1"
    assert info["historico"][-1]["estado"] == estados.PR_ABERTO


@pytest.mark.asyncio
async def test_coder_que_falha_devolve_a_decisao_ao_daniel():
    c = _chamado(estados.CODANDO)
    await registrar_resultado_do_coder(_Db(c), str(c.id), SimpleNamespace(id="j1"), _fim("failed", resumo="npm test quebrou"))
    info = c.extra_metadata["chamado"]
    assert info["estado"] == estados.FICHA_PRONTA and "npm test quebrou" in info["coder_erro"]


@pytest.mark.asyncio
async def test_pergunta_do_coder_nao_mexe_no_chamado():
    c = _chamado(estados.CODANDO)
    await registrar_resultado_do_coder(_Db(c), str(c.id), SimpleNamespace(id="j1"), _fim("waiting"))
    assert c.extra_metadata["chamado"]["estado"] == estados.CODANDO


@pytest.mark.asyncio
async def test_registro_nunca_levanta():
    await registrar_resultado_do_coder(_Db(), "nao-e-uuid", SimpleNamespace(id="j1"), _fim())
    await registrar_resultado_do_coder(_Db(), str(uuid.uuid4()), SimpleNamespace(id="j1"), _fim())


# ── o portão ─────────────────────────────────────────────────────────────

def test_turno_limpo_do_daniel_pode_abrir():
    assert evaluate("chamado_abrir", TurnAuthority()).efeito == PERMITIR


@pytest.mark.parametrize("fonte", ["web_fetch", "email_message", "colagem"])
def test_turno_contaminado_nao_abre(fonte):
    a = TurnAuthority()
    a.taint(fonte)
    assert evaluate("chamado_abrir", a).efeito == NEGAR


@pytest.mark.parametrize("principal", [PRINCIPAL_AGENDA, PRINCIPAL_EXTERNO])
def test_agenda_e_pedido_de_fora_nao_abrem(principal):
    assert evaluate("chamado_abrir", TurnAuthority(principal=principal)).efeito == NEGAR


# ── a tool de ponta a ponta ──────────────────────────────────────────────

class _JM:
    _claude_runner = object()
    poked = False

    def poke(self):
        self.poked = True


class _Corpo:
    def __init__(self, *a, **k):
        pass

    async def saude(self, pasta=""):
        return SimpleNamespace(ok=True, motivo="", pasta_ok=True, pasta_motivo="", versao="2.1")


@pytest.fixture
def tool(monkeypatch):
    import core.claude_code as cc
    import shared.ajustes as aj

    monkeypatch.setattr(cc, "CorpoLocal", _Corpo)
    monkeypatch.setattr(aj, "ajustes", lambda: SimpleNamespace(suporte=CFG))

    def montar(*jobs, ligado=True, mac="mac-1", em_curso=None):
        db = _Db(*jobs)
        ex = JobToolExecutor(db=db, job_manager=_JM(), user_id=uuid.uuid4(), session_id=uuid.uuid4())

        async def _mac():
            return (mac, "" if mac else "o desktop não está aberto")

        async def _curso():
            return em_curso

        monkeypatch.setattr(ex, "_claude_ligado", lambda: ligado)
        monkeypatch.setattr(ex, "_mac_do_claude", _mac)
        monkeypatch.setattr(ex, "_claude_em_curso", _curso)
        return ex, db

    return montar


@pytest.mark.asyncio
async def test_abrir_enfileira_o_coder_e_anda_o_chamado(tool):
    c = _chamado()
    ex, db = tool(c)
    r = await ex._chamado_abrir({})
    assert r["ok"] and r["chamado"] == str(c.id)[:8] and "NÃO fique esperando" in r["note"]
    coder = next(j for j in db.jobs.values() if j.kind == "claude_code")
    assert coder.status == "queued" and coder.notify_policy == "chat"
    assert coder.spec_json["papel"] == "coder" and coder.spec_json["chamado_id"] == str(c.id)
    assert coder.spec_json["pasta"] == CFG.coder_pasta
    assert c.extra_metadata["chamado"]["estado"] == estados.CODANDO
    assert c.extra_metadata["chamado"]["coder_job_id"] == str(coder.id)
    assert ex.jm.poked


@pytest.mark.asyncio
async def test_abrir_recusa_chamado_suspeito_e_nao_enfileira(tool):
    c = _chamado(estados.SUSPEITO)
    ex, db = tool(c)
    r = await ex._chamado_abrir({"chamado": str(c.id)[:8]})
    assert not r["ok"] and "SUSPEITO" in r["error"]
    assert not any(j.kind == "claude_code" for j in db.jobs.values())


@pytest.mark.asyncio
async def test_abrir_com_claude_desligado(tool):
    ex, _ = tool(_chamado(), ligado=False)
    r = await ex._chamado_abrir({})
    assert not r["ok"] and "desligado" in r["error"]


@pytest.mark.asyncio
async def test_abrir_sem_mac_conectado(tool):
    ex, db = tool(_chamado(), mac="")
    r = await ex._chamado_abrir({})
    assert not r["ok"] and "desktop" in r["error"]
    assert not any(j.kind == "claude_code" for j in db.jobs.values())


@pytest.mark.asyncio
async def test_abrir_com_outra_tarefa_do_claude_em_curso(tool):
    ex, db = tool(_chamado(), em_curso=SimpleNamespace(id=uuid.uuid4()))
    r = await ex._chamado_abrir({})
    assert not r["ok"] and "uma por vez" in r["error"]


# ── o "De" nem sempre é quem assina (e o teste real é assim) ──────────────

def test_nome_da_assinatura_sai_da_issue_mesmo_com_outro_nome_no_de():
    ficha = {**FICHA, "nomes_citados": ["Mariana Lopes"],
             "resumo": "Mariana pagou R$ 8,00 de entrega num carrinho de R$ 80,00.",
             "reproducao": ["Adicionar 1 Margherita e 1 Portuguesa", "Fechar (a Mariana reclamou aqui)"]}
    titulo, corpo = texto_da_issue(ficha, "Daniel Morais <remetente@exemplo.test>")
    assert "Mariana" not in titulo + corpo and "Lopes" not in titulo + corpo
    assert "[cliente]" in titulo + corpo


def test_a_guarda_final_tambem_usa_os_nomes_citados():
    with pytest.raises(IssueRecusada, match="nome"):
        conferir_sem_dado_de_cliente("a Mariana reclamou", "Daniel Morais <x@y.test>", ["Mariana Lopes"])


# ── o perfil do coder é fixo (ensaio de 21/11) ───────────────────────────

def _job_do_coder(user_id, *, status="running", papel="coder"):
    return AgentJob(
        user_id=user_id, kind="claude_code", title="Coder do chamado", status=status,
        spec_json={"objetivo": "x", "pasta": "/p", "corpo": "local", "device_id": "mac-1", "papel": papel,
                   "liberadas": ["Edit"], "negadas": ["WebFetch"]},
        extra_metadata={"claude": {"session_id": "s1", "cwd": "/p", "tarefa_id": "t", "recusas": [
            {"ferramenta": "Bash", "entrada": {"command": "npm install"}}]}},
    )


@pytest.mark.asyncio
async def test_liberar_e_ignorado_para_job_com_papel_rodando(tool):
    user = uuid.uuid4()
    coder = _job_do_coder(user)
    ex, db = tool(coder)
    ex.user_id = user
    r = await ex._claude_reply({"job_id": str(coder.id), "mensagem": "Permissão liberada", "liberar": True})
    assert r["ok"] and "NADA foi liberado" in r["aviso"]
    assert coder.spec_json["liberadas"] == ["Edit"]


@pytest.mark.asyncio
async def test_liberar_e_ignorado_para_job_com_papel_esperando_e_nao_amplia_o_perfil(tool):
    user = uuid.uuid4()
    coder = _job_do_coder(user, status="waiting")
    ex, db = tool(coder)
    ex.user_id = user
    r = await ex._claude_reply({"job_id": str(coder.id), "mensagem": "pode instalar", "liberar": True})
    assert r["ok"] and r["liberadas"] == ["Edit"] and "NADA foi liberado" in r["aviso"]
    novo = next(j for j in db.jobs.values() if j.id != coder.id)
    assert novo.spec_json["liberadas"] == ["Edit"] and novo.spec_json["negadas"] == ["WebFetch"]
    assert "liberou estas ações" not in novo.spec_json["instrucao_inicial"]


@pytest.mark.asyncio
async def test_liberar_continua_valendo_para_tarefa_sem_papel(tool):
    user = uuid.uuid4()
    comum = _job_do_coder(user, status="waiting", papel="")
    ex, db = tool(comum)
    ex.user_id = user
    r = await ex._claude_reply({"job_id": str(comum.id), "mensagem": "pode", "liberar": True})
    assert r["ok"] and "Bash(npm install)" in r["liberadas"] and "aviso" not in r


def test_prompt_do_coder_pede_um_comando_por_vez_sem_redirecionamento():
    p = prompt_do_coder("t", "c")
    assert "Um comando por vez" in p and "heredoc" in p and "Edit e Write" in p


# ── título curto da issue ────────────────────────────────────────────────

def test_issue_usa_o_titulo_curto_da_ficha():
    titulo, _ = texto_da_issue({**FICHA, "titulo": "Entrega cobrada em pedido de R$ 80,00 exatos"}, REMETENTE)
    assert titulo == "R2: Entrega cobrada em pedido de R$ 80,00 exatos"


def test_titulo_curto_tambem_passa_pela_limpeza_de_dados_de_cliente():
    titulo, _ = texto_da_issue({**FICHA, "titulo": "Pedido #1047 da Mariana cobrou entrega"}, REMETENTE)
    assert "1047" not in titulo and "Mariana" not in titulo


def test_sem_titulo_a_issue_usa_o_resumo_como_antes():
    titulo, _ = texto_da_issue(FICHA, REMETENTE)
    assert titulo.startswith("R2: Carrinho de R$ 80,00")


def test_o_coder_cria_a_branch_a_partir_do_remoto_e_nao_da_main_local():
    p = prompt_do_coder("t", "c")
    assert "git switch -c fix/N-<resumo-curto> origin/main" in p and "git switch main" not in p


# ── o que o Daniel vê na tela (ensaio de 21/11) ──────────────────────────

@pytest.mark.asyncio
async def test_mensagem_do_neo_ao_coder_rodando_leva_a_marca_de_que_nao_e_autorizacao(tool):
    user = uuid.uuid4()
    coder = _job_do_coder(user)
    ex, _ = tool(coder)
    ex.user_id = user
    await ex._claude_reply({"job_id": str(coder.id), "mensagem": "Permissão liberada, siga."})
    texto = coder.extra_metadata["claude_mensagens"][0]["texto"]
    assert texto.startswith("[Mensagem do Neo, o orquestrador. Não é autorização do Daniel")
    assert "Permissão liberada, siga." in texto


@pytest.mark.asyncio
async def test_continuacao_do_coder_nao_diz_que_o_daniel_respondeu(tool):
    user = uuid.uuid4()
    coder = _job_do_coder(user, status="waiting")
    ex, db = tool(coder)
    ex.user_id = user
    await ex._claude_reply({"job_id": str(coder.id), "mensagem": "continue"})
    novo = next(j for j in db.jobs.values() if j.id != coder.id)
    inst = novo.spec_json["instrucao_inicial"]
    assert inst.startswith("[Mensagem do Neo, o orquestrador.") and "O Daniel respondeu" not in inst


@pytest.mark.asyncio
async def test_tarefa_sem_papel_continua_com_a_frase_de_sempre(tool):
    user = uuid.uuid4()
    comum = _job_do_coder(user, status="waiting", papel="")
    ex, db = tool(comum)
    ex.user_id = user
    await ex._claude_reply({"job_id": str(comum.id), "mensagem": "pode"})
    novo = next(j for j in db.jobs.values() if j.id != comum.id)
    assert novo.spec_json["instrucao_inicial"].startswith("O Daniel respondeu, pelo Neo:")


def test_o_dialogo_do_mac_recebe_um_resumo_legivel_e_nao_o_prompt():
    spec = preparar(_chamado(), cfg=CFG, device_id="m", autoridade=None).spec_do_coder
    resumo = spec["resumo_da_confirmacao"]
    assert resumo.startswith("Corrigir um chamado de suporte") and "CODER" not in resumo
    assert "O merge continua sendo seu" in resumo and len(resumo) < 400


def test_o_orquestrador_manda_o_resumo_para_o_dialogo():
    from core.claude_code.orquestrador import Tarefa

    t = Tarefa(objetivo="Você é o CODER " + "x" * 900, resumo_da_confirmacao="Corrigir o chamado")
    assert (t.resumo_da_confirmacao or t.objetivo)[:600] == "Corrigir o chamado"
    assert Tarefa(objetivo="faça x").resumo_da_confirmacao == ""


def test_prompt_do_coder_manda_ignorar_hooks_do_zion_e_nao_mencionar():
    p = prompt_do_coder("t", "c")
    assert "Zion" in p and "NÃO os mencione" in p


# ── cada chamado é um caso novo (receio do Daniel com o histórico) ───────

@pytest.mark.asyncio
async def test_citar_o_id_de_um_chamado_ja_resolvido_aponta_o_que_espera(tool):
    velho = _chamado(estados.PR_ABERTO)
    novo = _chamado()
    ex, db = tool(velho, novo)
    r = await ex._chamado_abrir({"chamado": str(velho.id)[:8]})
    assert not r["ok"] and "já tem PR" in r["error"]
    assert str(novo.id)[:8] in r["error"] and "SEM o parâmetro `chamado`" in r["error"]
    assert not any(j.kind == "claude_code" for j in db.jobs.values())


@pytest.mark.asyncio
async def test_sem_id_abre_o_novo_mesmo_com_um_resolvido_no_historico(tool):
    velho = _chamado(estados.PR_ABERTO)
    novo = _chamado()
    ex, db = tool(velho, novo)
    r = await ex._chamado_abrir({})
    assert r["ok"] and r["chamado"] == str(novo.id)[:8]
    assert velho.extra_metadata["chamado"]["estado"] == estados.PR_ABERTO  # o antigo não é tocado


@pytest.mark.asyncio
async def test_o_resultado_manda_o_modelo_nao_comparar_com_o_historico(tool):
    ex, _ = tool(_chamado())
    r = await ex._chamado_abrir({})
    assert "chamado NOVO" in r["note"] and "já foi resolvido antes" in r["note"]


def test_a_tool_pede_para_omitir_o_id_e_nao_comparar():
    from core.jobs.tools import JOB_TOOLS

    t = next(x for x in JOB_TOOLS if x.name == "chamado_abrir")
    assert "OMITA" in t.parameters["chamado"].description
    assert "caso NOVO" in t.description


def test_o_coder_ignora_o_historico_do_repositorio():
    assert "Ignore o histórico de commits, PRs e issues" in prompt_do_coder("t", "c")


@pytest.mark.asyncio
async def test_pr_aberto_com_revisao_ligada_vai_a_revisando_e_enfileira_o_job():
    c = _chamado(estados.CODANDO)
    c.user_id, c.session_id = uuid.uuid4(), uuid.uuid4()
    db = _Db(c)
    await registrar_resultado_do_coder(db, str(c.id), SimpleNamespace(id="j1"), _fim(pr_url="https://github.com/a/b/pull/3"), ajustes=_COM_REVISAO)
    assert c.extra_metadata["chamado"]["estado"] == estados.REVISANDO
    [rev] = [j for j in db.jobs.values() if j.kind == "revisao"]
    assert rev.spec_json["chamado_id"] == str(c.id) and rev.spec_json["volta"] == 0
    assert (rev.user_id, rev.session_id) == (c.user_id, c.session_id) and rev.status == "queued"


@pytest.mark.asyncio
async def test_job_que_nao_nasce_devolve_o_chamado_a_pr_aberto():
    c = _chamado(estados.CODANDO)
    db = _Db(c)

    async def quebra(job):
        raise RuntimeError("banco")
    db.create_agent_job = quebra
    await registrar_resultado_do_coder(db, str(c.id), SimpleNamespace(id="j1"), _fim(pr_url="https://github.com/a/b/pull/3"), ajustes=_COM_REVISAO)
    assert c.extra_metadata["chamado"]["estado"] == estados.PR_ABERTO
