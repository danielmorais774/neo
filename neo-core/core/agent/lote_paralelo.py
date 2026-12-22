"""Leituras do mesmo lote rodando juntas (docs/busca-rapida-paralela-e-suficiencia-plan.md, F2).

O laço do cérebro executava as chamadas de um lote uma depois da outra: três
`web_fetch` mandados juntos custavam a soma dos três. Aqui as leituras
consecutivas do lote são adiantadas em paralelo, e o laço continua consumindo os
resultados NA ORDEM ORIGINAL, então `seen`, assinaturas, `validation_guard`,
recibos e `result_lines` saem como antes.

O que pode rodar junto: nome em ``[cerebro] paralelo_tools`` e nenhuma classe de
atuação em ``core/authority/risk.py``. A janela é a sequência de chamadas
elegíveis a partir da que o laço está para executar e para na primeira que não
é: o que vem depois de uma atuação continua sem rodar, como hoje (a atuação
levanta e o lote acaba ali). Janela com menos de 2 chamadas não muda nada.

Chamada que o laço acabaria tratando como repetida (`seen`) não é adiantada. Se
mesmo assim o laço não usar um resultado adiantado, ele é descartado e a tarefa
cancelada em :meth:`LeiturasAdiantadas.cancelar` (só leitura: nada a desfazer).
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Container, Hashable, Iterable, Sequence

from core.authority.risk import is_actuation

#: A tool cujas chamadas simultâneas passam pela fila de buscas, além da geral:
#: rajada de busca já derrubou o ddgs (fai_20261201_rggb).
_BUSCAS = frozenset({"web_search"})


@dataclass(frozen=True)
class Execucao:
    """O resultado de uma chamada adiantada, com o relógio dela."""

    resultado: Any
    inicio: datetime
    ms: float
    #: Preenchido na última chamada consumida de um lote: (chamadas, início, ms).
    lote: tuple[int, datetime, float] | None = None


@dataclass
class _Lote:
    posicoes: set[int]
    inicio: datetime
    tamanho: int
    #: ms do início do lote até o fim da chamada mais lenta já consumida.
    ms: float = 0.0


def paralelizavel(nome: str, permitidas: Container[str]) -> bool:
    return nome in permitidas and not is_actuation(nome)


class LeiturasAdiantadas:
    """Adianta em paralelo as leituras consecutivas de um lote de chamadas."""

    def __init__(
        self,
        executor: Any,
        *,
        permitidas: Iterable[str],
        simultaneas: int,
        buscas_simultaneas: int,
    ) -> None:
        self._executor = executor
        self._permitidas = frozenset(permitidas)
        self._ligado = simultaneas > 1 and bool(self._permitidas)
        self._geral = asyncio.Semaphore(max(1, simultaneas))
        self._buscas = asyncio.Semaphore(max(1, buscas_simultaneas))
        self._tarefas: dict[int, asyncio.Task[Execucao]] = {}
        self._lote_de: dict[int, _Lote] = {}

    def adiantar(
        self,
        chamadas: Sequence[Any],
        pos: int,
        *,
        chave: Callable[[Any], Hashable],
        vistas: Container[Hashable],
        ignorar_vistas: bool = False,
    ) -> int:
        """Chamado quando o laço vai executar ``chamadas[pos]``.

        Devolve quantas chamadas entraram num lote novo (0 = nada mudou: a
        chamada já estava adiantada, não é elegível ou a janela tem só ela).
        ``vistas`` já inclui a chave de ``chamadas[pos]``.
        """
        if not self._ligado or pos in self._tarefas:
            return 0
        if not paralelizavel(getattr(chamadas[pos], "name", ""), self._permitidas):
            return 0
        escolhidas = [pos]
        chaves = {chave(chamadas[pos])}
        for j in range(pos + 1, len(chamadas)):
            tc = chamadas[j]
            if not paralelizavel(getattr(tc, "name", ""), self._permitidas):
                break
            k = chave(tc)
            if k in chaves or (k in vistas and not ignorar_vistas):
                # O laço vai responder "repetida" sem rodar: não adianta, e a
                # janela segue (a repetida não executa nada).
                continue
            chaves.add(k)
            escolhidas.append(j)
        if len(escolhidas) < 2:
            return 0
        lote = _Lote(set(escolhidas), datetime.now(timezone.utc), len(escolhidas))
        for j in escolhidas:
            tarefa = asyncio.create_task(self._rodar(chamadas[j]))
            # Resultado descartado sem await não vira "exception was never retrieved".
            tarefa.add_done_callback(lambda t: t.cancelled() or t.exception())
            self._tarefas[j] = tarefa
            self._lote_de[j] = lote
        return len(escolhidas)

    def adiantada(self, pos: int) -> bool:
        return pos in self._tarefas

    async def resultado(self, pos: int) -> Execucao | None:
        """O resultado adiantado de ``pos`` (espera se ainda roda), ou None."""
        tarefa = self._tarefas.pop(pos, None)
        if tarefa is None:
            return None
        execucao = await tarefa
        lote = self._lote_de.pop(pos)
        lote.posicoes.discard(pos)
        desde_o_lote = (execucao.inicio - lote.inicio).total_seconds() * 1000
        lote.ms = max(lote.ms, desde_o_lote + execucao.ms)
        if lote.posicoes:
            return execucao
        return Execucao(
            execucao.resultado, execucao.inicio, execucao.ms,
            lote=(lote.tamanho, lote.inicio, lote.ms),
        )

    def cancelar(self) -> None:
        """Fim do lote no laço: o que foi adiantado e não consumido não serve mais."""
        for tarefa in self._tarefas.values():
            tarefa.cancel()
        self._tarefas.clear()
        self._lote_de.clear()

    close = cancelar  # para `contextlib.closing` no laço

    async def _rodar(self, tc: Any) -> Execucao:
        if getattr(tc, "name", "") in _BUSCAS:
            async with self._buscas, self._geral:
                return await self._medir(tc)
        async with self._geral:
            return await self._medir(tc)

    async def _medir(self, tc: Any) -> Execucao:
        inicio = datetime.now(timezone.utc)
        t0 = time.monotonic()
        resultado = await self._executor.execute_tool_call(tc)
        return Execucao(resultado, inicio, (time.monotonic() - t0) * 1000)
