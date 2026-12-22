"""Weather tool definitions — server-side."""

from shared import ToolParameter, ToolSchema

WEATHER_TOOLS: list[ToolSchema] = [
    ToolSchema(
        name="get_weather",
        description=(
            "Obtém o clima/tempo usando a API Open-Meteo (gratuita, sem chave): o tempo de "
            "AGORA e a PREVISÃO numa chamada só. `proximas_horas` (blocos das próximas horas, "
            "com chance de chuva), `resto_de_hoje` e `dias` (hoje, amanhã e os próximos dias, com o dia da semana) "
            "respondem 'vai chover mais tarde?', 'e amanhã?', 'e no sábado?', 'vai esfriar à noite?' — não "
            "busque na web o que já veio aqui. É previsão de modelo numérico, não medição: "
            "diga assim, sem inventar explicação para divergência com o tempo de agora. "
            "Informe a 'city' (qualquer cidade do mundo) OU 'lat'/'lon' (ex: GPS). "
            "NÃO invente cidade: se o usuário não disser e você não souber, use "
            "get_user_location antes. Sem cidade nem coordenadas, retorna needs_city. "
            "Mais de uma cidade: uma chamada por cidade, TODAS na mesma resposta — rodam ao mesmo tempo."
        ),
        router_summary="Clima/tempo de uma cidade (ou lat/lon): agora e previsão (próximas horas e dias).",
        module="weather",
        execution="server-side",
        timeout=15,
        parameters={
            "city": ToolParameter(
                type="string",
                description="Nome da cidade (ex: 'Brasília', 'Campinas', 'Rio de Janeiro'). Opcional se passar lat/lon.",
                required=False,
            ),
            "lat": ToolParameter(
                type="number",
                description="Latitude (ex: do GPS do dispositivo). Use junto com lon, dispensa a cidade.",
                required=False,
            ),
            "lon": ToolParameter(
                type="number",
                description="Longitude (ex: do GPS do dispositivo). Use junto com lat.",
                required=False,
            ),
        },
    ),
]
