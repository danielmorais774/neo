"""O login guardado entra no site dele — os dois campos (sessões 7df0763a e bb009a8f).

Num portal de faculdade o usuário é o CPF. A trava de dado pessoal barrou o
próprio login: a tabela de necessidade leu "tarefas para entregas" como entrega
de produto, o cofre só preenchia o campo de senha e o aviso mandava escrever o
usuário à mão. Aqui: `«cofre:rótulo»` serve aos dois campos; o usuário do cofre
escrito por extenso passa no site dele (e só nele); o modelo não vê o documento.
Os CPFs deste arquivo são de teste.
"""

from __future__ import annotations

import pytest

from core.browser_local.cofre import Cofre
from core.credentials.login import mesmo_login, sem_logins_escritos
from core.jobs.executor import JobToolExecutor
from core.release.necessity import campos_desnecessarios, explicar, finalidade_conhecida
from tests.browser_local.test_cofre import _preenchidos, _Store, _tudo_que_o_modelo_viu
from tests.browser_local.test_conversa import _Device, _driver

PORTAL = "https://campus.faculdade.edu.br/#!/access/login"
CPF = "52998224725"
CPF_COM_MASCARA = f"{CPF[:3]}.{CPF[3:6]}.{CPF[6:9]}-{CPF[9:]}"
PEDIDO = (
    "entra no portal da faculdade com as senhas do cofre e veja as tarefas mais recentes, "
    "cada disciplina tem tarefas para entregas, olhe as notificações e anote os prazos"
)


def _login(valor_usuario: str = "", *, com_senha: bool = True) -> dict:
    elementos = [
        {"ref": 0, "tag": "label", "text": "USUÁRIO/CPF", "controla": "text[username]"},
        {"ref": 1, "tag": "input", "type": "text", "text": "Digite o usuário",
         **({"value": valor_usuario} if valor_usuario else {})},
    ]
    if com_senha:
        elementos += [
            {"ref": 2, "tag": "label", "text": "SENHA", "controla": "password[password]"},
            {"ref": 3, "tag": "input", "type": "password", "text": "Digite a senha"},
        ]
    elementos.append({"ref": 4, "tag": "button", "text": "ENTRAR"})
    return {"url": PORTAL, "title": "Login | Sistema", "main": None, "elements": elementos,
            "text": "Entre com sua conta ou CPF"}


async def _cofre_do_portal(dominio: str = "https://campus.faculdade.edu.br/") -> _Store:
    store = _Store()
    await store.create(label="portal faculdade", secret="senha-de-teste", kind="password",
                       fields={"username": CPF, "domain": dominio})
    return store


async def _rodar(passos, tela, store, pedido=PEDIDO):
    device = _Device(tela)
    driver, ctx = _driver(
        [*passos, {"action": "done", "args": {"answer": "ok"}}], device, cofre=Cofre(store)
    )
    resultado = await driver.run(pedido, start_url=PORTAL)
    return device, ctx, resultado


@pytest.mark.asyncio
async def test_o_mesmo_marcador_preenche_usuario_e_senha():
    device, ctx, _ = await _rodar(
        [
            {"action": "fill", "args": {"ref": 1, "value": "«cofre:portal faculdade»"}},
            {"action": "fill", "args": {"ref": 3, "value": "«cofre:portal faculdade»"}},
        ],
        _login(),
        await _cofre_do_portal(),
    )
    assert _preenchidos(device) == {1: CPF, 3: "senha-de-teste"}
    visto = _tudo_que_o_modelo_viu(ctx)
    assert CPF not in visto and "senha-de-teste" not in visto
    assert "campo de usuário (ou CPF, ou e-mail) e no de senha" in visto


@pytest.mark.asyncio
@pytest.mark.parametrize("escrito", [CPF, CPF_COM_MASCARA])
async def test_usuario_do_cofre_escrito_por_extenso_passa_no_site_dele(escrito):
    device, _, resultado = await _rodar(
        [{"action": "fill", "args": {"ref": 1, "value": escrito}}],
        _login(),
        await _cofre_do_portal(),
    )
    assert _preenchidos(device) == {1: escrito}
    assert all(s.ok for s in resultado.steps if s.action == "fill")


@pytest.mark.asyncio
async def test_outro_documento_no_site_com_login_aponta_o_marcador():
    device, _, resultado = await _rodar(
        [{"action": "fill", "args": {"ref": 1, "value": "11144477735"}}],
        _login(),
        await _cofre_do_portal(),
    )
    assert 1 not in _preenchidos(device)
    recusa = next(s for s in resultado.steps if s.action == "fill" and not s.ok)
    assert "«cofre:portal faculdade»" in recusa.detail


@pytest.mark.asyncio
async def test_o_login_nao_sai_do_site_dele():
    """Credencial de OUTRO domínio: nem o marcador nem o número entram."""
    for valor in ("«cofre:portal faculdade»", CPF):
        device, _, _ = await _rodar(
            [{"action": "fill", "args": {"ref": 1, "value": valor}}],
            _login(),
            await _cofre_do_portal("outro-site.com.br"),
        )
        assert 1 not in _preenchidos(device)


@pytest.mark.asyncio
async def test_login_em_dois_passos_mostra_o_cofre_e_preenche_o_usuario():
    device, ctx, _ = await _rodar(
        [{"action": "fill", "args": {"ref": 1, "value": "«cofre:portal faculdade»"}}],
        _login(com_senha=False),
        await _cofre_do_portal(),
    )
    assert _preenchidos(device) == {1: CPF}
    visto = _tudo_que_o_modelo_viu(ctx)
    assert "«cofre:portal faculdade»" in visto and "conta NOVA: e-mail" not in visto


@pytest.mark.asyncio
async def test_pagina_que_devolve_o_documento_nao_o_mostra_ao_modelo():
    device, ctx, _ = await _rodar(
        [
            {"action": "fill", "args": {"ref": 1, "value": "«cofre:portal faculdade»"}},
            {"action": "wait", "args": {"ms": 1}},
        ],
        _login(CPF_COM_MASCARA),
        await _cofre_do_portal(),
    )
    ultimo = str(ctx.provider.calls[-1]["messages"][-1].content)
    assert CPF_COM_MASCARA not in ultimo and "login do cofre preenchido" in ultimo


def test_mesmo_login_ignora_mascara_so_em_numero():
    assert mesmo_login(CPF, CPF_COM_MASCARA)
    assert mesmo_login("Neo@Exemplo.com", "neo@exemplo.com")
    assert not mesmo_login("a.b@x.com", "ab@x.com")
    assert not mesmo_login("", "")


# ── a tarefa que traz o número ─────────────────────────────────────────────


@pytest.mark.asyncio
async def test_tarefa_com_o_login_escrito_vira_marcador_em_vez_de_recusa():
    store = await _cofre_do_portal()
    executor = JobToolExecutor(
        db=None, job_manager=None, user_id=None, session_id=None, credential_store=store
    )
    args = {"task": f"Entre em {PORTAL} com a conta do cofre (usuário {CPF_COM_MASCARA})."}
    limpo = await executor._sem_login_escrito(args, lambda i: f"«cofre:{i.label}»")
    assert "«cofre:portal faculdade»" in limpo["task"] and CPF_COM_MASCARA not in limpo["task"]
    assert JobToolExecutor._recusar_dado_literal(limpo["task"], "", PORTAL) is None


@pytest.mark.asyncio
async def test_documento_que_nao_e_login_continua_recusado():
    store = await _cofre_do_portal()
    infos = await store.list()
    texto = "preencha o CPF com 000.000.000-00"
    assert sem_logins_escritos(texto, infos, lambda i: "x") == (texto, [])
    assert JobToolExecutor._recusar_dado_literal(texto) is not None


# ── a finalidade só sai de expressão que nomeia a transação ────────────────


@pytest.mark.parametrize(
    "texto",
    [
        PEDIDO,
        "para cada tarefa anote a data/prazo de entrega",
        "pode abrir o site, conferir e responder o formulário",
        "anote o que aparecer e me entrega um resumo",
        "apagar o rascunho antigo",
        "quais são minhas notas na disciplina",
    ],
)
def test_palavra_de_uso_geral_nao_escolhe_finalidade(texto):
    assert finalidade_conhecida(texto) is None
    assert campos_desnecessarios(texto, ["cpf"]) == []


@pytest.mark.parametrize(
    ("texto", "esperada"),
    [
        ("calcular o frete da cortina", "frete"),
        ("emitir a nota fiscal do mês", "nota_fiscal"),
        ("conferir o endereço de entrega do pedido", "entrega"),
        ("fazer meu cadastro na loja", "cadastro"),
        ("pagar o boleto", "pagamento"),
        ("preencher o formulário de contato", "contato"),
    ],
)
def test_expressao_que_nomeia_a_transacao_continua_valendo(texto, esperada):
    assert finalidade_conhecida(texto) == esperada
    # O nome interno volta para a frase de recusa e continua reconhecido.
    assert finalidade_conhecida(esperada) == esperada
    assert "não é necessário" in explicar(esperada, ["data_nascimento"])
