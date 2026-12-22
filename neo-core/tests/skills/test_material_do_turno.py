"""Material do turno vence a palavra-chave de skill que lê dado dele.

docs/material-do-turno-e-tabelas-plan.md §3. O caso (session-8dd37b6c): "quanto foi
gastos em cada hora e no total" com um CSV anexado carregou a `financas` pela palavra
"gastos", obrigou tool na 1ª rodada e o extrato do cartão foi parar na resposta. Da
mesma classe no corpus: e-mail colado com "Prezado cliente" carregou `clientes` e o
turno chamou `pks_reveal`.

O conserto é por CLASSE: material (anexo/colagem) × skill que lê dado dele (tabela do
portão). Skill que processa o material (nota-fiscal, compras) segue carregando.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from core.skills.library import SkillLibrary
from core.skills.material import (
    Material,
    consumido,
    estado_novo,
    herdado_da_sessao,
    le_dado_do_usuario,
    material_desta_mensagem,
    palavra_cede,
)
from modules.desktop.ai_service import AIService
from shared import ToolCall, ToolResult
from shared import ajustes as mod_ajustes
from shared.config import get_settings
from shared.types import Message, MessageRole, ToolSchema

PEDIDO = "quanto foi gastos em cada hora e no total"
ANEXO = Material("anexo")
COLAGEM = Material("colagem")


class _Registry:
    def exists(self, name: str) -> bool:
        return True

    def get(self, name: str):
        return SimpleNamespace(name=name)


@pytest.fixture(scope="module")
def lib() -> SkillLibrary:
    library = SkillLibrary(root="skills", settings=get_settings(), tool_registry=_Registry())
    library.load()
    return library


# ── regra pura ─────────────────────────────────────────────────────────────────


def test_material_desta_mensagem():
    assert material_desta_mensagem(anexos=1, colados=0, limiar_colagem=240) == ANEXO
    assert material_desta_mensagem(anexos=0, colados=400, limiar_colagem=240) == COLAGEM
    # 41 caracteres colados (a própria pergunta, como na 8dd37b6c) não é material.
    assert material_desta_mensagem(anexos=0, colados=41, limiar_colagem=240) is None
    assert material_desta_mensagem(anexos=1, colados=400, limiar_colagem=240) == ANEXO


@pytest.mark.parametrize(
    "tools,le",
    [
        (["fin_add_transaction", "fin_statement"], True),  # financas
        (["data_list", "data_add"], True),  # clientes/produtos
        (["sql_query_ro"], True),  # postgres-neo
        (["conferir_cupom"], False),  # nota-fiscal: conta pura
        (["web_search", "web_fetch", "meli_search", "browser_task"], False),  # compras
        (["playlist_youtube"], False),
        ([], False),
    ],
)
def test_le_dado_do_usuario_pela_tabela_do_portao(tools, le):
    assert le_dado_do_usuario(tools) is le
    assert palavra_cede(tools, ANEXO) is le
    assert palavra_cede(tools, None) is False


def test_estado_na_sessao_vale_por_n_mensagens():
    estado = estado_novo(ANEXO, 2)
    assert herdado_da_sessao(estado) == Material("anexo", herdado=True)
    estado = consumido(estado)
    assert herdado_da_sessao(estado) is not None
    assert consumido(estado) is None
    assert estado_novo(ANEXO, 0) is None
    assert herdado_da_sessao({"origem": "outra", "turns_left": 3}) is None


# ── biblioteca, com as skills reais ───────────────────────────────────────────


def test_o_caso_que_falhou(lib):
    assert lib.autoload_for(PEDIDO)[0].name == "financas"  # sem material: igual a antes
    assert lib.autoload_for(PEDIDO, material=ANEXO) is None
    assert [e.name for e in lib.cedidas_ao_material(PEDIDO, None, ANEXO)] == ["financas"]


def test_skill_grudada_tambem_cede(lib):
    assert lib.autoload_for("e só da minimax?", sticky="financas", material=ANEXO.__class__("anexo", True)) is None
    assert [e.name for e in lib.cedidas_ao_material("e só da minimax?", "financas", ANEXO)] == ["financas"]


def test_skill_que_processa_o_material_segue_carregando(lib):
    loaded = lib.autoload_for("lê essa notinha e soma os itens", material=ANEXO)
    assert loaded is not None and loaded[0].name == "nota-fiscal"
    compras = lib.autoload_for("quanto custa isso? acha mais barato", material=ANEXO)
    assert compras is not None and compras[0].name == "compras"


def test_palavra_mista_cede_so_a_skill_que_le_dado(lib):
    # "gastos" (financas) + "notinha" (nota-fiscal): a notinha é o material.
    msg = "confere os gastos dessa notinha"
    loaded = lib.autoload_for(msg, material=ANEXO)
    assert loaded is not None and loaded[0].name == "nota-fiscal"
    assert [e.name for e in lib.cedidas_ao_material(msg, None, ANEXO)] == ["financas"]


def test_email_colado_nao_carrega_clientes(lib):
    msg = "me explica o que esse email quer: Prezado cliente, identificamos uma pendência"
    assert lib.autoload_for(msg)[0].name == "clientes"
    assert lib.autoload_for(msg, material=COLAGEM) is None


def test_aviso_do_catalogo_vira_condicional_com_material(lib):
    sem = lib.catalog_note(PEDIDO)
    assert "⚠️ Esta mensagem casa com `financas`" in sem
    com = lib.catalog_note(PEDIDO, material=ANEXO)
    assert "⚠️ Esta mensagem casa com `financas`" not in com
    assert "o alvo deste pedido é o anexo desta mensagem" in com
    assert "skill_read" in com and "mentira" in com


def test_aviso_misto_cede_a_que_le_dado_e_oferece_a_outra(lib):
    nota = lib.catalog_note("confere os gastos dessa notinha", material=ANEXO)
    assert "`financas`" in nota and "o alvo deste pedido é o anexo" in nota
    # Com material nenhuma palavra é ordem (E2E 85ba0ee1): a nota-fiscal vem como oferta.
    assert "`nota-fiscal`" in nota and "⚠️ Esta mensagem casa com" not in nota


# ── estado na sessão, pelo AIService ──────────────────────────────────────────


class _Db:
    def __init__(self) -> None:
        self.sess = SimpleNamespace(extra_metadata={})
        self.gravacoes = 0

    async def get_conversation_session(self, session_id):
        return self.sess

    async def update_session(self, sess):
        self.gravacoes += 1
        self.sess = sess


def _svc() -> AIService:
    svc = object.__new__(AIService)
    svc.db = _Db()
    svc.settings = SimpleNamespace(neo_paste_taint_enabled=True, neo_paste_taint_min_chars=240)
    return svc


@pytest.fixture
def _ajustes(tmp_path, monkeypatch):
    monkeypatch.setenv("NEO_AJUSTES", str(tmp_path / "neo.toml"))
    monkeypatch.setattr(mod_ajustes, "_cache", None)
    (tmp_path / "neo.toml").write_text("[skills]\nmaterial_turnos = 2\n")


@pytest.mark.asyncio
async def test_anexo_vale_para_as_mensagens_seguintes(_ajustes):
    svc = _svc()
    sid = "8dd37b6c-a772-4b0e-bef2-6d001e665af0"
    com_anexo = {"attachments": '["58c0d0ae-fb6b-4d73-847b-f0fb6689a596"]'}
    assert await svc._material_do_turno(sid, com_anexo) == ANEXO
    assert svc.db.sess.extra_metadata["material"] == {"origem": "anexo", "turns_left": 2}
    assert await svc._material_do_turno(sid, {}) == Material("anexo", herdado=True)
    assert await svc._material_do_turno(sid, {}) == Material("anexo", herdado=True)
    assert await svc._material_do_turno(sid, {}) is None
    assert "material" not in svc.db.sess.extra_metadata
    gravou = svc.db.gravacoes
    assert await svc._material_do_turno(sid, {}) is None
    assert svc.db.gravacoes == gravou  # sem material e sem estado: nem escreve


@pytest.mark.asyncio
async def test_colagem_grande_e_material_pequena_nao(_ajustes):
    svc = _svc()
    assert await svc._material_do_turno(None, {"pasted_chars": "41"}) is None
    assert await svc._material_do_turno(None, {"pasted_chars": "900"}) == COLAGEM


# ── dica pelo formato do anexo ────────────────────────────────────────────────


def test_dica_de_tabela_e_de_docx(lib):
    svc = object.__new__(AIService)
    svc.skill_library = lib
    csv = "- openrouter_activity_2026-11-28.csv — text/csv, 73 KB, 277 linhas, id=58c0"
    dica = svc._dica_de_skill_para_anexos([csv])
    assert dica is not None and "tabela.py agrupar" in dica and "PERFIL" in dica
    docx = svc._dica_de_skill_para_anexos(["- mapa.docx — application/vnd.openxmlformats-officedocument.wordprocessingml.document"])
    assert docx is not None and 'skill_read(name="docx")' in docx
    assert svc._dica_de_skill_para_anexos(["- foto.jpg — image/jpeg"]) is None


# ── skill_read de skill que lê dado arma a guarda anti-mentira ─────────────


class _Resp:
    def __init__(self, content="", tool_calls=None):
        self._content = content
        self._tc = tool_calls or []

    def get_content(self):
        return self._content

    def get_tool_calls(self):
        return self._tc


class _Provider:
    def __init__(self, respostas):
        self._respostas = list(respostas)
        self.escolhas: list = []

    async def complete(self, *, messages, tools=None, model=None, temperature=0.7, max_tokens=4096, **kw):
        self.escolhas.append(kw.get("tool_choice"))
        return self._respostas.pop(0)


class _Executor:
    def __init__(self):
        self.chamadas: list[str] = []

    async def execute_tool_call(self, tc):
        self.chamadas.append(tc.name)
        return ToolResult(tool_call_id=tc.id, name=tc.name, result="ok", execution_time=0.0)


class _LibFinancas:
    def tools_for(self, name):
        if name != "financas":
            return []
        return [
            ToolSchema(name=n, description=n, module="fin", execution="server-side", parameters={})
            for n in ("fin_add_transaction", "fin_statement")
        ]


@pytest.mark.asyncio
async def test_skill_read_de_financas_arma_a_guarda_anti_mentira():
    """Material fez a palavra ceder; ele pediu para registrar; o modelo abriu a skill
    pelo skill_read e afirmou "registrei" sem chamar a tool → round extra obrigado."""
    svc = object.__new__(AIService)
    svc.settings = SimpleNamespace(
        cognitive_max_tool_rounds=5, default_max_tokens=1024,
        cognitive_stream_enabled=False, cognitive_reasoning_enabled=False,
    )
    svc.skill_library = _LibFinancas()
    provider = _Provider([
        _Resp(tool_calls=[ToolCall(id="1", name="skill_read", arguments={"name": "financas"})]),
        _Resp(content="Registrei o gasto de R$ 50 no mercado."),
        _Resp(tool_calls=[ToolCall(id="2", name="fin_add_transaction", arguments={"valor": 50})]),
        _Resp(content="Gasto de R$ 50 no mercado registrado."),
    ])
    execu = _Executor()
    skill_read = ToolSchema(name="skill_read", description="lê", module="skills_library",
                            execution="server-side", parameters={})
    out = await svc._run_cognitive_tool_loop(
        provider=provider, messages=[Message(role=MessageRole.USER, content="registra esse gasto de 50")],
        req_model=None, model_name="m", provider_name="p",
        tools=[skill_read], tool_executor=execu, slog=None, trace=None,
    )
    assert execu.chamadas == ["skill_read", "fin_add_transaction"]
    assert out == "Gasto de R$ 50 no mercado registrado."


# ── E2E session-85ba0ee1: e-mail dos Correios colado ─────────────────────────
# "produto" e "nota fiscal" vinham do PRÓPRIO e-mail: a `compras` carregou com tool
# obrigatória e o Neo revirou a caixa de e-mail dele para explicar o texto colado.

CORREIOS = (
    "o que esse email quer de mim?\n\nPrezado Fulano, você está recebendo um rótulo para enviar "
    "um objeto pelos Correios. Leve a nota fiscal. Não será possível a devolução do produto."
)


def test_com_material_nenhuma_palavra_e_ordem(lib):
    nota = lib.catalog_note(CORREIOS, material=COLAGEM)
    assert "⚠️ Esta mensagem casa com" not in nota
    assert "se a palavra veio do material" in nota
    sem = lib.catalog_note(CORREIOS)
    assert "⚠️ Esta mensagem casa com" in sem  # sem material, igual a antes


def test_skill_que_nao_le_dado_vem_como_oferta(lib):
    entry, body, _tools = lib.autoload_for(CORREIOS, material=COLAGEM)
    assert entry.name == "compras"
    oferta = lib.autoload_note(entry, body, material=COLAGEM)
    assert oferta.startswith("## Skill à mão nesta mensagem: `compras`")
    assert "AGORA" not in oferta.split("\n\n", 1)[0]
    ordem = lib.autoload_note(entry, body)
    assert ordem.startswith("## Skill ATIVA nesta mensagem") and "AGORA" in ordem


def test_com_material_a_tool_nao_e_obrigatoria_nem_a_skill_gruda():
    import inspect

    src = "".join(inspect.getsource(AIService).split())
    assert "force_tool_first=(bool(_autoloaded_tools)andnot_actuation_stepsand_materialisNone)" in src
    assert "if_renovaand(_materialisnotNoneorany(" in src


# ── E2E session-950c4ccc: guardas da resposta confundiam o material com o Neo ──

from modules.desktop.ai_service import _claims_downloadable_delivery, _eco_do_material

RESPOSTA_950 = (
    "Resumo: esse é um rótulo de postagem dos Correios. O email é automático.\n\n"
    "2. Escolher: imprimir o rótulo que está em anexo, ou só dizer o número AN655941336BR "
    "pro atendente (ele imprime).\n3. Levar nota fiscal ou a Declaração de Conteúdo "
    "preenchida. Tem o modelo editável anexo."
)
EMAIL_950 = (
    "o que esse email quer de mim?\n\nCaso prefira realizar a impressão do rótulo de "
    "endereçamento, utilize o arquivo anexo. Você poderá utilizar a declaração em anexo."
)


def test_descricao_do_material_nao_e_alegacao_de_download():
    assert _claims_downloadable_delivery(RESPOSTA_950) is True  # sem material: igual a antes
    assert _claims_downloadable_delivery(RESPOSTA_950, eco=_eco_do_material(COLAGEM, EMAIL_950)) is False


@pytest.mark.parametrize(
    "falsa",
    [
        "Pronto, o relatório está disponível para download no botão abaixo.",
        "Segue o arquivo com os totais.",
        "Gerei a planilha, pode baixar pelo link abaixo.",
    ],
)
def test_alegacao_falsa_de_verdade_segue_pegando_com_material(falsa):
    eco = _eco_do_material(ANEXO, "quanto foi gasto em cada hora e no total?")
    assert _claims_downloadable_delivery(falsa, eco=eco) is True


def test_anexo_descrito_num_turno_com_anexo():
    eco = _eco_do_material(ANEXO, "o que tem nesse pdf?")
    assert _claims_downloadable_delivery("O PDF em anexo tem 3 páginas.", eco=eco) is False
    assert _eco_do_material(None, "x") is None


def test_com_material_a_anti_mentira_nao_e_armada_pela_palavra_chave():
    """Regressão do 1º conserto: armada com as tools da `produtos` (que cedeu), a
    guarda chamou de mentira um "Salvei agora" feito por file_save — 27 rodadas."""
    import inspect

    src = "".join(inspect.getsource(AIService).split())
    assert "_skill_tool_names=({t.namefortin_autoloaded_tools}if_materialisNoneelseset())" in src
    assert "for_ein_cedidas:_skill_tool_names.update" not in src
    # O pedido dele, não a ordem da continuação: a colagem está na mensagem dele.
    assert "eco_do_material=_eco_do_material(_material,pedido_dele)" in src
