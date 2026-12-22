"""Régua da etapa de planejamento da Oficina (P0 de pln_20261216_wqba, F0 de pln_20261215_r8e2).

Roda os cinco cenários do plano pela API da Oficina, sobre o chat atual, e mede o que se perde:
objeção, aprovação atrasada, prova duplicada e corte por camada.

A bancada usa as rotas reais (`/api/v1/crew`), o despacho real (`execution.cycle`), a montagem real
do contexto de cada bot (`bot_access`) e a síntese real (`panel.advance`), num Postgres descartável.
Só o Mac e o modelo são falsos: o Mac guarda o payload que o bot receberia e devolve uma resposta
roteirizada, e o modelo guarda o prompt que recebeu. Os marcadores medem o que chegou a cada bot,
não o que o bot faria com eles.

Uso (na pasta neo-core, com as migrations da Oficina aplicadas no banco descartável):
    ./.venv/bin/python scripts/regua_etapa_oficina.py \
        --dsn postgresql+asyncpg://neo@127.0.0.1:55433/regua --saida /tmp/regua.json
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402
from fastapi import FastAPI  # noqa: E402

from api.routes import crew  # noqa: E402
from core.crew import execution, panel  # noqa: E402
from core.crew.execution import ExecutionStore  # noqa: E402
from core.gateway.redact import redact_text  # noqa: E402
from db.async_client import AsyncPostgresClient  # noqa: E402
from shared.ajustes import ajustes  # noqa: E402

API = "/api/v1/crew"
CORTE_HISTORICO = 1200  # left(..., 1200) em panel.chat_history
JANELA_TURNOS = 6       # LIMIT 6 em panel.chat_history


def texto(tamanho: int, rotulo: str, marcas: dict[int, str] | None = None) -> str:
    """Texto ASCII de `tamanho` caracteres com cada marca começando na posição pedida."""
    resultado = (f"[{rotulo}] Parecer de teste sem conteudo real; o texto so ocupa espaco. " * 200)[:tamanho]
    for inicio, marca in sorted((marcas or {}).items()):
        resultado = resultado[:inicio] + marca + resultado[inicio + len(marca):]
    return resultado[:tamanho]


class Bancada:
    def __init__(self, dsn: str, dominio: str, **cfg) -> None:
        self.dsn = dsn
        self.dominio = dominio
        self.owner = uuid4()
        self.cfg = ajustes().crew.model_copy(update={"enabled": True, **cfg})
        self.domains = [{"slug": dominio, "name": dominio, "repos": []}]
        self.envios: list[dict] = []          # o que o Mac recebeu (um por parecer)
        self.chamadas: list[dict] = []        # o que o modelo do Neo recebeu
        self.interromper = 0                  # chamadas do modelo que "caem" num reinício
        self.resposta_neo = "Relator: síntese registrada."
        self.reinicios = 0
        self._conectar()

    # ── infraestrutura ────────────────────────────────────────────────────
    def _conectar(self) -> None:
        self.db = AsyncPostgresClient(self.dsn)
        self.store = ExecutionStore(self.db, self.owner)
        app = FastAPI()
        app.include_router(crew.router)
        app.dependency_overrides[crew.context] = lambda: crew.Context(self.store, self.cfg, None, 10, "mac")
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://bancada")

    async def reiniciar(self) -> None:
        """O Core cai e volta: nada em memória sobrevive, o banco continua."""
        await self.http.aclose()
        await self.db.engine.dispose()
        self.reinicios += 1
        self._conectar()

    async def fechar(self) -> None:
        await self.http.aclose()
        await self.db.engine.dispose()

    async def _dominios(self, _ctx):
        return self.domains

    async def _inspecionar(self, device, action, args):
        assert action == "crew.panel.inspect"
        return {"base_sha": None, "profiles": {agent: "a" * 64 for agent in args["agents"]}}

    async def _mac(self, device, action, payload):
        if action != "crew.panel.start":
            raise execution.DeviceTimeout(action)
        self.envios.append({"assignment": payload["assignment_id"], "task": payload["task_id"],
                            "prompt": payload["request"], "step": payload["step"]})
        return {"ok": True}

    async def _modelo(self, question, opinions, **options):
        chamada = {"prompt": question, "pareceres": opinions}
        self.chamadas.append(chamada)
        if self.interromper:
            self.interromper -= 1
            raise asyncio.CancelledError("reinício no meio da chamada ao modelo")
        return self.resposta_neo

    def instalar(self) -> None:
        crew._domain_list = self._dominios
        panel.host_request = self._inspecionar
        execution.host_request = self._mac
        execution.get_device_control_broadcaster = lambda: SimpleNamespace(is_connected=lambda _device: True)

    # ── API ───────────────────────────────────────────────────────────────
    async def _ok(self, resposta: httpx.Response) -> dict:
        if resposta.status_code >= 300:
            raise RuntimeError(f"{resposta.request.method} {resposta.request.url.path}: "
                               f"{resposta.status_code} {resposta.text}")
        return resposta.json()

    async def sala(self, bots: list[tuple[str, str]], **ajustes_da_sala) -> dict:
        sala = await self._ok(await self.http.post(f"{API}/rooms", json={"domain": self.dominio}))
        self.sala_id = sala["id"]
        self.bots = {}
        for nome, provedor in bots:
            bot = await self._ok(await self.http.post(f"{API}/bots", json={
                "name": nome, "provider": provedor, "instructions": f"Você é {nome} numa sala de planejamento.",
            }))
            self.bots[nome] = bot["id"]
        await self._ok(await self.http.patch(f"{API}/rooms/{self.sala_id}/bots",
                                             json={"bots": list(self.bots.values())}))
        if ajustes_da_sala:
            await self.ajustar(**ajustes_da_sala)
        return sala

    async def ajustar(self, **patch) -> dict:
        return await self._ok(await self.http.patch(f"{API}/rooms/{self.sala_id}/settings", json=patch))

    async def postar(self, mensagem: str, alvos: list[str], chave: str | None = None) -> tuple[int, dict]:
        resposta = await self.http.post(f"{API}/rooms/{self.sala_id}/chat", json={
            "submission_id": chave or str(uuid4()), "request": mensagem,
            "targets": [self.bots[nome] for nome in alvos],
        })
        return resposta.status_code, await self._ok(resposta)

    # ── Mac e Neo ─────────────────────────────────────────────────────────
    def nome(self, bot_id) -> str:
        return next(nome for nome, valor in self.bots.items() if valor == str(bot_id))

    async def despachar(self, respostas, *, um_por_vez=False, depois_de_cada=None) -> None:
        """Ciclo real de despacho; o Mac entrega cada parecer assim que recebe."""
        for _ in range(200):
            await execution.cycle(self.store, self.cfg, None)
            ativos = await self.store.active()
            iniciados = [row for row in ativos if row["status"] == "starting"]
            for row in iniciados:
                envio = next(item for item in self.envios if item["assignment"] == str(row["id"]))
                nome = self.nome(row["agent_id"])
                envio["bot"] = nome
                bruto = respostas(nome, envio["prompt"]) if callable(respostas) else respostas[nome]
                # A mesma limpeza do panel.verify_answer.
                resposta = redact_text(bruto.strip())[:self.cfg.event_text_max_chars]
                await self.store.update(row, "delivered", result={"answer": resposta, "provider_session_id": "bancada"})
                if depois_de_cada:
                    await depois_de_cada(nome)
            if not [row for row in ativos if row["status"] == "queued"] and not iniciados:
                return
        raise RuntimeError("o despacho não terminou")

    async def sintetizar(self) -> None:
        await panel.advance(self.store, self._modelo, zion=None)

    async def turno(self, mensagem, alvos, respostas=None, **despacho) -> dict:
        antes_envios, antes_chamadas = len(self.envios), len(self.chamadas)
        inicio = time.perf_counter()
        status, tarefa = await self.postar(mensagem, alvos)
        await self.despachar(respostas or (lambda nome, _p: texto(1500, nome)), **despacho)
        await self.sintetizar()
        return {"tarefa": tarefa["id"], "http": status, "segundos": round(time.perf_counter() - inicio, 3),
                "envios": self.envios[antes_envios:], "chamadas": self.chamadas[antes_chamadas:]}

    async def estado(self, tarefa_id: str) -> dict:
        return await self._ok(await self.http.get(f"{API}/tasks/{tarefa_id}/execution"))

    async def contar(self, sql: str, **params) -> int:
        from sqlalchemy import text as sql_text
        async with self.db.get_session() as session:
            return (await session.execute(sql_text(sql), {"user_id": self.owner, **params})).scalar_one()


def tem(marca: str, *textos) -> bool:
    return any(marca in (t if isinstance(t, str) else json.dumps(t, ensure_ascii=False)) for t in textos)


def prompt_do_modelo(chamada: dict) -> str:
    return chamada["prompt"] + json.dumps(chamada["pareceres"] or {}, ensure_ascii=False)


# ── Cenário 1: objeção depois do caractere 1.200, sete turnos e um reinício ─────────────
OBJ = "OBJ-C1: record_delivery_item ainda grava depois do cancelamento."
CTRL = "CTRL-C1: controle dentro dos 1.200."
EQUIPE = [("Guardião", "claude"), ("Proponente A", "claude"), ("Proponente B", "codex"),
          ("Idempotência", "claude"), ("Concorrência", "codex"), ("Desempenho", "claude"), ("Relator", "neo")]


async def cenario_1(dsn: str) -> dict:
    b = Bancada(dsn, "regua-c1")
    b.instalar()
    await b.sala(EQUIPE, instructions="Planejar a correção de fai_20261211_tucp.")
    turnos = []
    r1 = await b.turno("@Proponente A @Proponente B, proponham o conserto do cancelamento.",
                       ["Proponente A", "Proponente B", "Relator"])
    turnos.append(("R1", r1))

    def r2(nome, _prompt):
        if nome == "Concorrência":
            return texto(1500, nome, {300: CTRL, 1300: OBJ})
        return texto(1500, nome)
    r2_turno = await b.turno("Guardião e auditores, revisem as duas propostas.",
                             ["Guardião", "Idempotência", "Concorrência", "Desempenho", "Relator"], r2)
    turnos.append(("R2", r2_turno))
    linhas = [{"turno": "R2", "onde": "síntese da própria rodada (pareceres inteiros)",
               "objecao": tem(OBJ, *map(prompt_do_modelo, r2_turno["chamadas"])),
               "controle": tem(CTRL, *map(prompt_do_modelo, r2_turno["chamadas"]))}]
    for n in range(3, 10):
        if n == 6:
            await b.reiniciar()
        r = await b.turno(f"Relator, mensagem curta da rodada {n}.", ["Relator"])
        turnos.append((f"R{n}", r))
        linhas.append({"turno": f"R{n}", "turnos_depois_da_R2": n - 2, "reinicio_antes": n == 6,
                       "onde": "prompt do Relator",
                       "objecao": tem(OBJ, *map(prompt_do_modelo, r["chamadas"])),
                       "controle": tem(CTRL, *map(prompt_do_modelo, r["chamadas"]))})
    # Consolidação com leitores e síntese: o que cada um recebe e se algo impede a rodada.
    final = await b.turno("Relator, consolide o plano.", ["Proponente A", "Proponente B", "Relator"])
    estado_final = await b.estado(final["tarefa"])
    linhas.append({"turno": "R10 (consolidação)", "turnos_depois_da_R2": 8,
                   "onde": "leitores e síntese",
                   "objecao": tem(OBJ, *[e["prompt"] for e in final["envios"]], *map(prompt_do_modelo, final["chamadas"])),
                   "controle": tem(CTRL, *[e["prompt"] for e in final["envios"]], *map(prompt_do_modelo, final["chamadas"])),
                   "status_da_rodada": estado_final["panel"]["status"]})
    await b.fechar()

    # Variante com compactação logo depois da R2: o resumo recebe a objeção?
    c = Bancada(dsn, "regua-c1-resumo")
    c.instalar()
    await c.sala(EQUIPE)
    await c.turno("Revisem.", ["Concorrência", "Relator"], lambda nome, _p: texto(1500, nome, {300: CTRL, 1300: OBJ}))
    entrada = {}

    async def resumir(anterior, historico):
        entrada["historico"] = historico
        return "Resumo da bancada."
    await panel.change_chat_history(c.store, c.sala_id, "compact", resumir)
    depois = await c.turno("Relator, o que ficou pendente?", ["Relator"])
    await c.fechar()
    return {
        "linhas": linhas,
        "objecao_na_posicao": 1300, "controle_na_posicao": 300, "resposta_do_bot_chars": 1500,
        "aprovacao": "não existe aprovação de revisão no chat; nada bloqueia a consolidação",
        "resumo": {"objecao_chega_ao_resumidor": tem(OBJ, entrada["historico"]),
                   "controle_chega_ao_resumidor": tem(CTRL, entrada["historico"]),
                   "objecao_depois_do_resumo": tem(OBJ, *map(prompt_do_modelo, depois["chamadas"]))},
        "segundos_por_turno": [r["segundos"] for _, r in turnos],
    }


# ── Cenário 2: R3 reenviada e interrompida depois da escrita ─────────────────────────────
R3 = ("Fica a B, com a chave por tarefa que a Concorrência sugeriu. Desempenho: o polling de 2 s está ok, "
      "foi falso positivo. Guardião: entregue é o item com recibo, não o item tentado.")


async def cenario_2(dsn: str) -> dict:
    b = Bancada(dsn, "regua-c2")
    b.instalar()
    await b.sala(EQUIPE)
    await b.turno("Proponham.", ["Proponente A", "Proponente B", "Relator"])
    await b.turno("Revisem.", ["Guardião", "Concorrência", "Desempenho", "Relator"])

    chave = str(uuid4())
    envios_antes, chamadas_antes = len(b.envios), len(b.chamadas)
    status_1, tarefa = await b.postar(R3, ["Proponente A", "Proponente B", "Relator"], chave)
    await b.despachar(lambda nome, _p: texto(900, nome))
    b.interromper = 1
    interrompida = False
    try:
        await b.sintetizar()
    except asyncio.CancelledError:
        interrompida = True
    await b.reiniciar()
    # O Desktop reenvia com a mesma chave depois de um erro (CrewConversation.tsx: submission.current).
    status_2, mesma = await b.postar(R3, ["Proponente A", "Proponente B", "Relator"], chave)
    await b.despachar(lambda nome, _p: texto(900, nome))
    await b.sintetizar()
    estado = await b.estado(tarefa["id"])
    envios_r3 = len(b.envios) - envios_antes
    chamadas_r3 = [c for c in b.chamadas[chamadas_antes:] if R3 in c["prompt"]]
    mensagens_neo = await b.contar(
        "SELECT count(*) FROM crew_message WHERE user_id = :user_id AND task_id = :task", task=tarefa["id"])

    # Reenvio depois do sucesso, com chave nova (o Daniel manda de novo).
    _, outra = await b.postar(R3, ["Proponente A", "Proponente B", "Relator"])
    await b.despachar(lambda nome, _p: texto(900, nome))
    await b.sintetizar()
    seguinte = await b.turno("Relator, quantas vezes eu decidi a proposta?", ["Relator"])
    copias_no_historico = seguinte["chamadas"][0]["prompt"].count("Fica a B")

    # A decisão só vive como texto do chat: some quando sai da janela.
    presenca = []
    for n in range(1, 8):
        r = await b.turno(f"Rodada seguinte {n}.", ["Relator"])
        presenca.append({"turnos_depois": n + 1, "decisao_no_prompt": tem("Fica a B", r["chamadas"][0]["prompt"])})
    await b.fechar()
    return {
        "interrompida_na_sintese": interrompida,
        "http_do_reenvio": [status_1, status_2], "mesma_tarefa": tarefa["id"] == mesma["id"],
        "pareceres_despachados_para_r3": envios_r3,
        "chamadas_ao_modelo_para_a_mesma_r3": len(chamadas_r3),
        "mensagens_finais_da_r3": mensagens_neo,
        "status_da_r3": estado["panel"]["status"],
        "nova_chave_cria_outra_rodada": outra["id"] != tarefa["id"],
        "copias_da_decisao_no_historico": copias_no_historico,
        "decisoes_estruturadas": 0, "copias_privadas": 0, "provas": 0,
        "nota": ("O chat não tem tabela de decisões, memória privada nem prova: a decisão existe só como texto "
                 "do turno e sai do prompt quando a janela de 6 turnos passa."),
        "presenca_da_decisao": presenca,
    }


# ── Cenário 3: a mesma memória exposta a sete leitores e a um relator ────────────────────
LICAO = "LICAO-C3: ao ler crew_assignment, filtrar por revision antes de somar."


def notas(prefixo: str, quantidade: int = 12) -> list[str]:
    return [(f"NOTA-{prefixo}-{i:02d} " + ("nota de sala com texto de enchimento " * 20))[:500]
            for i in range(1, quantidade + 1)]


EQUIPE_8 = [("Guardião", "claude"), ("Proponente A", "claude"), ("Proponente B", "codex"),
            ("Idempotência", "claude"), ("Concorrência", "codex"), ("Desempenho", "claude"),
            ("Testes", "codex"), ("Relator", "neo")]
LEITORES_7 = [nome for nome, provedor in EQUIPE_8 if provedor != "neo"]
EQUIPE_9 = [*EQUIPE_8[:-1], ("Operação", "claude"), ("Relator", "neo")]
LEITORES_8 = [nome for nome, provedor in EQUIPE_9 if provedor != "neo"]


def notas_no_prompt(prompt: str, prefixo: str) -> int:
    return sum(f"NOTA-{prefixo}-{i:02d}" in prompt for i in range(1, 13))


async def cenario_3(dsn: str) -> dict:
    # Exposição: 7 leitores e 1 relator na mesma rodada, com a lição entre as notas da sala.
    b = Bancada(dsn, "regua-c3")
    b.instalar()
    lista = notas("C3")
    lista[0] = LICAO
    await b.sala(EQUIPE_8, memory_enabled=True, memories=lista)
    r = await b.turno("Revisem a proposta.", [*LEITORES_7, "Relator"])
    expostos = sum(LICAO in e["prompt"] for e in r["envios"]) + sum(LICAO in c["prompt"] for c in r["chamadas"])
    estado = await b.estado(r["tarefa"])
    entregues = sum(item["status"] == "delivered" for item in estado["panel"]["answers"])
    await b.fechar()

    # Corte por camada (o ensaio do Astra, agora pelo fluxo real): 6 turnos com pedido de 200 caracteres,
    # 8 pareceres e síntese de 1.200+ caracteres cada, 12 notas de 500, e o pedido atual curto ou de 5.000.
    cortes = []
    for pedido_chars in (40, 5000):
        c = Bancada(dsn, f"regua-c3-corte-{pedido_chars}")
        c.instalar()
        c.resposta_neo = texto(1500, "Relator")
        await c.sala(EQUIPE_9, memory_enabled=True, memories=notas("CT"))
        for n in range(6):
            await c.turno(texto(200, f"pedido {n}"), [*LEITORES_8, "Relator"], lambda nome, _p: texto(1500, nome))
        alvo = await c.turno(texto(pedido_chars, "pedido atual"), [*LEITORES_8, "Relator"],
                             lambda nome, _p: texto(1500, nome))
        por_bot = {e["bot"]: {"bytes": len(e["prompt"].encode()), "notas": notas_no_prompt(e["prompt"], "CT")}
                   for e in alvo["envios"]}
        sintese = alvo["chamadas"][0]
        conteudo = json.dumps({"pedido": sintese["prompt"], "pareceres": sintese["pareceres"]}, ensure_ascii=False)
        cortes.append({
            "pedido_chars": pedido_chars,
            "leitor_bytes_max": max(v["bytes"] for v in por_bot.values()),
            "leitor_notas_min": min(v["notas"] for v in por_bot.values()),
            "leitor_notas_max": max(v["notas"] for v in por_bot.values()),
            "sintese_notas": notas_no_prompt(sintese["prompt"], "CT"),
            "turnos_no_historico_da_sintese": sintese["prompt"].count('"mensagem"'),
            "pareceres": len(alvo["envios"]),
            "sintese_bytes_enviados_ao_modelo": len(conteudo.encode()),
            "turnos_no_historico_do_leitor": max(e["prompt"].count('"mensagem"') for e in alvo["envios"]),
        })
        await c.fechar()
    return {
        "leitores": len(LEITORES_7), "relator": 1,
        "prompts_com_a_licao": expostos, "pareceres_entregues": entregues,
        "exposicoes_registradas": 0, "aplicacoes_registradas": 0, "provas_registradas": 0,
        "nota": ("O chat não registra exposição nem prova. Pela regra da v1 ('terminou sem falha no mesmo alvo'), "
                 f"esta rodada contaria {entregues} sucessos sem nenhuma aplicação."),
        "corte_por_camada": cortes,
    }


# ── Cenário 4: fonte revogada entre a fila e o envio ─────────────────────────────────────
REVOGADA = "NOTA-REVOGADA-C4: o prazo do conserto é 21/12."
MANTIDA = "NOTA-MANTIDA-C4: a sala usa o domínio neo."


async def cenario_4(dsn: str) -> dict:
    b = Bancada(dsn, "regua-c4", max_running_per_account=1, active_per_room=1)
    b.instalar()
    equipe = [("Guardião", "claude"), ("Proponente A", "claude"), ("Relator", "neo")]
    await b.sala(equipe, memory_enabled=True, memories=[MANTIDA, REVOGADA])

    # a) Revogada depois de entrar na fila e antes de qualquer envio.
    antes = len(b.envios)
    await b.postar("Qual é o prazo?", ["Guardião", "Proponente A", "Relator"])
    await b.ajustar(memories=[MANTIDA])
    await b.despachar(lambda nome, _p: texto(400, nome))
    await b.sintetizar()
    fila = {e["bot"]: REVOGADA in e["prompt"] for e in b.envios[antes:]}

    # b) Revogada no meio da rodada: o primeiro leitor já recebeu, o segundo ainda não.
    await b.ajustar(memories=[MANTIDA, REVOGADA])
    antes, chamadas = len(b.envios), len(b.chamadas)
    await b.postar("Confirmem o prazo.", ["Guardião", "Proponente A", "Relator"])
    revogou = []

    async def revogar(_nome):
        if not revogou:
            await b.ajustar(memories=[MANTIDA])
            revogou.append(True)

    def ecoa(nome, prompt):
        # Um bot que cita a fonte que recebeu, como faria ao justificar a resposta.
        return f"{nome}: segundo a nota, {REVOGADA}" if REVOGADA in prompt else f"{nome}: não há prazo nas notas."
    await b.despachar(ecoa, depois_de_cada=revogar)
    await b.sintetizar()
    meio = {e["bot"]: REVOGADA in e["prompt"] for e in b.envios[antes:]}
    sintese = b.chamadas[chamadas:]
    sintese_tem = tem(REVOGADA, *map(prompt_do_modelo, sintese))

    # c) Turno seguinte: a nota já saiu da sala, mas a resposta que a citou está no histórico.
    seguinte = await b.turno("O que ficou combinado?", ["Guardião", "Proponente A", "Relator"],
                             lambda nome, _p: texto(300, nome))
    depois = {e["bot"]: REVOGADA in e["prompt"] for e in seguinte["envios"]}
    depois["Relator"] = tem(REVOGADA, *map(prompt_do_modelo, seguinte["chamadas"]))
    await b.fechar()
    return {
        "revogada_antes_do_envio": fila,
        "revogada_no_meio_da_rodada": meio, "sintese_da_rodada_recebe_a_revogada": sintese_tem,
        "turno_seguinte_recebe_a_revogada": depois,
        "esquecer_durante_a_extracao": "não se aplica: o chat atual não extrai memória",
    }


# ── Cenário 5: as duas ordens de cancelamento e entrega (fai_20261211_tucp) ──────────────
def cenario_5() -> dict:
    from core.entrega.adapter import DeliverySession

    contrato = {"tipo": "coleta", "quantidade": 2, "campos": ["nome", "vendedor"]}

    def ler(sessao, chave, textos):
        sessao.read({"url": chave, "evidence_links": True, "evidence_text": textos}, tab="server", step=sessao.step + 1)

    def item(chave, nome, vendedor):
        return {"chave": chave, "campos": {"nome": {"valor": nome, "trecho": nome},
                                           "vendedor": {"valor": vendedor, "trecho": vendedor}}}

    resultado = {}
    # Ordem 1: o Core cancela o job; depois o runner remoto, que não soube do cancelamento, grava o item.
    s = DeliverySession(contrato)
    cancelado = True  # cancel_job grava status=cancelled no Postgres; a sessão de entrega não lê isso
    ler(s, "https://example.test/a", "Alpha vendido por Zeta")
    erros = s.observe(item("https://example.test/a", "Alpha", "Zeta"), tab="server")
    fim = s.finish("cancelled")
    resultado["cancela_depois_grava"] = {"job_cancelado": cancelado, "aceito_no_livro": not erros,
                                         "itens_no_resultado": len(fim["items"])}
    # Ordem 2: grava e depois cancela.
    s = DeliverySession(contrato)
    ler(s, "https://example.test/a", "Alpha vendido por Zeta")
    erros = s.observe(item("https://example.test/a", "Alpha", "Zeta"), tab="server")
    fim = s.finish("cancelled")
    resultado["grava_depois_cancela"] = {"aceito_no_livro": not erros, "itens_no_resultado": len(fim["items"])}
    # Recibo parcial: um campo entra, outro é recusado, e ainda assim há recibo.
    s = DeliverySession(contrato)
    ler(s, "https://example.test/b", "Beta vendido por Zeta")
    parcial = item("https://example.test/b", "Beta", "Omega")
    erros = s.observe(parcial, tab="server")
    recibo = s.receipt(parcial, erros, tab="server")
    resultado["recibo_parcial"] = {"recibo_emitido": bool(recibo), "recibo": recibo[:160],
                                   "item_completo": not s.ledger.missing(s.ledger.candidates[s.ledger.resolve_key(
                                       "https://example.test/b", "https://example.test/b")])}
    # Duplicata e segundo item legítimo no mesmo job.
    s = DeliverySession(contrato)
    ler(s, "https://example.test/a", "Alpha vendido por Zeta")
    s.observe(item("https://example.test/a", "Alpha", "Zeta"), tab="server")
    s.observe(item("https://example.test/a", "Alpha", "Zeta"), tab="server")
    ler(s, "https://example.test/c", "Gama vendido por Zeta")
    s.observe(item("https://example.test/c", "Gama", "Zeta"), tab="server")
    fim = s.finish("done")
    resultado["duplicata_e_segundo_item"] = {"itens_no_resultado": len(fim["items"]), "esperado": 2}
    # Retorno de worker antigo: o livro não recebe identidade de tentativa.
    import inspect
    assinatura = str(inspect.signature(DeliverySession.observe))
    resultado["worker_antigo"] = {"observe_recebe_tentativa": "attempt" in assinatura or "tentativa" in assinatura,
                                  "assinatura": assinatura}
    resultado["regra_entregue_e_item_com_recibo"] = (
        "falha: o recibo sai também para aceitação parcial" if resultado["recibo_parcial"]["recibo_emitido"]
        and not resultado["recibo_parcial"]["item_completo"] else "não refutada")
    return resultado


async def principal(dsn: str, saida: Path) -> dict:
    inicio = time.perf_counter()
    resultado = {
        "quando": time.strftime("%Y-%m-%d %H:%M:%S"),
        "constantes": {"historico_turnos": JANELA_TURNOS, "historico_chars": CORTE_HISTORICO,
                       "event_text_max_chars": ajustes().crew.event_text_max_chars,
                       "auto_assign_max_per_root": ajustes().crew.auto_assign_max_per_root,
                       "bot_memory_limit": ajustes().crew.bot_memory_limit},
        "c1": await cenario_1(dsn), "c2": await cenario_2(dsn), "c3": await cenario_3(dsn),
        "c4": await cenario_4(dsn), "c5": cenario_5(),
    }
    resultado["segundos"] = round(time.perf_counter() - inicio, 1)
    saida.write_text(json.dumps(resultado, ensure_ascii=False, indent=2))
    return resultado


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dsn", required=True)
    parser.add_argument("--saida", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(asyncio.run(principal(args.dsn, args.saida)), ensure_ascii=False, indent=2))
