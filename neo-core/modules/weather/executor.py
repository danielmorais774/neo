"""Weather tool executor — uses Open-Meteo free API (no API key needed).

No hardcoded cities and no guessing: a city is geocoded on demand (works
worldwide), or precise ``lat``/``lon`` (e.g. from device GPS) are used directly.
When neither is given, the tool signals ``needs_city`` so the caller resolves the
user's location (PKS → GPS → ask) instead of defaulting to some random city.
"""

import logging
from datetime import date
from typing import Any

import httpx

from shared.ajustes import ajustes

logger = logging.getLogger(__name__)

HOURLY_VARS = "precipitation_probability,precipitation,weather_code,temperature_2m"
DAILY_VARS = (
    "weather_code,temperature_2m_max,temperature_2m_min,"
    "precipitation_probability_max,precipitation_sum"
)
FONTE_DA_PREVISAO = (
    "Open-Meteo: modelo numérico de previsão, não medição. A chance de chuva é "
    "a probabilidade do modelo para aquela hora ou dia."
)

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
WEATHER_URL = "https://api.open-meteo.com/v1/forecast"


class WeatherExecutor:
    """Executes weather tool calls using Open-Meteo API."""

    async def execute(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Execute a weather tool.

        Args:
            tool_name: Tool name (currently only 'get_weather').
            arguments: ``city`` and/or ``lat``/``lon``.

        Returns:
            Weather data dict, or ``{"error": ..., "needs_city": True}`` when the
            location is unknown.
        """
        if tool_name != "get_weather":
            raise ValueError(f"Unknown weather tool: {tool_name}")

        city = str(arguments.get("city") or "").strip()
        lat = arguments.get("lat", arguments.get("latitude"))
        lon = arguments.get("lon", arguments.get("longitude"))

        # 1. Precise coordinates (e.g. device GPS) win — no geocoding needed.
        coords: tuple[float, float] | None = None
        label = city
        if lat is not None and lon is not None:
            try:
                coords = (float(lat), float(lon))
                label = city or "sua localização"
            except (TypeError, ValueError):
                coords = None

        # 2. Geocode the city name (any city worldwide).
        if coords is None:
            if not city:
                return {
                    "error": "needs_city",
                    "needs_city": True,
                    "message": (
                        "Nenhuma cidade informada. Resolva a localização do usuário "
                        "(get_user_location) ou pergunte de qual cidade ele quer o clima."
                    ),
                }
            geocoded = await self._geocode(city)
            if not geocoded:
                return {
                    "error": "city_not_found",
                    "needs_city": True,
                    "message": f"Não encontrei a cidade '{city}'. Confirme o nome com o usuário.",
                }
            coords, label = geocoded

        lat_f, lon_f = coords
        cfg = ajustes().clima
        params: dict[str, Any] = {
            "latitude": lat_f,
            "longitude": lon_f,
            "current": "temperature_2m,relative_humidity_2m,apparent_temperature,wind_speed_10m,weather_code",
            "timezone": "auto",
        }
        # Previsão na MESMA requisição: sem ela, "vai chover mais tarde?" ia para
        # a web (session-b8a91f73: 8 rodadas, 78 s). A série por hora começa na
        # hora atual (`forecast_hours`), então o que volta é só o que ainda vem.
        if cfg.previsao_horas:
            params["hourly"] = HOURLY_VARS
            params["forecast_hours"] = cfg.previsao_horas
        if cfg.previsao_dias:
            params["daily"] = DAILY_VARS
            params["forecast_days"] = cfg.previsao_dias
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(WEATHER_URL, params=params)
                resp.raise_for_status()
                data = resp.json()
        except Exception as e:  # network/timeout/HTTP error → report, don't crash the agent
            logger.warning(f"Weather fetch failed for '{label}' ({lat_f},{lon_f}): {e}")
            return {"error": f"Falha ao consultar o clima: {e}"}

        current = data.get("current", {})
        units = data.get("current_units", {})

        weather_code = current.get("weather_code", 0)
        description = self._weather_code_to_description(weather_code)

        out: dict[str, Any] = {
            "city": label,
            "temperature": f"{current.get('temperature_2m', 'N/A')}{units.get('temperature_2m', '°C')}",
            "feels_like": f"{current.get('apparent_temperature', 'N/A')}{units.get('apparent_temperature', '°C')}",
            "humidity": f"{current.get('relative_humidity_2m', 'N/A')}{units.get('relative_humidity_2m', '%')}",
            "wind_speed": f"{current.get('wind_speed_10m', 'N/A')}{units.get('wind_speed_10m', 'km/h')}",
            "condition": description,
        }
        if current.get("time"):
            out["horario_local"] = str(current["time"])[11:16]
        previsao = self._previsao(data, cfg)
        if previsao:
            out.update(previsao)
            out["fonte_da_previsao"] = FONTE_DA_PREVISAO
        return out

    def _previsao(self, data: dict[str, Any], cfg: Any) -> dict[str, Any]:
        """Resume a previsão da Open-Meteo no que responde "vai chover mais tarde / amanhã?".

        Por hora, em blocos de ``cfg.bloco_horas``; por dia, um item por dia. O
        resto de hoje sai da série POR HORA: a chance diária de hoje inclui as
        horas que já passaram (a manhã chuvosa não diz nada sobre a noite).
        Dado que falta ou vem torto não derruba a tool: o bloco simplesmente sai.
        """
        out: dict[str, Any] = {}
        try:
            horas = _serie_por_hora(data.get("hourly") or {}) if cfg.previsao_horas else []
        except (TypeError, ValueError):
            horas = []
        if horas:
            blocos = []
            for i in range(0, len(horas), cfg.bloco_horas):
                blocos.append(_bloco(horas[i:i + cfg.bloco_horas], self._weather_code_to_description))
            out["proximas_horas"] = blocos
            hoje = horas[0]["dia"]
            resto = [h for h in horas if h["dia"] == hoje]
            if resto:
                out["resto_de_hoje"] = {
                    "chance_de_chuva_max": _pct(max((h["chance"] for h in resto if h["chance"] is not None), default=None)),
                    "chuva_prevista_mm": round(sum(h["mm"] or 0 for h in resto), 1),
                    "horas_com_chance_alta": [
                        f"{h['hora']}h" for h in resto
                        if h["chance"] is not None and h["chance"] >= cfg.chance_alta
                    ],
                }
        try:
            dias = _serie_diaria(data.get("daily") or {}) if cfg.previsao_dias else []
        except (TypeError, ValueError):
            dias = []
        if dias:
            out["dias"] = [
                {
                    "dia": _nome_do_dia(i, d["data"]),
                    "condicao": self._weather_code_to_description(d["codigo"]) if d["codigo"] is not None else None,
                    "min": _graus(d["min"]),
                    "max": _graus(d["max"]),
                    "chance_de_chuva_max": _pct(d["chance"]),
                    "chuva_prevista_mm": d["mm"],
                }
                for i, d in enumerate(dias)
            ]
        return out

    async def _geocode(self, city: str) -> tuple[tuple[float, float], str] | None:
        """Geocode a city name using Open-Meteo. Returns (coords, label) or None."""
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.get(
                    GEOCODING_URL,
                    params={"name": city, "count": 1, "language": "pt"},
                )
                resp.raise_for_status()
                data = resp.json()

            results = data.get("results", [])
            if results:
                top = results[0]
                label_parts = [top.get("name", city)]
                if top.get("admin1"):
                    label_parts.append(str(top["admin1"]))
                if top.get("country"):
                    label_parts.append(str(top["country"]))
                return (top["latitude"], top["longitude"]), ", ".join(label_parts)
            return None
        except Exception as e:
            logger.warning(f"Geocoding failed for '{city}': {e}")
            return None

    @staticmethod
    def _weather_code_to_description(code: int) -> str:
        """Convert WMO weather code to Portuguese description."""
        descriptions = {
            0: "Céu limpo",
            1: "Predominantemente limpo",
            2: "Parcialmente nublado",
            3: "Nublado",
            45: "Neblina",
            48: "Neblina com geada",
            51: "Garoa leve",
            53: "Garoa moderada",
            55: "Garoa intensa",
            61: "Chuva leve",
            63: "Chuva moderada",
            65: "Chuva forte",
            71: "Neve leve",
            73: "Neve moderada",
            75: "Neve forte",
            80: "Pancadas de chuva leves",
            81: "Pancadas de chuva moderadas",
            82: "Pancadas de chuva fortes",
            95: "Tempestade",
            96: "Tempestade com granizo leve",
            99: "Tempestade com granizo forte",
        }
        return descriptions.get(code, f"Código meteorológico {code}")


def _lista(serie: dict[str, Any], chave: str, n: int) -> list[Any]:
    valores = list(serie.get(chave) or [])
    return (valores + [None] * n)[:n]


def _serie_por_hora(hourly: dict[str, Any]) -> list[dict[str, Any]]:
    tempos = list(hourly.get("time") or [])
    n = len(tempos)
    chance = _lista(hourly, "precipitation_probability", n)
    mm = _lista(hourly, "precipitation", n)
    cod = _lista(hourly, "weather_code", n)
    temp = _lista(hourly, "temperature_2m", n)
    return [
        {
            "dia": str(t)[:10],
            "hora": int(str(t)[11:13]),
            "chance": chance[i],
            "mm": mm[i],
            "codigo": cod[i],
            "temp": temp[i],
        }
        for i, t in enumerate(tempos)
    ]


def _serie_diaria(daily: dict[str, Any]) -> list[dict[str, Any]]:
    datas = list(daily.get("time") or [])
    n = len(datas)
    cod = _lista(daily, "weather_code", n)
    tmin = _lista(daily, "temperature_2m_min", n)
    tmax = _lista(daily, "temperature_2m_max", n)
    chance = _lista(daily, "precipitation_probability_max", n)
    mm = _lista(daily, "precipitation_sum", n)
    return [
        {"data": str(d), "codigo": cod[i], "min": tmin[i], "max": tmax[i], "chance": chance[i], "mm": mm[i]}
        for i, d in enumerate(datas)
    ]


_SEMANA = ("seg", "ter", "qua", "qui", "sex", "sáb", "dom")


def _nome_do_dia(i: int, data: str) -> str:
    """"hoje (qui 10/12)", "amanhã (sex 11/12)", "sáb 12/12": o dia da semana responde "e no sábado?"."""
    try:
        semana = _SEMANA[date.fromisoformat(data).weekday()]
    except ValueError:
        semana = ""
    dia = f"{semana} {data[8:10]}/{data[5:7]}".strip()
    if i == 0:
        return f"hoje ({dia})"
    if i == 1:
        return f"amanhã ({dia})"
    return dia


def _pct(valor: Any) -> str | None:
    return None if valor is None else f"{round(valor)}%"


def _graus(valor: Any) -> str | None:
    return None if valor is None else f"{round(valor)}°C"


#: Gravidade do código WMO, para o bloco mostrar a PIOR condição das suas horas
#: (uma hora de pancada num bloco de sol não pode sumir).
def _gravidade(codigo: Any) -> int:
    return -1 if codigo is None else int(codigo)


def _bloco(horas: list[dict[str, Any]], descrever: Any) -> dict[str, Any]:
    ini, fim = horas[0], horas[-1]
    chances = [h["chance"] for h in horas if h["chance"] is not None]
    temps = [h["temp"] for h in horas if h["temp"] is not None]
    pior = max(horas, key=lambda h: _gravidade(h["codigo"]))
    bloco: dict[str, Any] = {
        "periodo": f"{ini['dia'][8:10]}/{ini['dia'][5:7]} {ini['hora']:02d}h–{(fim['hora'] + 1) % 24:02d}h",
        "chance_de_chuva_max": _pct(max(chances) if chances else None),
        "chuva_prevista_mm": round(sum(h["mm"] or 0 for h in horas), 1),
        "condicao": descrever(pior["codigo"]) if pior["codigo"] is not None else None,
    }
    if temps:
        bloco["temperatura"] = (
            _graus(min(temps)) if round(min(temps)) == round(max(temps))
            else f"{round(min(temps))}–{round(max(temps))}°C"
        )
    return bloco
