"""shared/ajustes — o arquivo de ajustes nunca derruba o core e sempre documenta tudo."""

from __future__ import annotations

import logging
import os
import tomllib

import pytest

from shared import ajustes as mod
from shared.ajustes import ARQUIVO_PADRAO, Ajustes, ajustes


@pytest.fixture
def arquivo(tmp_path, monkeypatch):
    caminho = tmp_path / "neo.toml"
    monkeypatch.setenv("NEO_AJUSTES", str(caminho))
    monkeypatch.setattr(mod, "_cache", None)
    monkeypatch.setattr(mod, "_ultima_valida", None)
    monkeypatch.setattr(mod, "_provisorio_ate", None)
    monkeypatch.setattr(mod, "_avisado", None)
    return caminho


def _escrever(caminho, texto: str) -> None:
    """Escreve e garante mtime novo — dois writes no mesmo tick não mudariam nada."""
    antes = caminho.stat().st_mtime_ns if caminho.exists() else 0
    caminho.write_text(texto, encoding="utf-8")
    os.utime(caminho, ns=(antes + 10**9, antes + 10**9))


def _chaves(dados: dict, prefixo: str = "") -> set[str]:
    out: set[str] = set()
    for chave, valor in dados.items():
        nome = f"{prefixo}{chave}"
        out |= _chaves(valor, f"{nome}.") if isinstance(valor, dict) else {nome}
    return out


def _mapas_livres(dados: dict, prefixo: str = "") -> set[str]:
    """Caminhos de mapas que o modelo deixa vazios: o conteúdo é de quem configura."""
    out: set[str] = set()
    for chave, valor in dados.items():
        if isinstance(valor, dict):
            nome = f"{prefixo}{chave}"
            out |= _mapas_livres(valor, f"{nome}.") if valor else {nome}
    return out


def test_o_arquivo_do_repo_documenta_todos_os_ajustes_e_e_valido():
    """Regra da casa: constante nova nasce no modelo E no neo.toml.

    Compara as CHAVES, não os valores: quem adapta o Neo muda os números à
    vontade sem quebrar este teste.
    """
    with ARQUIVO_PADRAO.open("rb") as f:
        dados = tomllib.load(f)
    padrao = Ajustes().model_dump()
    livres = tuple(f"{m}." for m in _mapas_livres(padrao))
    assert {c for c in _chaves(dados) if not c.startswith(livres)} == _chaves(padrao)
    mod.ler(ARQUIVO_PADRAO)


def test_sem_arquivo_vale_o_padrao(arquivo):
    assert ajustes() == Ajustes()


def test_o_arquivo_so_precisa_ter_o_que_muda(arquivo):
    _escrever(arquivo, "[navegador.decisao]\npiso = 3000\n")
    decisao = ajustes().navegador.decisao
    assert decisao.piso == 3000
    assert decisao.maximo == Ajustes().navegador.decisao.maximo
    assert ajustes().teto_adaptativo == Ajustes().teto_adaptativo


def test_editar_vale_sem_reiniciar(arquivo):
    _escrever(arquivo, "[navegador.decisao]\npiso = 3000\n")
    assert ajustes().navegador.decisao.piso == 3000
    _escrever(arquivo, "[navegador.decisao]\npiso = 2500\n")
    assert ajustes().navegador.decisao.piso == 2500


def test_sobreposicao_privada_preserva_o_resto_e_recarrega(arquivo, monkeypatch):
    sobreposicao = arquivo.with_name("overrides.toml")
    monkeypatch.setenv("NEO_AJUSTES_OVERLAY", str(sobreposicao))
    _escrever(arquivo, "[navegador.decisao]\npiso = 3000\nmaximo = 7000\n")
    _escrever(sobreposicao, "[navegador.decisao]\npiso = 2500\n")
    assert ajustes().navegador.decisao.piso == 2500
    assert ajustes().navegador.decisao.maximo == 7000

    _escrever(sobreposicao, "[navegador.decisao]\npiso = 2000\n")
    assert ajustes().navegador.decisao.piso == 2000


@pytest.mark.parametrize(
    "texto",
    [
        "[navegador.decisao\npiso = 3000\n",  # TOML quebrado
        "[navegador.decisao]\npizo = 3000\n",  # erro de digitação
        "[navegador.decisao]\npiso = 9000\n",  # piso acima do máximo
        "[teto_adaptativo]\npeso_media = 2\n",  # fora da faixa
    ],
)
def test_arquivo_invalido_mantem_a_ultima_versao_boa(arquivo, texto, caplog):
    _escrever(arquivo, "[navegador.decisao]\npiso = 3000\n")
    assert ajustes().navegador.decisao.piso == 3000
    _escrever(arquivo, texto)
    with caplog.at_level(logging.WARNING, logger="shared.ajustes"):
        assert ajustes().navegador.decisao.piso == 3000
    assert "[ajustes]" in caplog.text


def test_arquivo_invalido_desde_o_inicio_cai_no_padrao_e_avisa_uma_vez(arquivo, caplog):
    _escrever(arquivo, "isto não é toml")
    with caplog.at_level(logging.WARNING, logger="shared.ajustes"):
        assert ajustes() == Ajustes()
        assert ajustes() == Ajustes()
    assert caplog.text.count("[ajustes]") == 1


def test_padrao_do_arquivo_invalido_vale_so_por_segundos(arquivo, monkeypatch, caplog):
    """O sync pode entregar o toml antes do código que o aceita: o core não pode ficar nos
    padrões até o arquivo mudar de novo (tsk_20261206_7cpg)."""
    _escrever(arquivo, "[navegador.decisao]\npiso = 3000\n")
    original = mod.ler
    aceita = {"ok": False}

    def ler_com_atraso(caminho):
        if not aceita["ok"]:
            raise tomllib.TOMLDecodeError("seção que o código ainda não conhece")
        return original(caminho)

    relogio = {"t": 100.0}
    monkeypatch.setattr(mod, "ler", ler_com_atraso)
    monkeypatch.setattr(mod.time, "monotonic", lambda: relogio["t"])
    with caplog.at_level(logging.WARNING, logger="shared.ajustes"):
        assert ajustes() == Ajustes()
        relogio["t"] += 1
        assert ajustes() == Ajustes()  # dentro da janela: não relê
        relogio["t"] += 5
        assert ajustes() == Ajustes()  # 2ª falha seguida: os padrões não viram "versão anterior"
        relogio["t"] += 5
        assert ajustes() == Ajustes()  # 3ª falha seguida, fora da janela, relê de novo
        aceita["ok"] = True
        relogio["t"] += 5  # arquivo SEM mudar de mtime
        assert ajustes().navegador.decisao.piso == 3000
        relogio["t"] += 60
        assert ajustes().navegador.decisao.piso == 3000
    assert caplog.text.count("[ajustes]") == 1
