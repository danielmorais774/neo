"""O gerente: garante que todo item do livro chegue a um estado terminal.

Não conhece imagem, áudio nem site: quem sabe buscar é o adaptador. As regras daqui:

- **Escada por item.** Se a fonte 1 não serve, só aquele item desce para a fonte 2.
- **Falha não é ausência.** Só vira ``nao_encontrado`` o item que todas as fontes
  responderam sem ter. Se alguma caiu ou estourou, é ``falhou``, e vale tentar de novo.
- **Fonte que pediu para esperar (429) é pausada para o lote inteiro** e retomada. Descer a
  escada trocaria a melhor prova pela pior só por pressa. Esgotadas as pausas, ela sai.
- **Um item não derruba outro**, e o mesmo arquivo não serve a dois itens.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Protocol

from core.lote.livro import ENTREGUE, FALHOU, NAO_ENCONTRADO, ItemLote, Lote

logger = logging.getLogger(__name__)

#: Vezes que a mesma fonte pode devolver um arquivo já usado por outro item da corrida.
_REPETIDOS_MAX = 3


class NaoAchou(Exception):
    """A fonte respondeu e não tem (ou não prova que é o item). Desce a escada.

    ``detalhe`` completa o motivo para o usuário (as coisas que têm aquele nome).
    """

    def __init__(self, motivo: str = "", detalhe: str = "") -> None:
        super().__init__(motivo)
        self.detalhe = detalhe


class Transitorio(Exception):
    """Tempo, conexão ou 5xx: vale tentar a mesma fonte de novo."""


class Pausa(Exception):
    """A fonte pediu para esperar ``segundos``: o lote inteiro espera por ela."""

    def __init__(self, motivo: str, segundos: float) -> None:
        super().__init__(motivo)
        self.segundos = segundos


class FonteFora(Exception):
    """A fonte recusou por cota ou está fora: ninguém mais a chama neste lote."""


@dataclass(frozen=True)
class Achado:
    #: Identidade do conteúdo. Dois itens com a mesma chave são o mesmo arquivo.
    chave: str
    #: Só é chamado depois de a chave ser reservada para este item.
    guardar: Callable[[], Awaitable[dict[str, Any]]]


class Adaptador(Protocol):
    fontes: tuple[str, ...]

    def limite(self, fonte: str) -> int:
        """Quantas chamadas simultâneas a fonte aguenta."""

    async def preparar(self, nomes: list[str]) -> None:
        """Trabalho que rende mais por grupo (resolver a lista de uma vez). Pode levantar ``Pausa``."""

    async def tentar(self, fonte: str, nome: str, usadas: frozenset[str]) -> Achado:
        """Acha o item na fonte, ou levanta ``NaoAchou``, ``Transitorio``, ``Pausa`` ou ``FonteFora``."""

    def retomar(self, fonte: str) -> None:
        """A pausa da fonte acabou: esquecer o bloqueio dela."""


async def executar(
    lote: Lote, adaptador: Adaptador, cfg: Any, *,
    ao_terminar: Callable[[ItemLote], Awaitable[None]], prazo_s: float,
) -> None:
    """Roda os itens pendentes de ``lote`` até o último ser terminal ou o prazo acabar."""
    geral = asyncio.Semaphore(cfg.concorrencia)
    por_fonte = {f: asyncio.Semaphore(max(1, adaptador.limite(f))) for f in adaptador.fontes}
    fora: dict[str, str] = {}
    relogio = asyncio.get_running_loop().time
    livre_em: dict[str, float] = {}
    pausas: dict[str, int] = {}

    async def esperar_a_pausa(fonte: str) -> None:
        esperou = False
        while (resta := livre_em.get(fonte, 0.0) - relogio()) > 0:
            esperou = True
            await asyncio.sleep(resta)
        if esperou:
            adaptador.retomar(fonte)

    usadas: set[str] = {
        str((i.resultado or {}).get("chave")) for i in lote.com(ENTREGUE) if (i.resultado or {}).get("chave")
    }

    async def na_fonte(item: ItemLote, fonte: str) -> tuple[bool | None, str]:
        """(True, "") = entregue; (False, motivo) = a fonte não tem; (None, motivo) = não deu para saber."""
        estouros = repetidos = 0
        while True:
            await esperar_a_pausa(fonte)
            if fonte in fora:
                item.anotar(fonte, fora[fonte])
                return None, fora[fonte]
            try:
                # A vez na fonte vem antes da vez geral: esperar por uma fonte lenta
                # não pode segurar o lugar de um item que usaria outra.
                async with por_fonte[fonte], geral:
                    if fonte in fora or livre_em.get(fonte, 0.0) > relogio():
                        continue  # mudou enquanto este item esperava a vez
                    achado = await asyncio.wait_for(
                        adaptador.tentar(fonte, item.nome, frozenset(usadas)), timeout=cfg.tentativa_s
                    )
                if achado.chave in usadas:
                    # Outro item reservou o mesmo arquivo enquanto este baixava.
                    repetidos += 1
                    if repetidos >= _REPETIDOS_MAX:
                        item.anotar(fonte, "arquivo_repetido")
                        return False, "arquivo_repetido"
                    continue
                usadas.add(achado.chave)
                try:
                    item.resultado = {**await achado.guardar(), "chave": achado.chave}
                except BaseException:
                    usadas.discard(achado.chave)
                    raise
                item.anotar(fonte, "ok")
                return True, ""
            except NaoAchou as exc:
                item.detalhe = exc.detalhe or item.detalhe
                item.anotar(fonte, str(exc) or "nao_achou")
                return False, str(exc) or "nao_achou"
            except Pausa as exc:
                if livre_em.get(fonte, 0.0) > relogio():
                    continue  # outro item já pausou a fonte pelo mesmo 429
                pausas[fonte] = pausas.get(fonte, 0) + 1
                if pausas[fonte] > cfg.pausas_max:
                    fora[fonte] = str(exc)
                else:
                    livre_em[fonte] = relogio() + min(exc.segundos, cfg.pausa_max_s)
                    logger.info("[lote] fonte %s pausada por %.0fs: %s", fonte, min(exc.segundos, cfg.pausa_max_s), exc)
            except FonteFora as exc:
                fora[fonte] = str(exc) or "fonte_fora"
                logger.info("[lote] fonte %s fora do lote: %s", fonte, fora[fonte])
            except (Transitorio, TimeoutError, asyncio.TimeoutError) as exc:
                motivo = str(exc) or "tempo_esgotado"
                item.anotar(fonte, motivo)
                estouros += 1
                if estouros > cfg.tentativas_transitorias:
                    return None, motivo
                await asyncio.sleep(cfg.espera_s * estouros)
            except Exception:  # noqa: BLE001 — o defeito de um item não é o dos outros
                logger.exception("[lote] %s quebrou em '%s'", fonte, item.nome)
                item.anotar(fonte, "erro_interno")
                return None, "erro_interno"

    async def terminar(item: ItemLote) -> None:
        try:
            await ao_terminar(item)
        except Exception:  # noqa: BLE001 — sem gravar, o item continua entregue na memória
            logger.exception("[lote] '%s' terminou e não foi gravado", item.nome)

    async def rodar(item: ItemLote) -> None:
        ausente, incerto = "sem_fonte", ""
        for fonte in adaptador.fontes:
            achou, motivo = await na_fonte(item, fonte)
            if achou:
                item.estado, item.motivo = ENTREGUE, ""
                break
            if achou is None:
                incerto = motivo
            else:
                ausente = motivo
        else:
            # Uma fonte que não respondeu basta para não afirmar que "não existe".
            item.estado, item.motivo = (FALHOU, incerto) if incerto else (NAO_ENCONTRADO, ausente)
        await terminar(item)

    pendentes = [i for i in lote.itens if not i.terminal]
    tarefas: set[asyncio.Task] = set()

    async def produzir() -> None:
        # Um grupo é preparado enquanto os itens do anterior já baixam.
        for inicio in range(0, len(pendentes), cfg.grupo):
            grupo = pendentes[inicio:inicio + cfg.grupo]
            for _ in range(cfg.pausas_max + 1):
                try:
                    await adaptador.preparar([i.nome for i in grupo])
                except Pausa as exc:
                    await asyncio.sleep(min(exc.segundos, cfg.pausa_max_s))
                    continue
                except Exception:  # noqa: BLE001 — sem o preparo, a escada segue item a item
                    logger.exception("[lote] preparo do grupo falhou")
                break
            tarefas.update(asyncio.create_task(rodar(i)) for i in grupo)
        while abertas := [t for t in tarefas if not t.done()]:
            await asyncio.wait(abertas)

    produtor = asyncio.create_task(produzir())
    try:
        await asyncio.wait({produtor}, timeout=prazo_s)
        estourou = not produtor.done()
        if not estourou:
            produtor.result()
    finally:
        # Também no cancelamento: nenhuma busca continua sem dono.
        for tarefa in (produtor, *tarefas):
            tarefa.cancel()
        await asyncio.gather(produtor, *tarefas, return_exceptions=True)
    if estourou:
        for item in pendentes:
            if not item.terminal:
                item.estado, item.motivo = FALHOU, "prazo"
                await terminar(item)
