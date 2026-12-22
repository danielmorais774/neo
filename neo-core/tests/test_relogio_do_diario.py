"""Relógio por rodada e por tool no diário da sessão (busca-rapida F0).

O script ``scripts/medir_buscas_do_turno.py`` lê estas linhas; o teste amarra o
formato que um escreve ao que o outro reconhece.
"""

from __future__ import annotations

import importlib.util
from datetime import datetime, timezone
from pathlib import Path

import pytest

from observability import session_file_logger as sfl

_RAIZ = Path(__file__).resolve().parents[1]


def _script():
    spec = importlib.util.spec_from_file_location(
        "medir_buscas_do_turno", _RAIZ / "scripts" / "medir_buscas_do_turno.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def slog(tmp_path, monkeypatch):
    monkeypatch.setattr(sfl, "_LOGS_DIR", tmp_path)
    return sfl.SessionFileLogger("00000000-0000-0000-0000-00000000abcd")


def test_linha_do_relogio_tem_inicio_fim_e_duracao(slog):
    inicio = datetime(2026, 12, 10, 19, 11, 19, 200000, tzinfo=timezone.utc)
    slog.log_relogio("tool web_fetch", inicio, 7084.4)
    texto = slog._path.read_text(encoding="utf-8")
    assert "- ⏱ **tool web_fetch** · `19:11:19.200` → `19:11:26.284` · `7084 ms`" in texto


def test_relogio_da_rodada_usa_o_numero_do_cabecalho(slog):
    slog.new_interaction("oi")
    slog.log_llm_request("COGNITIVE", [{"role": "user", "content": "oi"}])
    slog.log_llm_request("COGNITIVE", [{"role": "user", "content": "oi"}])
    inicio = datetime(2026, 12, 10, 19, 0, 0, tzinfo=timezone.utc)
    slog.log_relogio_da_rodada(inicio, 1500)
    slog.log_relogio_da_rodada(inicio, 300, "(retentativa)")
    texto = slog._path.read_text(encoding="utf-8")
    assert "**rodada 2** ·" in texto
    assert "**rodada 2 (retentativa)** ·" in texto


def test_script_le_o_que_o_diario_escreve(slog, tmp_path):
    slog.new_interaction("vai chover?")
    inicio = datetime(2026, 12, 10, 19, 0, 0, tzinfo=timezone.utc)
    slog.log_llm_request("COGNITIVE", [{"role": "user", "content": "vai chover?"}])
    slog.log_relogio_da_rodada(inicio, 4000)
    slog.log_event("Cognitive Tool", "→ `web_search` {'query': 'x'}")
    slog.log_relogio("tool web_search", inicio, 900)
    slog.log_llm_request("COGNITIVE", [{"role": "user", "content": "vai chover?"}])
    slog.log_relogio_da_rodada(inicio, 2500)
    slog.record_step_timing("LLM (resposta)", 6500)
    slog.log_final_response("deve chover", "COGNITIVE")
    slog.log_timing_summary(7400)

    mod = _script()
    linhas = [mod._medir(s, n, t) for s, n, t in mod._turnos(str(slog._path))]
    r = [x for x in linhas if x][0]
    assert r["rodadas"] == 2
    assert r["web_search"] == 1
    assert r["llm_ms_relogio"] == 6500
    assert r["tools_ms_relogio"] == {"web_search": 900}
    assert r["total_ms"] == 7400
    assert r["sem_resposta"] is False
    assert mod._resumo([r])["turnos"] == 1


def test_script_ignora_turno_sem_web(slog):
    slog.new_interaction("oi")
    slog.log_llm_request("COGNITIVE", [{"role": "user", "content": "oi"}])
    mod = _script()
    assert [mod._medir(s, n, t) for s, n, t in mod._turnos(str(slog._path))] == [None]


def test_turno_com_erro_de_llm_fica_fora_das_contas(slog):
    slog.new_interaction("vai chover?")
    slog.log_event("Cognitive Tool", "→ `web_search` {'query': 'x'}")
    slog.log_event("Erro LLM", "503")
    slog.log_timing_summary(200000)
    mod = _script()
    linhas = [mod._medir(s, n, t) for s, n, t in mod._turnos(str(slog._path))]
    assert linhas[0]["erro_llm"] == 1
    resumo = mod._resumo(linhas)
    assert resumo["turnos"] == 0 and resumo["fora_por_erro_llm"] == 1


def test_todos_conta_turno_sem_web(slog):
    slog.new_interaction("oi")
    mod = _script()
    [(s, n, t)] = list(mod._turnos(str(slog._path)))
    assert mod._medir(s, n, t, todos=True)["web_search"] == 0


# ── Busca rápida F6: quem respondeu a busca ──────────────────────────────────
# A régua de 10/12 comparou a F6 (Google CSE sem cota, tudo no ddgs, 2ª volta no
# cache) com uma base feita no CSE. O diário passou a dizer o backend de cada busca.


def test_linha_do_backend_diz_cache_e_fallback():
    from modules.desktop.ai_service import _linha_do_backend_da_busca

    inicio = datetime(2026, 12, 10, 23, 22, 3, tzinfo=timezone.utc)
    velha = {
        "backend": "ddgs",
        "searched_at": "2026-12-10T23:14:32.322715+00:00",
        "fallback": "searxng: sem resultado com 1 motor(es) fora (google cse: too many requests)",
    }
    assert _linha_do_backend_da_busca(velha, inicio) == (
        "backend=ddgs consultas=1 cache=sim "
        "fallback=searxng: sem resultado com 1 motor(es) fora (google cse: too many requests)"
    )
    nova = {"backend": "searxng,ddgs", "consultas": ["a", "b"], "searched_at": "2026-12-10T23:22:04+00:00"}
    assert _linha_do_backend_da_busca(nova, inicio) == "backend=searxng,ddgs consultas=2 cache=nao"
    assert _linha_do_backend_da_busca({"backend": "ddgs"}, inicio).endswith("cache=?")


def test_script_soma_backends_cache_e_cota(slog):
    from modules.desktop.ai_service import _linha_do_backend_da_busca

    inicio = datetime(2026, 12, 10, 23, 22, 3, tzinfo=timezone.utc)
    slog.new_interaction("quanto foi o jogo?")
    slog.log_llm_request("COGNITIVE", [{"role": "user", "content": "quanto foi o jogo?"}])
    slog.log_event("Cognitive Tool", "→ `web_search` {'query': 'x', 'consultas': ['y']}")
    slog.log_event("Backend da busca", _linha_do_backend_da_busca({
        "backend": "ddgs", "consultas": ["x", "y"], "searched_at": "2026-12-10T23:14:32+00:00",
        "fallback": "searxng: sem resultado com 1 motor(es) fora (google cse: too many requests)",
    }, inicio))
    slog.log_event("Cognitive Tool", "→ `web_search` {'query': 'z'}")
    slog.log_event("Backend da busca", _linha_do_backend_da_busca({
        "backend": "searxng,bing_noticias", "searched_at": "2026-12-10T23:22:05+00:00",
    }, inicio))
    slog.log_final_response("2 a 1", "COGNITIVE")
    slog.log_timing_summary(9000)

    mod = _script()
    [r] = [x for x in (mod._medir(s, n, t) for s, n, t in mod._turnos(str(slog._path))) if x]
    assert r["backends"] == {"ddgs": 1, "searxng": 1, "bing_noticias": 1}
    assert (r["buscas_do_cache"], r["consultas_web"], r["buscas_sem_cota"]) == (1, 3, 1)
    assert mod._resumo([r])["busca"] == {
        "backends": {"ddgs": 1, "searxng": 1, "bing_noticias": 1},
        "consultas": 3, "do_cache": 1, "sem_cota": 1,
    }


def test_turno_sem_evento_de_backend_nao_tem_bloco_busca(slog):
    slog.new_interaction("vai chover?")
    slog.log_event("Cognitive Tool", "→ `web_search` {'query': 'x'}")
    slog.log_final_response("deve chover", "COGNITIVE")
    slog.log_timing_summary(5000)
    mod = _script()
    [r] = [x for x in (mod._medir(s, n, t) for s, n, t in mod._turnos(str(slog._path))) if x]
    assert r["backends"] is None
    assert "busca" not in mod._resumo([r])
