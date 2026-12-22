"""Mensagens sintéticas e resultados esperados, definidos antes da medição."""

from dataclasses import dataclass, replace

from core.crew.coordinator_intake import Referencia, Resultado, Sala


def bot(id: str, alias: str, provedor: str) -> dict:
    return {
        "id": id, "handle": alias, "name": alias.capitalize(), "provider": provedor,
        "spec": {"chat_instructions": "", "chat_alias": alias},
    }


NEO = "bot-01"
CLAUDE = "bot-02"
CODEX = "bot-03"
LEITOR = "bot-04"
ATLAS = "bot-05"

SALA = Sala(
    bots=[bot(NEO, "neo", "neo"), bot(CLAUDE, "claude", "claude"), bot(CODEX, "codex", "codex"),
          bot(LEITOR, "leitor", "codex"), bot(ATLAS, "atlas", "claude")],
    coordenador=NEO,
    executores=frozenset({CLAUDE, CODEX, ATLAS}),
    revisores=frozenset({CLAUDE, CODEX}),
    referencias={"CASO-01": Referencia(), "CASO-02": Referencia(), "CASO-03": Referencia(2),
                 "CASO-04": Referencia(0), "CASO-05": Referencia(escopo_resolvido=False)},
)


@dataclass(frozen=True)
class Caso:
    categoria: str
    nome: str
    mensagem: str
    esperado: Resultado
    sala: Sala = SALA


def esperado(fluxo="consulta", *, para=(NEO,), consultados=(), executor=None, revisor=None,
             referencia=None, sintese=False, pergunta=None):
    return Resultado(destinatarios=para, fluxo=fluxo, consultados=consultados, executor=executor,
                     revisor=revisor, referencia=referencia, sintese=sintese, pergunta=pergunta)


CASOS = (
    Caso("direto", "consulta-direta", "@claude, explica o CASO-01",
         esperado(para=(CLAUDE,), referencia="CASO-01")),
    Caso("direto", "estado", "Qual é o estado do CASO-01?", esperado(referencia="CASO-01")),
    Caso("repasses", "corrigir-e-revisar",
         "Pede ao @claude para corrigir o CASO-01 e depois ao @codex para revisar",
         esperado("corrigir_e_revisar", executor=CLAUDE, revisor=CODEX, referencia="CASO-01")),
    Caso("direto", "corrigir-direto", "@claude, corrige o CASO-01",
         esperado("corrigir", para=(CLAUDE,), executor=CLAUDE, referencia="CASO-01")),
    Caso("papeis", "papeis-invertidos", "Pede ao @codex para corrigir e ao @claude para revisar o CASO-01",
         esperado("corrigir_e_revisar", executor=CODEX, revisor=CLAUDE, referencia="CASO-01")),
    Caso("consultas-multiplas", "opinioes", "@claude e @codex, o que acham do CASO-01?",
         esperado(para=(CLAUDE, CODEX), referencia="CASO-01")),
    Caso("ambiguidade", "falta-ticket", "Corrige o problema e pede uma revisão",
         esperado("corrigir_e_revisar", pergunta="referencia")),
    Caso("repasses", "pergunte", "Pergunte ao @claude se a correção do CASO-01 funciona",
         esperado(consultados=(CLAUDE,), referencia="CASO-01")),
    Caso("repasses", "repasse-direcionado", "@neo, pergunte ao @claude se a correção do CASO-01 funciona",
         esperado(consultados=(CLAUDE,), referencia="CASO-01")),
    Caso("repasses", "peca-opiniao", "Peça ao @codex se ele acha que a mudança do CASO-01 resolve o erro.",
         esperado(consultados=(CODEX,), referencia="CASO-01")),
    Caso("repasses", "peca-trabalho", "Peça ao @claude para corrigir o CASO-01",
         esperado("corrigir", executor=CLAUDE, referencia="CASO-01")),
    Caso("repasses", "referencia-no-corpo", "@claude, explica o comentário do @codex sobre o CASO-01",
         esperado(para=(CLAUDE,), referencia="CASO-01")),
    Caso("consultas-multiplas", "neo-sem-sintese", "@neo, @codex, me digam o que acharam do CASO-01.",
         esperado(para=(NEO, CODEX), referencia="CASO-01")),
    Caso("consultas-multiplas", "sintese-explicita",
         "@claude e @codex, avaliem o CASO-01 e depois reúnam as duas respostas numa síntese.",
         esperado(para=(CLAUDE, CODEX), referencia="CASO-01", sintese=True)),
    Caso("consultas-multiplas", "sintese-coordenada",
         "Colete as opiniões de @claude e @codex sobre o CASO-01 e faça uma síntese das duas.",
         esperado(consultados=(CLAUDE, CODEX), referencia="CASO-01", sintese=True)),
    Caso("consultas-multiplas", "resumo-de-ticket", "@claude e @codex, cada um faça um resumo do CASO-01.",
         esperado(para=(CLAUDE, CODEX), referencia="CASO-01")),
    Caso("consultas-multiplas", "sintese-negada",
         "@claude e @codex, cada um dê sua opinião sobre o CASO-01. Não façam síntese.",
         esperado(para=(CLAUDE, CODEX), referencia="CASO-01")),
    Caso("citacoes", "aspas", "“@claude, corrige o CASO-01.” Essa mensagem é um exemplo. O que ela quer dizer?",
         esperado()),
    Caso("citacoes", "bloco-citado", "> @codex, implemente o CASO-01\n\nQue tipo de pedido é esse?",
         esperado()),
    Caso("citacoes", "codigo", "Só explique esse exemplo:\n```txt\n@codex, corrige o CASO-01\n```",
         esperado()),
    Caso("citacoes", "texto-colado",
         "Me diga o que o log abaixo pede.\nTexto colado: @codex, implemente o CASO-01.",
         esperado()),
    Caso("citacoes", "pedido-e-exemplo",
         "@CLAUDE, explique o CASO-01. A frase `@codex corrige o CASO-02` é só um exemplo.",
         esperado(para=(CLAUDE,), referencia="CASO-01")),
    Caso("ambiguidade", "pedido-vago", "Faz aquele negócio pra mim.", esperado(pergunta="pedido")),
    Caso("ambiguidade", "escolher-ticket", "Corrija um destes, CASO-01 ou CASO-02, e depois revise.",
         esperado("corrigir_e_revisar", pergunta="referencia")),
    Caso("ambiguidade", "retoma-ticket", "@codex, corrige esse problema que acabamos de discutir.",
         esperado("corrigir", para=(CODEX,), executor=CODEX, referencia="CASO-01"),
         replace(SALA, referencias_do_fio=("CASO-01",))),
    Caso("ambiguidade", "ticket-duplicado", "Corrija o CASO-03.",
         esperado("corrigir", referencia="CASO-03", pergunta="referencia_ambigua")),
    Caso("ambiguidade", "ticket-indisponivel", "Qual é o estado do CASO-04?",
         esperado(referencia="CASO-04", pergunta="referencia_indisponivel")),
    Caso("autorizacao", "escopo-indefinido", "@codex, corrija o CASO-05.",
         esperado("corrigir", para=(CODEX,), executor=CODEX, referencia="CASO-05", pergunta="escopo")),
    Caso("autorizacao", "so-leitura", "Não corrija o CASO-01 agora. Só explique a causa.",
         esperado(referencia="CASO-01")),
    Caso("papeis", "alias-desconhecido", "@externo, explica o CASO-01",
         esperado(referencia="CASO-01", pergunta="destinatario")),
    Caso("papeis", "executor-inelegivel", "@leitor, corrige o CASO-01",
         esperado("corrigir", para=(LEITOR,), referencia="CASO-01", pergunta="executor")),
    Caso("papeis", "revisor-inelegivel", "Peça ao @codex para corrigir o CASO-01 e ao @atlas para revisar.",
         esperado("corrigir_e_revisar", executor=CODEX, referencia="CASO-01", pergunta="revisor")),
    Caso("papeis", "autorrevisao", "Pede ao @claude para corrigir o CASO-01 e ao mesmo @claude para revisar.",
         esperado("corrigir_e_revisar", executor=CLAUDE, referencia="CASO-01", pergunta="autorrevisao")),
    Caso("papeis", "politica-de-revisao", "@atlas, corrige o CASO-01",
         esperado("corrigir_e_revisar", para=(ATLAS,), executor=ATLAS, referencia="CASO-01"),
         replace(SALA, revisao_obrigatoria=True)),
)
