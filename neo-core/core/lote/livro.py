"""O livro de um lote: um registro por item, do pedido ao desfecho. Dado puro, sem rede."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass, field
from typing import Any

PENDENTE, ENTREGUE, NAO_ENCONTRADO, FALHOU = "pendente", "entregue", "nao_encontrado", "falhou"
TERMINAIS = frozenset({ENTREGUE, NAO_ENCONTRADO, FALHOU})


def dobrar(texto: str) -> str:
    """Sem acento, caixa nem pontuação: "Shih-tzu" e "shih tzu" são o mesmo item."""
    cru = unicodedata.normalize("NFKD", str(texto or "").casefold())
    return " ".join(re.sub(r"[^\w]+", " ", "".join(c for c in cru if not unicodedata.combining(c))).split())


@dataclass
class ItemLote:
    nome: str
    estado: str = PENDENTE
    #: Código do motivo quando não foi entregue (texto em ``recibo.MOTIVOS``).
    motivo: str = ""
    detalhe: str = ""
    #: ``[{"fonte", "motivo"}]``: o que foi tentado, na ordem.
    tentativas: list[dict[str, str]] = field(default_factory=list)
    resultado: dict[str, Any] | None = None
    #: Já apareceu para o usuário (o turno entregou antes de o lote acabar).
    mostrado: bool = False

    @property
    def terminal(self) -> bool:
        return self.estado in TERMINAIS

    def anotar(self, fonte: str, motivo: str) -> None:
        self.tentativas.append({"fonte": fonte, "motivo": str(motivo)[:120]})


@dataclass
class Lote:
    tipo: str
    itens: list[ItemLote]
    #: O que os itens são ("raça de cachorro") e o mesmo em inglês ("dog breed").
    contexto: str = ""
    contexto_en: str = ""
    uso: str = "qualquer"
    #: O que mostrar de cada item: ``foto``, ``bandeira``, ``brasao`` ou ``logo``.
    midia: str = "foto"

    @classmethod
    def de_nomes(cls, tipo: str, nomes: list[str], **campos: Any) -> "Lote":
        """Um item por nome, na ordem, sem repetir ("Poodle" e "poodle" são um só)."""
        unicos: dict[str, ItemLote] = {}
        for nome in nomes:
            limpo = " ".join(str(nome or "").split())[:120]
            if dobrar(limpo):
                unicos.setdefault(dobrar(limpo), ItemLote(limpo))
        return cls(tipo=tipo, itens=list(unicos.values()), **campos)

    def com(self, estado: str) -> list[ItemLote]:
        return [i for i in self.itens if i.estado == estado]

    @property
    def faltantes(self) -> list[ItemLote]:
        """Terminou sem entrega. O que ainda roda não é falta."""
        return [i for i in self.itens if i.estado in (NAO_ENCONTRADO, FALHOU)]

    @property
    def terminado(self) -> bool:
        return all(i.terminal for i in self.itens)

    def to_json(self) -> dict[str, Any]:
        return {"v": 1, **asdict(self)}

    @classmethod
    def de_json(cls, dado: dict[str, Any]) -> "Lote":
        campos = {k: v for k, v in dict(dado).items() if k in ("tipo", "contexto", "contexto_en", "uso", "midia")}
        return cls(itens=[ItemLote(**i) for i in dado["itens"]], **campos)
