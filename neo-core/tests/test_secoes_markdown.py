"""Sumário e seção de documento markdown (``shared/secoes_markdown.py``)."""

from __future__ import annotations

from shared import secoes_markdown as sm

_DOC = """# Plano

> status

## 1. O pedido

texto 1

## 4. O desenho

intro do 4

### 4.1 O caminho de um pedido novo

passo a passo

### 4.2 O que a filha recebe do pai: o briefing

- item a
- item b

```python
# isto não é título
x = 1
```

### 4.4 A alteração vai à filha

alteração

## 5. As decisões em código

### 5.1 A porta
"""


def test_secoes_numeradas_e_titulo_em_codigo_nao_conta():
    numeros = [s.numero for s in sm.secoes(_DOC)]
    assert numeros == ["", "1", "4", "4.1", "4.2", "4.4", "5", "5.1"]


def test_secao_pelo_numero_vai_ate_o_proximo_titulo_do_mesmo_nivel():
    for alvo in ("4.2", "§4.2", "4.2.", " §4.2 "):
        s = sm.achar(_DOC, alvo)
        assert s is not None and s.titulo.startswith("4.2")
    texto = sm.trecho(_DOC, sm.achar(_DOC, "4.2"))
    assert texto.startswith("### 4.2 O que a filha recebe")
    assert "- item b" in texto and "# isto não é título" in texto
    assert "4.4" not in texto


def test_secao_mae_leva_as_filhas():
    texto = sm.trecho(_DOC, sm.achar(_DOC, "4"))
    assert "### 4.1" in texto and "### 4.4" in texto and "## 5." not in texto


def test_numero_ganha_do_titulo_e_titulo_sem_acento_tambem_acha():
    assert sm.achar(_DOC, "4").titulo == "4. O desenho"
    assert sm.achar(_DOC, "alteracao vai").numero == "4.4"
    assert sm.achar(_DOC, "9.9") is None


def test_sumario_com_recuo_linhas_e_teto():
    linhas = sm.sumario(_DOC)
    assert linhas[0].startswith("Plano (linhas 1–")
    assert any(l.startswith("    4.2 O que a filha") for l in linhas)
    curto = sm.sumario(_DOC, max_titulos=3)
    assert len(curto) == 4 and curto[-1] == "… e mais 5 títulos"
