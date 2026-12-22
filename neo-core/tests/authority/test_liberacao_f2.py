"""F2 das liberações (docs/arquivos-do-pedido-e-liberacoes-plan.md).

Sessão 6d398b86 (06/12): quatro pedidos `pks:cpf` em 2 min 08 s, cada um com destino e
finalidade redigidos de outro jeito; nenhum casou na comparação por texto, os cards
saíram com o portão sem reter e o turno seguiu pedindo.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest

from core.attention.gate import AWAITS_OWNER, CLASSES, LIBERACAO, REALTIME, decide
from core.attention.policy import ContactPolicy
from core.release import ReleaseError, ReleaseService
from core.release import service as service_mod
from core.release.service import alvo_tecnico, chave_do_pedido, destino_valido
from db.models.release_request import STATUS_PENDENTE
from tests.authority.test_release_service import _DB  # banco falso

NOW = datetime(2026, 12, 6, 15, 0, 0)


@pytest.fixture()
def db():
    return _DB()


class _Notificador:
    def __init__(self):
        self.chamadas = 0

    async def __call__(self, user_id, row, preview=""):
        self.chamadas += 1
        return uuid4()


# ── chave do pedido ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("tipo, escrito, esperado", [
    ("dominio", "https://www.Loja.com.br/checkout?x=1", "loja.com.br"),
    ("dominio", "docs.google.com:443", "docs.google.com"),
    ("dominio", "localhost:8099", "localhost"),
    ("email", "Cadastro@Portal.com", "cadastro@portal.com"),
    ("whatsapp", "+55 (11) 99000-0002", "5511990000002"),
    ("chat", "fatura PDF do Banco BV no chat", "chat"),
    ("chat", "arquivo PDF da fatura BV anexado na conversa", "chat"),
])
def test_alvo_tecnico(tipo, escrito, esperado):
    assert alvo_tecnico(tipo, escrito) == esperado


def test_a_redacao_da_finalidade_e_do_destino_nao_muda_a_chave():
    sessao = uuid4()
    a = chave_do_pedido(["pks:cpf"], sessao, "chat", "fatura PDF do Banco BV no chat")
    b = chave_do_pedido(["pks:cpf"], sessao, "chat", "arquivo PDF da fatura BV anexado na conversa")
    assert a == b
    assert a != chave_do_pedido(["pks:cpf"], uuid4(), "chat", "x")          # outra conversa
    assert a != chave_do_pedido(["pks:cep"], sessao, "chat", "x")           # outro campo
    assert a != chave_do_pedido(["pks:cpf"], sessao, "dominio", "bv.com.br")  # outro alvo


@pytest.mark.parametrize("tipo, destino, valido", [
    ("dominio", "BV", False), ("dominio", "docs.google.com", True), ("dominio", "localhost:8099", True),
    ("chat", "qualquer coisa", True), ("email", "a@b.com", True),
])
def test_destino_de_dominio_precisa_ser_um_host(tipo, destino, valido):
    assert destino_valido(tipo, destino) is valido


# ── dedup + reenvio ─────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_quatro_redacoes_do_mesmo_pedido_viram_um_card(db):
    """O caso da 6d398b86: 3 de `chat` com redações diferentes, 1 de domínio que não era domínio."""
    notif = _Notificador()
    svc = ReleaseService(db, notifier=notif)
    user, sessao = uuid4(), uuid4()
    base = dict(session_id=sessao, campos=["pks:cpf"], destino_tipo="chat")
    a = await svc.create(user_id=user, destino="fatura PDF do Banco BV no chat",
                         finalidade="abrir a fatura protegida", **base)
    b = await svc.create(user_id=user, destino="fatura PDF do Banco BV anexada nesta conversa",
                         finalidade="desbloquear o PDF", **base)
    c = await svc.create(user_id=user, destino="arquivo PDF da fatura BV anexado na conversa",
                         finalidade="ler a fatura", **base)
    assert a.id == b.id == c.id
    assert (a.duplicado, b.duplicado, c.duplicado) == (False, True, True)
    assert len(await svc.list_pending(user)) == 1
    with pytest.raises(ReleaseError) as e:      # o 4º: "BV" não é um domínio
        await svc.create(user_id=user, destino="BV", destino_tipo="dominio", session_id=sessao,
                         campos=["pks:cpf"], finalidade="abrir")
    assert e.value.code == "destino_invalido"


@pytest.mark.asyncio
async def test_pedido_igual_reenvia_o_card_uma_vez_por_intervalo(db):
    notif = _Notificador()
    svc = ReleaseService(db, notifier=notif)
    user, sessao = uuid4(), uuid4()
    args = dict(user_id=user, session_id=sessao, campos=["pks:cpf"], destino="x", destino_tipo="chat")
    primeiro = await svc.create(**args, finalidade="a")
    assert notif.chamadas == 1 and primeiro.reenviado is False
    # Dentro do intervalo: o mesmo pedido, sem card novo.
    de_novo = await svc.create(**args, finalidade="b")
    assert de_novo.duplicado and de_novo.reenviado is False and notif.chamadas == 1
    # Vencido o intervalo: o card sai de novo.
    svc._ultimo_envio[next(iter(svc._ultimo_envio))] -= 31
    reenviado = await svc.create(**args, finalidade="c")
    assert reenviado.reenviado is True and notif.chamadas == 2
    assert len(await svc.list_pending(user)) == 1


@pytest.mark.asyncio
async def test_outra_conversa_ou_outro_campo_e_outro_pedido(db):
    svc = ReleaseService(db, notifier=_Notificador())
    user = uuid4()
    comum = dict(user_id=user, destino="loja.com.br", destino_tipo="dominio", finalidade="frete")
    a = await svc.create(**comum, campos=["pks:cep"], session_id=uuid4())
    b = await svc.create(**comum, campos=["pks:cep"], session_id=uuid4())
    c = await svc.create(**comum, campos=["pks:cpf"], session_id=a and uuid4())
    assert len({a.id, b.id, c.id}) == 3


@pytest.mark.asyncio
async def test_dedup_desligado_volta_ao_texto_exato(db, monkeypatch):
    import shared.ajustes as ajustes_mod

    real = ajustes_mod.ajustes()
    falso = real.model_copy(update={"liberacao": real.liberacao.model_copy(update={"dedup_por_alvo": False})})
    monkeypatch.setattr(ajustes_mod, "ajustes", lambda: falso)
    svc = ReleaseService(db, notifier=_Notificador())
    user, sessao = uuid4(), uuid4()
    base = dict(user_id=user, session_id=sessao, campos=["pks:cpf"], destino_tipo="chat")
    a = await svc.create(**base, destino="um texto", finalidade="a")
    b = await svc.create(**base, destino="outro texto", finalidade="a")
    assert a.id != b.id


@pytest.mark.asyncio
async def test_decisao_duplicada_e_fora_de_ordem_preserva_o_estado(db):
    svc = ReleaseService(db)
    user = uuid4()
    vista = await svc.create(user_id=user, campos=["pks:cep"], destino="loja.com.br",
                             destino_tipo="dominio", finalidade="frete")
    await svc.decide(vista.id, approved=True, decided_by=user)
    for aprovar in (True, False):                       # outro aparelho, chegou depois
        with pytest.raises(ReleaseError) as e:
            await svc.decide(vista.id, approved=aprovar, decided_by=user)
        assert e.value.code == "estado_errado"
    assert (await svc.get(vista.id)).status == "aprovada"


@pytest.mark.asyncio
async def test_pedido_expirado_nao_pode_ser_decidido_nem_retoma(db):
    svc = ReleaseService(db)
    user = uuid4()
    vista = await svc.create(user_id=user, campos=["pks:cep"], destino="loja.com.br",
                             destino_tipo="dominio", finalidade="frete")
    db.store[next(iter(db.store))].expires_at = datetime.utcnow() - timedelta(seconds=1)
    with pytest.raises(ReleaseError) as e:
        await svc.decide(vista.id, approved=True, decided_by=user)
    assert e.value.code == "estado_errado"
    assert (await svc.get(vista.id)).status == "expirada"
    with pytest.raises(ReleaseError):
        await svc.consume(vista.id)


# ── portão ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("presenca", ["active", "busy", "away", "unknown"])
def test_liberacao_sai_em_qualquer_presenca(presenca):
    d = decide(LIBERACAO, presenca, ContactPolicy(), NOW, NOW, in_turn=True)
    assert d.push and d.reason == "liberacao"


def test_liberacao_fura_o_modo_silencioso(monkeypatch):
    policy = ContactPolicy()
    monkeypatch.setattr(policy, "effective_mode", lambda now: "stealth")
    assert decide(LIBERACAO, "active", policy, NOW, NOW).push
    # E a classe de jobs e WhatsApp continua retida, como antes.
    assert decide(AWAITS_OWNER, "active", policy, NOW, NOW).hold
    assert decide("result", "active", policy, NOW, NOW).hold


def test_liberacao_e_uma_classe_valida_do_portao():
    assert LIBERACAO in CLASSES and REALTIME in CLASSES


# ── card ────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_card_leva_session_id_e_sai_pela_classe_liberacao(monkeypatch):
    from core.release import notify as notify_mod

    enviados = []

    async def _push(db, user_id, mensagem, *, notification_class):
        enviados.append((mensagem, notification_class))
        return 1

    monkeypatch.setattr(notify_mod, "_push", _push)

    class _Db:
        async def create_notification(self, **kw):
            return SimpleNamespace(id=uuid4(), created_at=None)

    sessao = uuid4()
    row = SimpleNamespace(
        id=uuid4(), session_id=sessao, campos=["pks:cpf"], destino="chat", destino_tipo="chat",
        finalidade="abrir a fatura", origem="admin", origem_ref=None, origem_evidencia="",
        risco="medio", risco_motivos=[], expires_at=None,
    )
    await notify_mod.build_release_notifier(_Db())(uuid4(), row)
    mensagem, classe = enviados[0]
    assert classe == "liberacao"
    assert mensagem["payload"]["session_id"] == str(sessao)
    assert "pks:cpf" not in mensagem["body"]            # o card diz o campo, não o prefixo...
    assert "cpf" in mensagem["body"].lower()


@pytest.mark.asyncio
async def test_card_volta_a_awaits_owner_com_a_chave_desligada(monkeypatch):
    import shared.ajustes as ajustes_mod
    from core.release import notify as notify_mod

    real = ajustes_mod.ajustes()
    falso = real.model_copy(update={"liberacao": real.liberacao.model_copy(update={"card_fura_silencio": False})})
    monkeypatch.setattr(ajustes_mod, "ajustes", lambda: falso)
    assert notify_mod._classe_do_card() == "awaits_owner"
