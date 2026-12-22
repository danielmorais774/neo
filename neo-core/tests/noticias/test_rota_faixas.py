"""GET /api/v1/noticias/faixas — a lista que o player do desktop toca (§15.6)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.auth import principal as principal_mod
from api.routes import noticias as rota
from core.noticias import cadastros as cad_mod
from core.noticias import dono as dono_mod

AGORA = datetime.now(timezone.utc).isoformat()
DONO = uuid.uuid4()


def _faixa(ordem, categoria, titulo, fid):
    return {"ordem": ordem, "categoria": categoria, "titulo": titulo, "file_id": fid, "segundos": 20.0}


class _Store:
    def __init__(self, vivos: set[str]):
        self.vivos = vivos

    async def get(self, file_id):
        status = "available" if file_id in self.vivos else "expired"
        return SimpleNamespace(id=file_id, name=f"noticias-{file_id}.mp3", status=status)


@pytest.fixture
def montar(monkeypatch):
    def _montar(linhas: dict[str, dict | None], vivos: set[str]):
        pedidas: list[tuple] = []

        class _Cad:
            def __init__(self, *, db, registry, user_id):
                pedidas.append(("dono", user_id))

            async def ultimo_resumo(self, categoria, *, desde):
                pedidas.append(("cat", categoria))
                return linhas.get(categoria)

        async def resolver(db, explicito=None):
            return DONO

        monkeypatch.setattr(principal_mod, "auth_mode", lambda: principal_mod.MODE_OFF)
        monkeypatch.setattr(cad_mod, "Cadastros", _Cad)
        monkeypatch.setattr(dono_mod, "resolver_dono", resolver)
        monkeypatch.setattr(rota, "_deps", lambda: (object(), object(), _Store(vivos)))
        app = FastAPI()
        app.include_router(rota.router)
        return TestClient(app), pedidas

    return _montar


EDICAO = {
    "gerado_em": AGORA,
    "faixas": [_faixa(1, "abertura", "Abertura", "a"), _faixa(2, "politica", "STF julga", "b"),
               _faixa(3, "ia", "Modelo novo", "c"), _faixa(4, "fechamento", "Fechamento", "d")],
}


def test_sem_categorias_toca_a_edicao_e_pula_a_expirada(montar):
    cli, pedidas = montar({"edicao": EDICAO}, vivos={"a", "b", "d"})
    r = cli.get("/api/v1/noticias/faixas")
    assert r.status_code == 200
    corpo = r.json()
    assert [(f["ordem"], f["titulo"]) for f in corpo["faixas"]] == [
        (1, "Abertura"), (2, "STF julga"), (3, "Fechamento")]
    assert corpo["expiradas"] == 1 and corpo["faixas"][1]["nome"] == "noticias-b.mp3"
    assert ("cat", "edicao") in pedidas and ("dono", DONO) in pedidas


def test_com_categorias_junta_as_linhas_na_ordem_fixa(montar):
    linhas = {
        "ia": {"gerado_em": AGORA, "faixas": [_faixa(1, "ia", "Modelo novo", "c")]},
        "politica": {"gerado_em": AGORA, "faixas": [_faixa(1, "politica", "STF julga", "b"),
                                                    _faixa(2, "politica", "Senado", "e")]},
    }
    cli, pedidas = montar(linhas, vivos={"b", "c", "e"})
    r = cli.get("/api/v1/noticias/faixas", params={"categorias": "politica, IA"})
    assert r.status_code == 200
    assert [(f["ordem"], f["titulo"]) for f in r.json()["faixas"]] == [
        (1, "Modelo novo"), (2, "STF julga"), (3, "Senado")]
    assert [p for p in pedidas if p[0] == "cat"] == [("cat", "ia"), ("cat", "politica")]


def test_categoria_desconhecida_400(montar):
    cli, _ = montar({}, vivos=set())
    assert cli.get("/api/v1/noticias/faixas", params={"categorias": "esporte"}).status_code == 400


def test_nada_guardado_404_com_motivo(montar):
    cli, _ = montar({"edicao": None}, vivos=set())
    r = cli.get("/api/v1/noticias/faixas")
    assert r.status_code == 404 and "nenhum resumo" in r.json()["detail"]


def test_resumo_sem_faixas_404(montar):
    cli, _ = montar({"edicao": {"gerado_em": AGORA, "faixas": None}}, vivos=set())
    r = cli.get("/api/v1/noticias/faixas")
    assert r.status_code == 404 and "não tem faixas" in r.json()["detail"]


def test_todas_expiradas_404(montar):
    cli, _ = montar({"edicao": EDICAO}, vivos=set())
    r = cli.get("/api/v1/noticias/faixas")
    assert r.status_code == 404 and "expiraram" in r.json()["detail"]


def test_user_id_declarado_vale_no_modo_sombra(montar):
    cli, pedidas = montar({"edicao": EDICAO}, vivos={"a"})
    outro = uuid.uuid4()
    assert cli.get("/api/v1/noticias/faixas", params={"user_id": str(outro)}).status_code == 200
    assert ("dono", outro) in pedidas
