"""G3 — os estados de um chamado: uma máquina em CÓDIGO, não no modelo.

O modelo classifica e escreve; quem decide o próximo passo, quantas voltas de
revisão já houve e quando perguntar ao Daniel é esta tabela
([[feedback-decisao-em-codigo-nao-no-llm]]). O diagrama é o do §4.1 do
docs/demo-suporte-ponta-a-ponta.md.

Hoje o runner só anda de ``recebido`` até a triagem (G2). Os estados de depois
(issue, coder, revisor, preview, merge, produção) já estão na tabela para que G5
a G11 só acrescentem quem DISPARA cada evento, e a regra do teto de voltas já
valha desde o primeiro dia.
"""

from __future__ import annotations

from dataclasses import dataclass

RECEBIDO = "recebido"
TRIANDO = "triando"
TRIAGEM_FALHOU = "triagem_falhou"
FICHA_PRONTA = "ficha_pronta"          # bug: espera a decisão do Daniel de abrir a correção
RESPOSTA_PRONTA = "resposta_pronta"    # não é bug / falta informação: espera o envio ao suporte
SUSPEITO = "suspeito"                  # avisou o Daniel; nenhum agente
DESCARTADO = "descartado"              # não é chamado (fora do escopo): sem ficha, sem aviso
ISSUE_ABERTA = "issue_aberta"
CODANDO = "codando"
PR_ABERTO = "pr_aberto"
REVISANDO = "revisando"
AJUSTANDO = "ajustando"
VERIFICANDO_PREVIEW = "verificando_preview"
AGUARDANDO_MERGE = "aguardando_merge"
VERIFICANDO_PRODUCAO = "verificando_producao"
AGUARDANDO_DANIEL = "aguardando_daniel"  # estourou o teto de voltas: pergunta
RESOLVIDO = "resolvido"
ENCERRADO = "encerrado"

TERMINAIS = frozenset({RESOLVIDO, ENCERRADO, DESCARTADO})

#: (estado, evento) → estado. Evento fora da tabela é erro, nunca "ignora".
_TABELA: dict[tuple[str, str], str] = {
    (RECEBIDO, "iniciar_triagem"): TRIANDO,
    (TRIANDO, "triada_bug"): FICHA_PRONTA,
    (TRIANDO, "triada_nao_e_bug"): RESPOSTA_PRONTA,
    (TRIANDO, "triada_falta_informacao"): RESPOSTA_PRONTA,
    (TRIANDO, "triada_suspeito"): SUSPEITO,
    (TRIANDO, "triada_fora_do_escopo"): DESCARTADO,
    (TRIANDO, "triagem_falhou"): TRIAGEM_FALHOU,
    (TRIAGEM_FALHOU, "refazer"): TRIANDO,
    (FICHA_PRONTA, "daniel_abriu"): ISSUE_ABERTA,
    (FICHA_PRONTA, "daniel_encerrou"): ENCERRADO,
    (RESPOSTA_PRONTA, "resposta_enviada"): ENCERRADO,
    (RESPOSTA_PRONTA, "daniel_encerrou"): ENCERRADO,
    (SUSPEITO, "daniel_encerrou"): ENCERRADO,
    (ISSUE_ABERTA, "coder_iniciou"): CODANDO,
    (CODANDO, "pr_aberto"): PR_ABERTO,
    (CODANDO, "coder_falhou"): FICHA_PRONTA,
    (PR_ABERTO, "revisor_iniciou"): REVISANDO,
    # G11 sem G7–G10: o Daniel dá a correção por publicada e o chamado fecha.
    (PR_ABERTO, "correcao_confirmada"): RESOLVIDO,
    # G10: o PR foi fechado sem merge; o Daniel decide de novo.
    (PR_ABERTO, "pr_fechado_sem_merge"): FICHA_PRONTA,
    (AGUARDANDO_MERGE, "correcao_confirmada"): RESOLVIDO,
    (REVISANDO, "revisor_aprovou"): VERIFICANDO_PREVIEW,
    # G7: o revisor não aprovou de verdade (fora do ar, conferência sem medir, diff cortado)
    # ou nem terminou: o Daniel decide, e o coder nunca é mandado "ajustar" por falha nossa.
    (REVISANDO, "revisao_inconclusiva"): AGUARDANDO_DANIEL,
    (REVISANDO, "revisor_falhou"): AGUARDANDO_DANIEL,
    (AJUSTANDO, "coder_ajustou"): REVISANDO,
    (AJUSTANDO, "coder_falhou"): AGUARDANDO_DANIEL,
    # O revisor pediu ajustes mas o pedido não chegou ao coder (sem sessão, Mac fora, job sumiu).
    (AJUSTANDO, "ajuste_nao_enviado"): AGUARDANDO_DANIEL,
    (VERIFICANDO_PREVIEW, "preview_ok"): AGUARDANDO_MERGE,
    # PROVISÓRIO até o G9 (preview no navegador): sem verificador de preview, o revisor
    # aprovado vai direto a aguardar o merge do Daniel.
    (VERIFICANDO_PREVIEW, "sem_preview"): AGUARDANDO_MERGE,
    (AGUARDANDO_MERGE, "merge_visto"): VERIFICANDO_PRODUCAO,
    (AGUARDANDO_MERGE, "daniel_encerrou"): ENCERRADO,
    (VERIFICANDO_PRODUCAO, "producao_ok"): RESOLVIDO,
    (VERIFICANDO_PRODUCAO, "producao_falhou"): FICHA_PRONTA,
    # O Daniel mergeou/confirmou, ou o PR fechou, com a revisão ainda andando.
    **{(est, "correcao_confirmada"): RESOLVIDO for est in (REVISANDO, AJUSTANDO, AGUARDANDO_DANIEL, VERIFICANDO_PREVIEW)},
    **{(est, "pr_fechado_sem_merge"): FICHA_PRONTA for est in (REVISANDO, AJUSTANDO, AGUARDANDO_DANIEL, VERIFICANDO_PREVIEW, AGUARDANDO_MERGE)},
    # O Daniel pediu para revisar de novo (a revisão anterior falhou ou ele quer outra opinião).
    # Não conta volta: ninguém mudou o código.
    **{(est, "daniel_pediu_revisao"): REVISANDO for est in (PR_ABERTO, AJUSTANDO, AGUARDANDO_DANIEL, AGUARDANDO_MERGE)},
    (AGUARDANDO_DANIEL, "daniel_mandou_ajustar"): AJUSTANDO,
    (AGUARDANDO_DANIEL, "daniel_encerrou"): ENCERRADO,
}

#: Eventos que PEDEM um ajuste (revisor ou preview pediram mudança). Passam pelo teto.
_PEDEM_AJUSTE = frozenset({(REVISANDO, "revisor_pediu_ajuste"), (VERIFICANDO_PREVIEW, "preview_falhou")})
#: O evento que CONTA a volta: o coder de fato ajustou. Pedido que não chegou ao coder,
#: ou que ele não conseguiu cumprir, não gasta volta (ensaio do F5, 21/11: um C8 falso e
#: um ajuste travado em `git pull` gastaram as duas voltas antes do teste de verdade).
_CONTA_VOLTA = frozenset({(AJUSTANDO, "coder_ajustou")})


class TransicaoInvalida(ValueError):
    """O evento não existe a partir deste estado."""


@dataclass(frozen=True)
class Passo:
    estado: str
    voltas: int
    #: True quando o estado novo é uma pergunta ao Daniel (teto de voltas).
    pergunta: bool = False


def avancar(estado: str, evento: str, *, voltas: int = 0, max_voltas: int = 2) -> Passo:
    """O estado seguinte, as voltas já gastas e se agora é a vez de perguntar."""
    if (estado, evento) in _PEDEM_AJUSTE:
        if voltas >= max_voltas:
            return Passo(AGUARDANDO_DANIEL, voltas, pergunta=True)
        return Passo(AJUSTANDO, voltas)
    novo = _TABELA.get((estado, evento))
    if novo is None:
        raise TransicaoInvalida(f"o evento '{evento}' não vale no estado '{estado}'")
    if (estado, evento) in _CONTA_VOLTA:
        voltas += 1
    return Passo(novo, voltas, pergunta=novo == AGUARDANDO_DANIEL)


def evento_da_triagem(classe: str) -> str:
    """O evento que a classe da ficha dispara (``bug`` → ``triada_bug``)."""
    evento = f"triada_{classe}"
    if (TRIANDO, evento) not in _TABELA:
        raise TransicaoInvalida(f"classe de triagem desconhecida: '{classe}'")
    return evento


def terminal(estado: str) -> bool:
    return estado in TERMINAIS
