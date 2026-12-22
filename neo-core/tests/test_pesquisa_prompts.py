"""Prompt do relatório que o Neo manda ao GPT Researcher (core/pesquisa/prompts.py)."""

from core.pesquisa.prompts import prompt_relatorio

AGORA = "01/12/2026 00:10 (horário de Brasília, UTC-3)"


def test_prompt_geral_tem_hora_teto_e_regras_de_citacao():
    p = prompt_relatorio("Kafka ou RabbitMQ?", palavras_max=400, agora=AGORA)
    assert AGORA in p  # só a data não bastava para "últimas 24 horas" (régua F3)
    assert "no máximo 400 palavras" in p
    assert "apenas URLs que aparecem no contexto" in p.replace("\n", " ")
    assert "nunca peça informação" in p  # job em segundo plano não pergunta
    assert "últimas 24 horas" not in p and "sites que o usuário acompanha" not in p


def test_prompt_de_noticias_do_cadastro():
    p = prompt_relatorio("notícias de IA", palavras_max=400, agora=AGORA, escopo="fontes_cadastradas")
    assert "SOMENTE dos sites que o usuário acompanha" in p
    assert "últimas 24 horas" not in p  # notícias saíram do GPT Researcher (F6)
