"""O que cada passo do pedido mostra no prompt da retomada.

docs/cobertura-do-conjunto-plan.md §4.2. A retomada depois de uma ida ao Mac remonta o
prompt a partir dos passos do pedido (`_render_actuation_steps`), e só uma janela deles
mostra a saída. "Lido" é o que chegou a esse prompt, não o que rodou: por isso o render
e o livro do conjunto usam as mesmas regras, daqui.

Regras de sempre:

- Passos do Mac: só os ``PASSOS_COM_SAIDA`` mais recentes mostram a saída. O último
  recebe o teto cheio, os anteriores um lembrete curto, e a última leitura de cada
  caminho pelo ``read_user_file`` fica inteira.
- Passos do servidor: uma entrada por chamada distinta (vale a última), as
  ``maximo`` mais recentes, com ``chars`` cada.

Num pedido sobre um conjunto, ``manter`` traz a última leitura de cada item: ela mostra
a saída mesmo fora da janela, até ``prompt_chars`` no total, da mais recente para a mais
antiga. Sem isso, lendo um arquivo por ida, o 7º empurrava o 1º para fora do prompt.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

#: Passos do Mac que mostram a saída na retomada.
PASSOS_COM_SAIDA = 6
#: Último passo: o dado fresco que motivou a retomada.
LINHAS_ULTIMO, CHARS_ULTIMO = 200, 12000
#: Passos anteriores ao último, dentro da janela: lembrete de "já rodei isso".
LINHAS_ANTERIOR, CHARS_ANTERIOR = 40, 2000
#: Arquivo lido do disco do usuário (read_user_file) e leitura de item do conjunto:
#: inteiro. Igual ao READ_MAX_CHARS do desktop.
LINHAS_ARQUIVO, CHARS_ARQUIVO = 1200, 40000
#: Linhas mostradas de um passo do servidor.
LINHAS_SERVIDOR = 200

#: `kind` do passo que é tool do SERVIDOR (ver `_server_step` no ai_service).
PASSO_SERVIDOR = "servidor"


@dataclass(frozen=True)
class Orcamento:
    linhas: int
    chars: int

    def cabe(self, saida: str) -> bool:
        """A saída aparece inteira com este orçamento?"""
        return len(saida) <= self.chars and saida.count("\n") + 1 <= self.linhas


def do_servidor(passo: Mapping[str, Any] | None) -> bool:
    return (passo or {}).get("kind") == PASSO_SERVIDOR


def chave_da_chamada(comando: Any) -> str:
    return " ".join(str(comando or "").split()).casefold()


def reservar(
    passos: list[Mapping[str, Any]], leituras: Iterable[int], prompt_chars: int
) -> dict[int, int]:
    """Índice → caracteres reservados para a última leitura de cada item, até ``prompt_chars``.

    Da leitura mais recente para a mais antiga. A que não cabe inteira no que sobrou
    fica fora (o livro a marca ``nao_coube``); a mais curta que vem depois ainda pode
    caber.
    """
    reservado: dict[int, int] = {}
    sobra = max(0, int(prompt_chars or 0))
    for indice in sorted(set(leituras), reverse=True):
        if not 0 <= indice < len(passos):
            continue
        tamanho = min(len(str(passos[indice].get("output") or "")), CHARS_ARQUIVO)
        if tamanho <= sobra:
            reservado[indice] = max(tamanho, 1)
            sobra -= tamanho
    return reservado


def janela(
    passos: list[Mapping[str, Any]],
    *,
    manter: Mapping[int, int] | None = None,
    servidor_maximo: int = 8,
    servidor_chars: int = 4000,
) -> dict[int, Orcamento]:
    """Índice em ``passos`` → orçamento de cada passo que mostra a saída na retomada.

    Índice ausente: o passo aparece só na linha do índice (Mac) ou some (servidor).
    ``manter`` vem de `reservar`: esses passos mostram a saída inteira onde estiverem.
    """
    manter = dict(manter or {})
    orcamentos: dict[int, Orcamento] = {}

    cliente = [i for i, p in enumerate(passos) if not do_servidor(p)]
    recentes = cliente[max(0, len(cliente) - PASSOS_COM_SAIDA):]
    ultima_leitura: dict[Any, int] = {}
    for i in recentes:
        if passos[i].get("kind") == "file_read":
            ultima_leitura[passos[i].get("path")] = i
    for i in recentes:
        passo = passos[i]
        if passo.get("kind") == "file_read" and ultima_leitura.get(passo.get("path")) == i:
            orcamentos[i] = Orcamento(LINHAS_ARQUIVO, CHARS_ARQUIVO)
        elif i == cliente[-1]:
            orcamentos[i] = Orcamento(LINHAS_ULTIMO, CHARS_ULTIMO)
        else:
            orcamentos[i] = Orcamento(LINHAS_ANTERIOR, CHARS_ANTERIOR)

    if servidor_maximo > 0:
        ultimos: dict[str, int] = {}
        for i, passo in enumerate(passos):
            if do_servidor(passo):
                chave = chave_da_chamada(passo.get("command"))
                ultimos.pop(chave, None)  # reinsere no fim: vale a última chamada
                ultimos[chave] = i
        for i in list(ultimos.values())[-servidor_maximo:]:
            orcamentos[i] = Orcamento(LINHAS_SERVIDOR, servidor_chars)

    for i, chars in manter.items():
        if 0 <= i < len(passos):
            atual = orcamentos.get(i)
            orcamentos[i] = Orcamento(
                max(LINHAS_ARQUIVO, atual.linhas if atual else 0),
                max(min(chars, CHARS_ARQUIVO), atual.chars if atual else 0),
            )
    return orcamentos
