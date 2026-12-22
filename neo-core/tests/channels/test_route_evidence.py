"""A evidência do corpo para a R3 (``store.route_evidence``), com banco falso."""

from __future__ import annotations

import math
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from uuid import uuid4

import pytest

from core.channels.router import BlockView
from core.channels.store import route_evidence


def _bloco(title, keywords=()):
    agora = datetime.now(timezone.utc)
    return BlockView(session_id=uuid4(), channel="geral", key=None, title=title, keywords=tuple(keywords),
                     last_activity_at=agora)


class _Db:
    def __init__(self, rows=None, erro=None):
        self.rows, self.erro, self.params = rows or [], erro, None

    @asynccontextmanager
    async def get_session(self):
        db = self

        class _S:
            async def execute(self, stmt, params):
                if db.erro:
                    raise db.erro
                db.params = params

                class _R:
                    def all(self_inner):
                        return db.rows
                return _R()
        yield _S()


@pytest.mark.asyncio
async def test_pesos_e_onde_cada_palavra_aparece() -> None:
    volta, disco = _bloco("Enquanto você estava fora", ("portwatch",)), _bloco("disco")
    db = _Db([("n", None, None, 862), ("df", "zettrox", None, 6), ("df", "frente", None, 48),
              ("body", "zettrox", volta.session_id, 2), ("body", "frente", volta.session_id, 1),
              ("head", "frente", disco.session_id, 1)])
    ev = await route_evidence(db, uuid4(), "e o ZETTROX, ainda tá na frente?", [volta, disco])
    assert ev.weight == {"zettrox": round(math.log(863 / 7), 2), "frente": round(math.log(863 / 49), 2)}
    assert ev.body == {volta.session_id: frozenset({"zettrox", "frente"})}
    assert ev.head == {disco.session_id: frozenset({"frente"})}
    # o que vai para o SQL: chave sem acento, variantes OR, título + palavras do assunto
    assert db.params["keys"] == ["zettrox", "frente"] and db.params["qs"] == ["zettrox", "frente"]
    assert db.params["heads"] == ["Enquanto você estava fora portwatch", "disco"]


@pytest.mark.asyncio
async def test_variante_com_acento_vai_junto() -> None:
    db = _Db([("n", None, None, 10)])
    await route_evidence(db, uuid4(), "e as mudanças no espaço?", [_bloco("x")])
    assert db.params["qs"] == ["mudanças | mudancas", "espaço | espaco"]


@pytest.mark.asyncio
async def test_sem_palavra_de_assunto_nem_vai_ao_banco() -> None:
    db = _Db(erro=AssertionError("não devia consultar"))
    ev = await route_evidence(db, uuid4(), "sim, bom dia", [_bloco("x")])
    assert ev.weight == {} and ev.body == {} and ev.head == {}


@pytest.mark.asyncio
async def test_banco_falhou_devolve_none() -> None:
    ev = await route_evidence(_Db(erro=RuntimeError("caiu")), uuid4(), "e o zettrox?", [_bloco("x")])
    assert ev is None
