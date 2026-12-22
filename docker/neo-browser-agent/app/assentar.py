"""Espera e recusa de término, sem ler palavras da página nem chamar modelo.

Os hashes e URLs são efêmeros. Só contagens, durações e decisões saem no diário.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any


ACOES = frozenset({"navigate", "go_back", "click", "input", "send_keys", "switch", "close",
                   "select_dropdown", "upload_file", "search", "evaluate"})

AMOSTRA_JS = r"""(() => {
 const text = (document.body?.innerText || '').slice(0, 300000);
 const hash = s => { let h=2166136261; for(let i=0;i<s.length;i++) h=Math.imul(h^s.charCodeAt(i),16777619); return h>>>0; };
 return {url: location.href, linhas: text.split('\n').map(s=>s.trim()).filter(Boolean).slice(0,4000).map(hash)};
})()"""


@dataclass(frozen=True)
class Config:
    espera_modo: str = "off"
    assentar_max_s: float = 8.0
    assentar_estavel_s: float = 1.5
    done_idade_min_s: float = 12.0
    done_recusas_max: int = 2
    reserva_final_s: float = 30.0


class Comparador:
    def __init__(self):
        self.url = None
        self.anterior = None
        self.volateis: set[int] = set()
        self.trocas: dict[int, int] = {}
        self.posicoes_volateis: set[int] = set()
        self.hashes_por_posicao: dict[int, set[int]] = {}

    def comparar(self, a: dict, b: dict) -> tuple[bool, int]:
        if a["url"] != b["url"]:
            return True, len(set(a["linhas"]) ^ set(b["linhas"]))
        diferenca = (set(a["linhas"]) ^ set(b["linhas"])) - self.volateis
        return bool(diferenca), len(diferenca)

    def observar(self, amostra: dict) -> tuple[bool, int]:
        if self.url != amostra["url"]:
            mudou = self.url is not None
            self.url = amostra["url"]
            self.anterior = amostra
            self.volateis.clear()
            self.trocas.clear()
            self.posicoes_volateis.clear()
            self.hashes_por_posicao.clear()
            return mudou, len(amostra["linhas"]) if mudou else 0
        a = self.anterior
        if a is not None and len(a["linhas"]) == len(amostra["linhas"]):
            for i, (velho, novo) in enumerate(zip(a["linhas"], amostra["linhas"])):
                if velho != novo:
                    self.hashes_por_posicao.setdefault(i, set()).update((velho, novo))
                    self.trocas[i] = self.trocas.get(i, 0) + 1
                    if self.trocas[i] >= 3:
                        self.posicoes_volateis.add(i)
                    if i in self.posicoes_volateis:
                        self.volateis.update(self.hashes_por_posicao[i])
        elif a is not None:
            self.trocas.clear()
            self.posicoes_volateis.clear()
        mudou, n = self.comparar(a, amostra) if a else (False, 0)
        self.anterior = amostra
        return mudou, n


def decidir_encerramento(*, idade_s, mudou, linhas_novas, modo, recusas,
                         passos_restantes, tempo_restante_s, cfg):
    if modo == "off":
        return "aceitar", "desligado"
    if idade_s is None or idade_s >= cfg.done_idade_min_s:
        return "aceitar", "pagina_antiga"
    if not mudou:
        return "aceitar", "sem_mudanca"
    if modo == "medir":
        return "teria_recusado", "pagina_mudou"
    if recusas >= cfg.done_recusas_max:
        return "aceitar", "limite_de_recusas"
    if passos_restantes < 2:
        return "aceitar", "sem_passos"
    if tempo_restante_s <= cfg.reserva_final_s:
        return "aceitar", "reserva_final"
    return "recusar", "pagina_mudou"


async def amostrar(agent):
    try:
        async def ler():
            sessao = await agent.browser_session.get_or_create_cdp_session(focus=True)
            resposta = await sessao.cdp_client.send.Runtime.evaluate(
                params={"expression": AMOSTRA_JS, "returnByValue": True}, session_id=sessao.session_id,
            )
            valor = resposta.get("result", {}).get("value")
            if not isinstance(valor, dict) or not isinstance(valor.get("url"), str) or not isinstance(valor.get("linhas"), list):
                return None
            return {"url": valor["url"], "linhas": [int(x) for x in valor["linhas"][:4000]]}
        return await asyncio.wait_for(ler(), timeout=2)
    except Exception:
        return None


class Controle:
    def __init__(self, cfg: Config, *, prazo: float, max_steps: int, sample=amostrar,
                 clock=time.monotonic, sleep=asyncio.sleep):
        self.cfg, self.prazo, self.max_steps = cfg, prazo, max_steps
        self.sample, self.clock, self.sleep = sample, clock, sleep
        self.comparador = Comparador()
        self.ultima_acao = None
        self.leitura = None
        self.esperar = False
        self.recusas = 0
        self.esperas: list[dict] = []
        self.encerramentos: list[dict] = []
        self.tetos_url = None
        self.tetos_seguidos = 0

    def interrompido(self, agent):
        estado = getattr(agent, "state", None)
        return bool(getattr(estado, "stopped", False) or getattr(estado, "paused", False))

    def restante(self):
        return self.prazo - self.clock()

    async def ler(self, agent, *, limite=None):
        # Nunca gastar os últimos segundos do prazo numa leitura CDP.
        if self.interrompido(agent) or self.restante() <= self.cfg.reserva_final_s + 2:
            return None
        timeout = min(2, self.restante()-self.cfg.reserva_final_s)
        if limite is not None:
            timeout = min(timeout, limite-self.clock())
        if timeout <= 0:
            return None
        try:
            return await asyncio.wait_for(self.sample(agent), timeout=timeout)
        except Exception:
            return None

    async def inicio(self, agent):
        if self.cfg.espera_modo == "off":
            return
        inicio = self.clock()
        atual = await self.ler(agent)
        assentou, mudancas = "nao_sei", 0
        limite = self.cfg.assentar_max_s
        if atual is not None:
            self.comparador.observar(atual)
        bloqueada = atual is not None and self.tetos_seguidos >= 2 and atual["url"] == self.tetos_url
        if self.esperar and atual is not None and not bloqueada and self.restante() >= limite + self.cfg.reserva_final_s:
            estavel_desde = self.clock()
            while self.clock() - inicio < limite:
                if self.interrompido(agent):
                    break
                await self.sleep(min(self.cfg.assentar_estavel_s / 3, max(0, limite - (self.clock() - inicio))))
                if self.clock()-inicio >= limite:
                    assentou = "teto"
                    break
                atual = await self.ler(agent, limite=inicio+limite)
                if atual is None:
                    break
                mudou, n = self.comparador.observar(atual)
                mudancas += n
                if mudou:
                    estavel_desde = self.clock()
                if self.clock() - estavel_desde >= self.cfg.assentar_estavel_s:
                    assentou = "sim"
                    break
            else:
                assentou = "teto"
            if assentou != "sim" and atual is not None and not self.interrompido(agent):
                assentou = "teto"
            if assentou == "teto" and atual is not None:
                self.tetos_seguidos = self.tetos_seguidos + 1 if self.tetos_url == atual["url"] else 1
                self.tetos_url = atual["url"]
            elif assentou == "sim":
                self.tetos_seguidos = 0
        self.leitura = atual
        evento = {"n": len(agent.history.history) + 1, "espera_s": round(self.clock()-inicio, 3),
                  "assentou": assentou, "linhas_mudaram": mudancas}
        if bloqueada:
            evento["motivo"] = "nao_assenta"
        self.esperas.append(evento)

    async def fim(self, agent):
        if self.cfg.espera_modo == "off":
            return
        hist = agent.history.history
        if not hist:
            return
        passo = hist[-1]
        modelo = getattr(passo, "model_output", None)
        acoes = set()
        for acao in getattr(modelo, "action", None) or []:
            acoes.update(acao.model_dump(exclude_none=True))
        self.esperar = bool(acoes & ACOES)
        if self.esperar:
            self.ultima_acao = self.clock()
        resultados = getattr(passo, "result", None) or []
        if not resultados or not resultados[-1].is_done:
            return
        idade = None if self.ultima_acao is None else self.clock()-self.ultima_acao
        mudou, novas, mudou_apos = False, 0, None
        endereco_mudou = False
        observacoes = []
        if idade is not None and idade < self.cfg.done_idade_min_s and self.leitura is not None:
            while self.clock()-self.ultima_acao < self.cfg.done_idade_min_s:
                if self.interrompido(agent) or self.restante() <= self.cfg.reserva_final_s + 2:
                    break
                atual = await self.ler(agent, limite=self.ultima_acao+self.cfg.done_idade_min_s)
                if atual is None:
                    break
                self.comparador.observar(atual)
                observacoes.append((self.clock()-self.ultima_acao, atual))
                await self.sleep(min(self.cfg.assentar_estavel_s / 3,
                                     max(0, self.cfg.done_idade_min_s-(self.clock()-self.ultima_acao))))
        # Só decidir depois da janela: um relógio que muda a cada segundo não
        # deve consumir as recusas antes que o conteúdo de fato apareça.
        for quando, atual in observacoes:
            diferente, n = self.comparador.comparar(self.leitura, atual)
            if diferente:
                mudou, novas, mudou_apos = True, n, round(quando, 3)
                endereco_mudou = self.leitura["url"] != atual["url"]
                break
        decisao, motivo = decidir_encerramento(
            idade_s=idade, mudou=mudou, linhas_novas=novas, modo=self.cfg.espera_modo,
            recusas=self.recusas, passos_restantes=self.max_steps-len(hist),
            tempo_restante_s=self.restante(), cfg=self.cfg,
        )
        if idade is not None and idade < self.cfg.done_idade_min_s and not observacoes:
            motivo = "amostra_indisponivel" if self.restante() > self.cfg.reserva_final_s + 2 else "reserva_final"
        if self.interrompido(agent):
            decisao, motivo = "aceitar", "interrompido"
        if decisao == "recusar":
            self.recusas += 1
            resultado = resultados[-1]
            for campo, valor in {"is_done": False, "success": None, "error": None,
                                 "attachments": None, "extracted_content": None}.items():
                setattr(resultado, campo, valor)
            resultado.long_term_memory = (
                f"O encerramento não foi aceito: a página mudou {mudou_apos} s depois da leitura "
                f"que você usou ({novas} linhas novas" + ("; o endereço mudou" if endereco_mudou else "")
                + "). Leia a página de novo antes de concluir. Se ela continuar igual, pode encerrar."
            )
        self.encerramentos.append({"n": len(hist), "idade_s": round(idade, 3) if idade is not None else None,
                                   "decisao": decisao, "motivo": motivo, "mudou_apos_s": mudou_apos,
                                   "recusas": self.recusas})

    def dados(self):
        return {"espera": self.esperas, "encerramentos": self.encerramentos}
