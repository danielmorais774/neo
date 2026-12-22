"""Previsão no get_weather (docs/busca-rapida-paralela-e-suficiencia-plan.md, F1).

Sem previsão, "vai chover mais tarde?" ia para a web (session-b8a91f73: 8 rodadas,
78 s). A resposta da Open-Meteo abaixo tem o formato real (medido em 10/12), sem rede.
"""

from __future__ import annotations

from typing import Any

import pytest

from modules.weather import executor as ex
from shared import ajustes as aj

_HORAS = [f"2026-12-10T{h:02d}:00" for h in range(16, 24)] + [f"2026-12-11T{h:02d}:00" for h in range(0, 4)]

_RESPOSTA = {
    "timezone": "America/Fortaleza",
    "current": {
        "time": "2026-12-10T16:30",
        "temperature_2m": 30.8,
        "relative_humidity_2m": 60,
        "apparent_temperature": 32.6,
        "wind_speed_10m": 22.3,
        "weather_code": 51,
    },
    "current_units": {
        "temperature_2m": "°C",
        "relative_humidity_2m": "%",
        "apparent_temperature": "°C",
        "wind_speed_10m": "km/h",
    },
    "hourly": {
        "time": _HORAS,
        #            16 17 18 19 20  21  22  23 | 00 01 02 03
        "precipitation_probability": [2, 0, 0, 2, 7, 55, 60, 12, 80, 90, 40, 10],
        "precipitation": [0, 0, 0, 0, 0.1, 0.4, 0.6, 0, 1.2, 2.0, 0.3, 0],
        "weather_code": [1, 1, 2, 2, 3, 61, 61, 3, 63, 63, 61, 3],
        "temperature_2m": [30.4, 30.1, 29.2, 28.4, 27.9, 27.5, 27.0, 26.9, 26.7, 26.5, 26.4, 26.3],
    },
    "daily": {
        "time": ["2026-12-10", "2026-12-11", "2026-12-12"],
        "weather_code": [53, 63, 3],
        "temperature_2m_max": [31.8, 30.4, 31.3],
        "temperature_2m_min": [26.8, 26.0, 24.7],
        "precipitation_probability_max": [71, 99, 20],
        "precipitation_sum": [1.7, 3.3, 0.0],
    },
}


class _Resp:
    def __init__(self, dados: dict[str, Any]):
        self._dados = dados

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return self._dados


class _Cliente:
    pedidos: list[dict[str, Any]] = []

    def __init__(self, *a, **k):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def get(self, url: str, params: dict[str, Any] | None = None):
        _Cliente.pedidos.append({"url": url, "params": dict(params or {})})
        if "geocoding" in url:
            return _Resp({"results": [{"name": "Bela Cruz", "admin1": "Ceará", "country": "Brasil",
                                       "latitude": -3.05, "longitude": -40.17}]})
        return _Resp(_RESPOSTA)


@pytest.fixture
def cliente(monkeypatch):
    _Cliente.pedidos = []
    monkeypatch.setattr(ex.httpx, "AsyncClient", _Cliente)
    return _Cliente


def _com_clima(monkeypatch, **campos):
    base = aj.Ajustes()
    monkeypatch.setattr(ex, "ajustes", lambda: base.model_copy(update={"clima": aj.Clima(**campos)}))


@pytest.mark.asyncio
async def test_pede_previsao_na_mesma_requisicao(cliente, monkeypatch):
    _com_clima(monkeypatch)
    await ex.WeatherExecutor().execute("get_weather", {"city": "Bela Cruz"})
    previsao = [p for p in cliente.pedidos if p["url"] == ex.WEATHER_URL]
    assert len(previsao) == 1
    params = previsao[0]["params"]
    assert "precipitation_probability" in params["hourly"]
    assert params["forecast_hours"] == 24
    assert "precipitation_probability_max" in params["daily"]
    assert params["forecast_days"] == 7


@pytest.mark.asyncio
async def test_mantem_os_campos_de_agora(cliente, monkeypatch):
    _com_clima(monkeypatch)
    r = await ex.WeatherExecutor().execute("get_weather", {"city": "Bela Cruz"})
    assert r["city"] == "Bela Cruz, Ceará, Brasil"
    assert r["temperature"] == "30.8°C"
    assert r["condition"] == "Garoa leve"
    assert r["horario_local"] == "16:30"


@pytest.mark.asyncio
async def test_resto_de_hoje_vem_da_serie_por_hora(cliente, monkeypatch):
    """A chance diária de hoje (71%) inclui a manhã; o resto de hoje é só 16h–23h."""
    _com_clima(monkeypatch)
    r = await ex.WeatherExecutor().execute("get_weather", {"city": "Bela Cruz"})
    resto = r["resto_de_hoje"]
    assert resto["chance_de_chuva_max"] == "60%"
    assert resto["horas_com_chance_alta"] == ["21h", "22h"]
    assert resto["chuva_prevista_mm"] == 1.1
    assert "modelo numérico" in r["fonte_da_previsao"]


@pytest.mark.asyncio
async def test_blocos_mostram_a_pior_condicao_e_a_chance_maxima(cliente, monkeypatch):
    _com_clima(monkeypatch, bloco_horas=3)
    r = await ex.WeatherExecutor().execute("get_weather", {"city": "Bela Cruz"})
    blocos = r["proximas_horas"]
    assert len(blocos) == 4
    assert blocos[0] == {
        "periodo": "10/12 16h–19h",
        "chance_de_chuva_max": "2%",
        "chuva_prevista_mm": 0,
        "condicao": "Parcialmente nublado",
        "temperatura": "29–30°C",
    }
    assert blocos[1]["chance_de_chuva_max"] == "55%"
    assert blocos[1]["condicao"] == "Chuva leve"
    assert blocos[2]["periodo"] == "10/12 22h–01h"
    assert blocos[3]["periodo"] == "11/12 01h–04h"


@pytest.mark.asyncio
async def test_dias_com_nome_e_data(cliente, monkeypatch):
    _com_clima(monkeypatch)
    r = await ex.WeatherExecutor().execute("get_weather", {"city": "Bela Cruz"})
    assert [d["dia"] for d in r["dias"]] == ["hoje (qui 10/12)", "amanhã (sex 11/12)", "sáb 12/12"]
    assert r["dias"][1]["chance_de_chuva_max"] == "99%"
    assert r["dias"][1]["condicao"] == "Chuva moderada"
    assert r["dias"][2]["min"] == "25°C"


@pytest.mark.asyncio
async def test_zero_desliga_a_previsao(cliente, monkeypatch):
    _com_clima(monkeypatch, previsao_horas=0, previsao_dias=0)
    r = await ex.WeatherExecutor().execute("get_weather", {"city": "Bela Cruz"})
    params = [p for p in cliente.pedidos if p["url"] == ex.WEATHER_URL][0]["params"]
    assert "hourly" not in params and "daily" not in params
    assert "proximas_horas" not in r and "dias" not in r and "fonte_da_previsao" not in r


@pytest.mark.asyncio
async def test_previsao_torta_nao_derruba_a_tool(cliente, monkeypatch):
    _com_clima(monkeypatch)
    torta = dict(_RESPOSTA, hourly={"time": ["xx"], "precipitation_probability": [None]}, daily=None)
    monkeypatch.setattr(_Cliente, "get", lambda self, url, params=None: _async(_Resp(torta)))
    r = await ex.WeatherExecutor().execute("get_weather", {"lat": -3.05, "lon": -40.17})
    assert r["temperature"] == "30.8°C"
    assert "dias" not in r


async def _async(valor):
    return valor
