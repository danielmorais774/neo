"""O pedido de relatório que o Neo manda ao GPT Researcher (``custom_prompt``).

docs/pesquisa-web-implementacao-plan.md §2.6. O ``write_report`` do SDK aceita
um prompt próprio e o usa no lugar do dele (``{custom_prompt}\\n\\nContext: ...``).
O formato é decisão do Neo, não do SDK:

- o prompt padrão trata ``TOTAL_WORDS`` como MÍNIMO ("at least N words"), e a
  1ª pesquisa da F3 (01/12) saiu com 1181 palavras para um pedido "curto";
- citação só com URL que está no contexto (o que o retriever do Neo entregou),
  para a conferência da F5 poder exigir isso;
- lacuna dita, não escondida;
- data E HORA com fuso: só com a data ("Hoje é 01/12"), o modelo não conseguia
  dizer o que estava nas últimas 24 horas e descartou 9 de 11 fontes (régua F3);
- é um relatório, não uma conversa: numa rodada da F3 ele pediu ao usuário "a
  lista dos seus sites", e um job em segundo plano não tem a quem perguntar.
"""

from __future__ import annotations


def prompt_relatorio(
    pergunta: str,
    *,
    palavras_max: int,
    agora: str,
    recorte: str = "geral",
    escopo: str = "web",
    instrucoes: str = "",
    min_fontes: int | None = None,
    fontes: str = "qualquer",
) -> str:
    """``agora`` já vem formatado com fuso, ex.: "01/12/2026 00:10 (horário de Brasília, UTC-3)".

    ``instrucoes`` são as exigências copiadas do pedido (``web_pesquisa``): vão
    numa linha própria, para a pergunta continuar sendo só o tema.

    ``fontes`` (``oficiais``/``academicas``) é a exigência de origem das fontes.
    Quem a cumpre é o retriever (busca a mais e preferência); aqui o redator só
    é avisado para apoiar as afirmações nelas e dizer quando não as teve.

    A 1ª seção é ``## Resposta``: "comece pela resposta direta" não bastou. No
    E2E 438ff5dd o relatório abriu com definições e deixou "quando cada um vale
    a pena", a pergunta, para a última seção.
    """
    linhas = [
        f'Responda em português do Brasil à pergunta: "{pergunta.strip()}"',
    ]
    if (instrucoes or "").strip():
        linhas.append(f'Exigências do pedido, que o relatório precisa cumprir: "{instrucoes.strip()}"')
    if min_fontes:
        linhas.append(f"Cite pelo menos {int(min_fontes)} fontes diferentes, se o contexto tiver tantas.")
    linhas += [
        f"Use SOMENTE o contexto abaixo: trechos de páginas lidas, cada um com a URL de origem. Agora é {agora}.",
        f"Tamanho: no máximo {palavras_max} palavras.",
        "Cite a fonte de toda afirmação factual com link Markdown no formato [Nome do site](URL), usando apenas "
        "URLs que aparecem no contexto. Nunca invente URL nem cite fonte que não está no contexto.",
        "Quando o contexto trouxer documentação oficial ou fonte primária, prefira-a às demais.",
        "Isto é um relatório entregue depois, não uma conversa: nunca peça informação, confirmação ou lista ao "
        "usuário. Faça o melhor com o contexto e diga o que faltou.",
        "Se o contexto não cobre parte da pergunta, termine com a seção '## O que não encontrei', dizendo o que faltou.",
        "Não escreva seção de referências nem bibliografia no fim: as fontes já estão nos links.",
    ]
    # Notícias não passam pelo GPT Researcher (F6: core/pesquisa/noticias.py): aqui é sempre relatório.
    linhas.append(
        "Estrutura: a PRIMEIRA seção é '## Resposta', que responde à pergunta de forma direta em até 6 frases "
        "(numa comparação: quando escolher cada opção). Depois vêm as seções que a sustentam."
    )
    if fontes == "oficiais":
        linhas.append(
            "O usuário pediu FONTES OFICIAIS: apoie cada afirmação na documentação oficial ou no site do próprio "
            "projeto/órgão quando o contexto a tiver; use as outras só para completar. Se uma parte importante "
            "não tiver fonte oficial no contexto, diga isso em '## O que não encontrei'. Fonte oficial de um "
            "projeto falando de OUTRO (a comparação que um deles escreveu) é a visão de uma das partes: diga quem "
            "escreveu ao usar, e não apresente a recomendação dela como neutra."
        )
    elif fontes == "academicas":
        linhas.append(
            "O usuário pediu FONTES ACADÊMICAS: apoie as afirmações em artigos, estudos e publicações "
            "científicas do contexto; use as outras só para completar e diga quando faltou fonte acadêmica."
        )
    if escopo in ("fontes_cadastradas", "cadastro"):
        linhas.append(
            "O contexto já vem SOMENTE dos sites que o usuário acompanha: são essas as fontes pedidas. "
            "Não cite nem sugira outros sites."
        )
    return "\n".join(linhas)
