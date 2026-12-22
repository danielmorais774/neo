"""skills/analise-csv/scripts/tabela.py — perfil e agregação de tabela em código.

O caso que motivou (session-8dd37b6c): "quanto foi gasto em cada hora" sobre um CSV
da OpenRouter. O cérebro agrupou com ``dt.hour``: as 22h de 27/11 e as 00h de 28/11
viraram linhas de um "dia" só, e as horas fora da janela do arquivo foram ditas zero.
Os testes cobrem a CLASSE: período com data, fuso provado no arquivo, janela e
buracos, soma que fecha, número BR, linha ruim contada, memória constante.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "skills" / "analise-csv" / "scripts" / "tabela.py"
_spec = importlib.util.spec_from_file_location("tabela_script", _SCRIPT)
tabela = importlib.util.module_from_spec(_spec)
sys.modules["tabela_script"] = tabela
_spec.loader.exec_module(tabela)  # type: ignore[union-attr]


def _rodar(capsys, *argv: str) -> tuple[int, str, str]:
    codigo = tabela.main(list(argv))
    saida = capsys.readouterr()
    return codigo, saida.out, saida.err


def _json(capsys, *argv: str) -> dict:
    codigo, out, err = _rodar(capsys, *argv, "--json")
    assert codigo == 0, err
    return json.loads(out)


def _csv_openrouter(tmp_path: Path) -> Path:
    """Formato do export da OpenRouter: created_at em UTC sem fuso no texto e o
    horário Unix dentro do generation_id. Janela local: 27/11 22:20 → 28/11 06:01."""
    linhas = ["generation_id,created_at,cost_total,model"]
    pontos = [  # (UTC, custo, modelo)
        ("2026-11-28 01:20:40.657", "0.001", "minimax"),
        ("2026-11-28 01:59:59.100", "0.002", "deepseek"),
        ("2026-11-28 02:10:00.000", "0.004", "minimax"),
        ("2026-11-28 03:00:11.986", "0.008", "minimax"),
        ("2026-11-28 06:30:00.000", "0.016", "glm"),
        ("2026-11-28 09:01:16.464", "0.032", "tts"),
    ]
    for utc, custo, modelo in pontos:
        dt = datetime.fromisoformat(utc).replace(tzinfo=timezone.utc)
        linhas.append(f"gen-{int(dt.timestamp())}-abc,{utc},{custo},{modelo}")
    p = tmp_path / "openrouter.csv"
    p.write_text("\n".join(linhas) + "\n", encoding="utf-8")
    return p


# ── o caso que falhou ──────────────────────────────────────────────────────────


def test_por_hora_leva_a_data_e_separa_os_dias(tmp_path, capsys):
    arq = _csv_openrouter(tmp_path)
    r = _json(capsys, "agrupar", str(arq), "--por", "created_at:hora", "--soma", "cost_total",
              "--fuso", "America/Fortaleza")
    rotulos = [g[0] for g in r["grupos"]]
    assert rotulos == [
        "27/11/2026 22h", "27/11/2026 23h", "28/11/2026 00h", "28/11/2026 03h", "28/11/2026 06h",
    ]
    assert r["total"] == [6, "0.063"]
    assert sum(g[1] for g in r["grupos"]) == r["total"][0]


def test_fuso_vem_da_prova_no_arquivo_e_nao_de_suposicao(tmp_path, capsys):
    arq = _csv_openrouter(tmp_path)
    r = _json(capsys, "agrupar", str(arq), "--por", "created_at:dia", "--soma", "cost_total",
              "--fuso", "America/Fortaleza")
    fuso = r["meta"]["fuso"]["created_at"]
    assert "UTC" in fuso and "generation_id" in fuso and "6 de 6" in fuso
    assert [g[0] for g in r["grupos"]] == ["27/11/2026", "28/11/2026"]
    assert r["meta"]["janela"]["created_at"]["dias_de_calendario"] == 2


def test_buracos_dentro_da_janela_e_nada_fora_dela(tmp_path, capsys):
    arq = _csv_openrouter(tmp_path)
    codigo, out, _ = _rodar(capsys, "agrupar", str(arq), "--por", "created_at:hora",
                            "--soma", "cost_total", "--fuso", "America/Fortaleza")
    assert codigo == 0
    assert "28/11 01h, 28/11 02h, 28/11 04h, 28/11 05h" in out
    assert "não diga que o resto do dia foi zero" in out
    assert "Dados de 27/11/2026 22:20 até 28/11/2026 06:01" in out


def test_hora_do_dia_existe_mas_diz_que_soma_os_dias(tmp_path, capsys):
    p = tmp_path / "dois_dias.csv"
    p.write_text("quando,valor\n2026-11-01 22:10:00,1\n2026-11-02 22:40:00,2\n2026-11-02 09:00:00,4\n")
    por_hora = _json(capsys, "agrupar", str(p), "--por", "quando:hora", "--soma", "valor")
    assert len(por_hora["grupos"]) == 3  # 01/11 22h e 02/11 22h NÃO se misturam
    do_dia = _json(capsys, "agrupar", str(p), "--por", "quando:hora_do_dia", "--soma", "valor")
    assert [g[0] for g in do_dia["grupos"]] == ["09h (todos os dias)", "22h (todos os dias)"]
    assert do_dia["grupos"][1][2] == "3"


def test_data_sem_periodo_e_recusada(tmp_path, capsys):
    arq = _csv_openrouter(tmp_path)
    codigo, _, err = _rodar(capsys, "agrupar", str(arq), "--por", "created_at", "--soma", "cost_total")
    assert codigo == 2
    assert "diga o período" in err


# ── fuso ───────────────────────────────────────────────────────────────────────


def test_sem_prova_nao_converte_e_avisa(tmp_path, capsys):
    p = tmp_path / "local.csv"
    p.write_text("quando,valor\n2026-11-28 23:30:00,1\n2026-11-29 00:30:00,2\n")
    r = _json(capsys, "agrupar", str(p), "--por", "quando:dia", "--soma", "valor",
              "--fuso", "America/Fortaleza")
    assert [g[0] for g in r["grupos"]] == ["28/11/2026", "29/11/2026"]
    assert any("NÃO converti" in a for a in r["meta"]["avisos"])
    informado = _json(capsys, "agrupar", str(p), "--por", "quando:dia", "--soma", "valor",
                      "--fuso", "America/Fortaleza", "--fuso-origem", "UTC")
    assert [g[0] for g in informado["grupos"]] == ["28/11/2026"]  # 20:30 e 21:30 locais
    assert "informado" in informado["meta"]["fuso"]["quando"]


def test_prova_vence_o_fuso_chutado_a_nao_ser_com_forcar(tmp_path, capsys):
    arq = _csv_openrouter(tmp_path)
    r = _json(capsys, "agrupar", str(arq), "--por", "created_at:dia", "--soma", "cost_total",
              "--fuso", "America/Fortaleza", "--fuso-origem", "local")
    assert [g[0] for g in r["grupos"]] == ["27/11/2026", "28/11/2026"]
    assert any("Ignorei --fuso-origem" in a for a in r["meta"]["avisos"])
    forcado = _json(capsys, "agrupar", str(arq), "--por", "created_at:dia", "--soma", "cost_total",
                    "--fuso", "America/Fortaleza", "--fuso-origem", "local", "--forcar")
    assert [g[0] for g in forcado["grupos"]] == ["28/11/2026"]


def test_data_com_fuso_no_texto_e_convertida(tmp_path, capsys):
    p = tmp_path / "z.csv"
    p.write_text("quando,valor\n2026-11-28T01:30:00Z,1\n2026-11-28T12:00:00-03:00,2\n")
    r = _json(capsys, "agrupar", str(p), "--por", "quando:dia", "--soma", "valor", "--fuso",
              "America/Fortaleza")
    assert [g[0] for g in r["grupos"]] == ["27/11/2026", "28/11/2026"]
    assert "fuso no texto" in r["meta"]["fuso"]["quando"]


def test_numero_aleatorio_de_10_digitos_nao_vira_prova(tmp_path, capsys):
    p = tmp_path / "pedidos.csv"
    linhas = ["pedido,quando,valor"]
    for i in range(10):
        linhas.append(f"{1700000000 + i * 98765},2026-11-{10 + i:02d} 10:00:00,1")
    p.write_text("\n".join(linhas) + "\n")
    t = tabela.Tabela(str(p))
    assert t.prova_do_fuso == {}


# ── números, linhas ruins, categorias ────────────────────────────────────────


def test_csv_brasileiro_com_ponto_e_virgula_e_reais(tmp_path, capsys):
    p = tmp_path / "extrato.csv"
    p.write_text(
        "data;descricao;valor;categoria\n"
        "28/11/2026 14:30;Mercado;R$ 1.234,56;casa\n"
        "28/11/2026 18:05;Uber;-R$ 23,90;transporte\n"
        "29/11/2026 09:00;Padaria;3,50;casa\n"
        "29/11/2026;Ajuste;;casa\n"
        "ontem;Erro;10;casa\n",
        encoding="utf-8",
    )
    r = _json(capsys, "agrupar", str(p), "--por", "data:dia", "--soma", "valor")
    assert r["meta"]["separador"] == ";"
    assert [g[0] for g in r["grupos"]] == ["28/11/2026", "29/11/2026", "(sem data legível)"]
    assert r["grupos"][0][2] == "1210.66"
    assert r["total"] == [5, "1224.16"]
    assert r["meta"]["sem_data_legivel"] == 1
    assert r["meta"]["sem_valor_numerico"] == {"valor": 1}


def test_categoria_com_teto_de_grupos_fecha_com_o_total(tmp_path, capsys):
    p = tmp_path / "cat.csv"
    p.write_text("modelo,custo\n" + "".join(f"m{i % 7},{i}\n" for i in range(70)))
    r = _json(capsys, "agrupar", str(p), "--por", "modelo", "--soma", "custo", "--max-grupos", "3")
    assert len(r["grupos"]) == 3
    assert r["grupos"][0][0] == "m6"  # o maior primeiro
    mostrados = sum(int(g[2]) for g in r["grupos"])
    assert mostrados + int(r["omitidos"]["valores"][0]) == int(r["total"][1]) == sum(range(70))


def test_filtro(tmp_path, capsys):
    arq = _csv_openrouter(tmp_path)
    r = _json(capsys, "agrupar", str(arq), "--por", "model", "--soma", "cost_total",
              "--filtro", "model=minimax")
    assert r["grupos"] == [["minimax", 3, "0.013"]]
    assert r["meta"]["linhas_filtradas_fora"] == 3


@pytest.mark.parametrize(
    "texto,esperado",
    [("1.234,56", "1234.56"), ("1,234.56", "1234.56"), ("-R$ 1.060,00", "-1060.00"),
     ("3,5", "3.5"), ("12%", "12"), ("0.002509", "0.002509"), ("abc", None), ("", None)],
)
def test_numero(texto, esperado):
    v = tabela.numero(texto)
    assert (str(v) if v is not None else None) == esperado


# ── perfil ─────────────────────────────────────────────────────────────────────


def test_perfil_traz_fuso_janela_e_o_comando(tmp_path, capsys):
    arq = _csv_openrouter(tmp_path)
    codigo, out, _ = _rodar(capsys, "perfil", str(arq), "--fuso", "America/Fortaleza")
    assert codigo == 0
    assert "- created_at: data" in out
    assert "Fuso de created_at: UTC" in out
    assert "27/11/2026 22:20 → 28/11/2026 06:01 (2 dias de calendário)" in out
    assert "agrupar" in out and "--por created_at:hora" in out and "--soma cost_total" in out


def test_perfil_parcial_quando_estoura_o_tempo(tmp_path, capsys):
    p = tmp_path / "grande.csv"
    p.write_text("a,b\n" + "".join(f"{i},x\n" for i in range(12000)))
    codigo, out, _ = _rodar(capsys, "perfil", str(p), "--tempo-max", "0")
    assert codigo == 0
    assert "PERFIL PARCIAL" in out


def test_perfil_respeita_o_teto_de_caracteres_sem_cortar_o_comando(tmp_path, capsys):
    p = tmp_path / "largo.csv"
    cab = ",".join(f"coluna_com_nome_longo_{i}" for i in range(80))
    p.write_text(cab + "\n" + ",".join("valor" for _ in range(80)) + "\n")
    codigo, out, _ = _rodar(capsys, "perfil", str(p), "--max-chars", "1500")
    assert codigo == 0
    assert len(out) <= 1700
    assert "e mais" in out and "agrupar" in out


def test_memoria_nao_cresce_com_o_arquivo(tmp_path, capsys):
    """Em fluxo: 100 mil linhas, 2 grupos — o que fica na memória são os grupos."""
    p = tmp_path / "fluxo.csv"
    inicio = datetime(2026, 11, 1, tzinfo=timezone.utc)
    with p.open("w") as f:
        f.write("quando,valor\n")
        for i in range(100_000):
            f.write(f"{(inicio + timedelta(seconds=i)):%Y-%m-%d %H:%M:%S},1\n")
    r = _json(capsys, "agrupar", str(p), "--por", "quando:dia", "--soma", "valor")
    assert r["total"] == [100_000, "100000"]
    assert [g[1] for g in r["grupos"]] == [86_400, 13_600]


# ── várias quebras numa leitura (E2E session-7ca3d2a6: o pandas voltou por isso) ─


def test_tambem_por_da_outras_tabelas_na_mesma_leitura(tmp_path, capsys):
    arq = _csv_openrouter(tmp_path)
    r = _json(capsys, "agrupar", str(arq), "--por", "created_at:hora", "--tambem-por", "model",
              "--tambem-por", "created_at:dia", "--soma", "cost_total", "--fuso", "America/Fortaleza",
              "--filtro", "model!=tts")
    assert r["total"] == [5, "0.031"]
    por_modelo, por_dia = r["tambem"]
    assert por_modelo["grupo"] == ["model"]
    assert [g[0] for g in por_modelo["grupos"]] == ["glm", "minimax", "deepseek"]
    assert sum(g[1] for g in por_modelo["grupos"]) == 5
    assert [g[0] for g in por_dia["grupos"]] == ["27/11/2026", "28/11/2026"]
    assert r["buracos"]  # os buracos são só da quebra principal


def test_tambem_por_no_texto(tmp_path, capsys):
    arq = _csv_openrouter(tmp_path)
    codigo, out, _ = _rodar(capsys, "agrupar", str(arq), "--por", "created_at:dia",
                            "--tambem-por", "model", "--soma", "cost_total")
    assert codigo == 0
    assert "Também por: model (mesmas linhas, mesmo filtro)" in out
    assert sum(1 for ln in out.splitlines() if ln.startswith("TOTAL ")) == 2
