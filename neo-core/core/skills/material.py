"""Material do turno: o que o pedido TRAZ vence a palavra-chave de skill que lê dado dele.

docs/material-do-turno-e-tabelas-plan.md §3.

O defeito (session-8dd37b6c): "quanto foi gastos em cada hora e no total" com um CSV
anexado. "gastos" é palavra-chave da `financas`; o código carregou a skill, mandou
"chame a tool AGORA" e obrigou uma tool na 1ª rodada. O modelo chamou `fin_statement`
e `fin_insights`, e a resposta terminou com o extrato do cartão dele. O classificador
tinha acertado ("pergunta sobre o CSV anexado"); quem errou foi o código, que olhava
só as palavras.

A mesma classe no corpus de produção (464 ativações por palavra-chave, 28/11): e-mail
colado com "Prezado cliente" carregou `clientes` e o turno chamou `pks_reveal` duas
vezes para "me explica o que esse email quer".

Regra, toda decidida aqui em código:

- **material** = anexo nesta mensagem, ou texto colado acima do limiar da colagem
  (``neo_paste_taint_min_chars``). Vale também pelas ``[skills] material_turnos``
  mensagens seguintes da conversa (o "e só da minimax?" depois do CSV);
- **skill que lê dado dele** = alguma tool dela é ``leitura_privada`` na tabela do
  portão (``core/authority/risk.py``): `financas`, `clientes`, `produtos`,
  `postgres-neo`, `contato`. É a que responderia com o banco DELE no lugar do
  material, e é o que vazou. Skill que só calcula, busca fora ou age sem ler dado
  dele (`nota-fiscal`, `compras`, `playlists`) serve justamente para processar o
  material e segue carregando. O critério é só leitura privada de propósito:
  `browser_task` é atuação e deixaria a `compras` de fora do "quanto custa isso?"
  com a foto do produto;
- com material, a palavra-chave (ou a skill grudada da sessão) de uma skill que
  lê dado dele **cede**: não carrega o corpo, não obriga tool, não gruda. A skill
  continua no catálogo; o modelo pode abri-la com `skill_read` quando o pedido for
  mesmo gravar ou consultar o dado dele, e a guarda anti-mentira continua armada
  com as tools dela.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

from core.authority.risk import is_private_read


@dataclass(frozen=True)
class Material:
    """O que esta mensagem (ou uma recente da conversa) trouxe como objeto do pedido."""

    #: ``anexo`` | ``colagem``
    origem: str
    #: Veio de uma mensagem anterior da conversa, não desta.
    herdado: bool = False

    def descricao(self) -> str:
        if self.origem == "anexo":
            return "o anexo de há pouco nesta conversa" if self.herdado else "o anexo desta mensagem"
        return (
            "o texto colado há pouco nesta conversa" if self.herdado else "o texto colado nesta mensagem"
        )


def material_desta_mensagem(*, anexos: int, colados: int, limiar_colagem: int) -> Material | None:
    """Material trazido NESTA mensagem. Anexo vence colagem (é o mais concreto)."""
    if anexos > 0:
        return Material("anexo")
    if limiar_colagem > 0 and colados >= limiar_colagem:
        return Material("colagem")
    return None


def le_dado_do_usuario(tool_names: Iterable[str]) -> bool:
    """Alguma tool lê dado privado dele (``leitura_privada`` na tabela do portão)?"""
    return any(is_private_read(t) for t in tool_names or ())


def palavra_cede(tool_names: Iterable[str], material: Material | None) -> bool:
    return material is not None and le_dado_do_usuario(tool_names)


# ── estado na sessão (extra_metadata["material"]) ───────────────────────────────


def estado_novo(material: Material, turnos: int) -> dict[str, Any] | None:
    """O que gravar na sessão depois de uma mensagem com material."""
    if turnos <= 0:
        return None
    return {"origem": material.origem, "turns_left": int(turnos)}


def herdado_da_sessao(raw: Any) -> Material | None:
    """Material de uma mensagem anterior que ainda vale para esta."""
    if not isinstance(raw, dict):
        return None
    origem = raw.get("origem")
    try:
        restam = int(raw.get("turns_left") or 0)
    except (TypeError, ValueError):
        return None
    if origem not in ("anexo", "colagem") or restam <= 0:
        return None
    return Material(str(origem), herdado=True)


def consumido(raw: Any) -> dict[str, Any] | None:
    """O estado depois de gastar uma mensagem sem material novo (None = acabou)."""
    if not isinstance(raw, dict):
        return None
    try:
        restam = int(raw.get("turns_left") or 0) - 1
    except (TypeError, ValueError):
        return None
    return {**raw, "turns_left": restam} if restam > 0 else None
