"""Adaptador browser-use. Importável sem neo-core (bind mount /app/entrega)."""
from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

from pydantic import BaseModel, Field

from .adapter import DeliverySession
from .config import DeliveryConfig
from .efeito import chave_do_efeito


class ObservedField(BaseModel):
    valor: str
    trecho: str
    rotulo: str = ""


class ObservedFields(BaseModel):
    # Chaves explícitas: provedores estritos podem fechar um dict com
    # additionalProperties e obrigar o modelo a devolver campos={}.
    nome: ObservedField | None = None
    preco: ObservedField | None = None
    parcelado: ObservedField | None = None
    vendedor: ObservedField | None = None
    valor: ObservedField | None = None
    estoque: ObservedField | None = None
    imagem: ObservedField | None = None


class ItemObservation(BaseModel):
    reading_id: str | None = None
    chave: str | None = Field(default=None, description="URL do item em lista. Na página do item, o código usa a URL real da leitura.")
    campos: ObservedFields


class Observation(BaseModel):
    passo: int = Field(ge=1)
    chave: str | None = None
    campos: ObservedFields


class DiscardObservation(BaseModel):
    chave: str
    motivo: str
    trecho: str


class DeliveryOutput(BaseModel):
    observacoes: list[Observation]
    resumo: str
    efeito_passo: int | None = None
    confirmacao: str | None = None


class ServerDelivery:
    def __init__(self, contract: dict, config: dict | None = None, operation_id: str = ""):
        self.session = DeliverySession(contract, config=DeliveryConfig.from_settings(config or {}), operation_id=operation_id)
        self.readings = {}
        self.feedback: list[str] = []
        self.result = None
        self.regions = {}
        self.clicks: set[int] = set()
        self.read_errors: list[str] = []
        self.reader = Path(__file__).with_name("reader.js").read_text()
        self.effect_attempted = False
        self.effects_done: set[str] = set()
        self.step = 0

    def instructions(self):
        return ("CONTRATO DE ENTREGA: " + self.session.contract.model_dump_json() +
                "\nRegistre CADA item com record_delivery_item assim que o ler, antes de sair da página. "
                "Essa ação registra campos com valor, trecho exato e rotulo; o código carimba a página e o passo. "
                "Copie o nome exato, sem completar com outra linha. Preço exige centavos e rótulo PIX/à vista. "
                "Para imagem, use uma URL de image_attributes do LIVRO; o código verifica o dono no atributo. "
                "O código calcula o ranking; confira as páginas que o livro pedir. "
                "Use discard_delivery_item para esgotado ou fora_do_criterio:<restrição>, com trecho. "
                "\nNa saída estruturada final, devolva observacoes com passo (número da leitura) e campos. "
                "Na página identificada do produto a chave vem da leitura; na lista use o link observado. "
                "Pode deixar observacoes vazias se já registrou tudo com record_delivery_item. "
                "Os trechos devem estar no texto daquela leitura. Nunca fabrique uma observação. "
                "O sistema confere cada campo, calcula o ranking e entrega os valores. "
                "A síntese livre não comprova fatos. Para acao devolva confirmacao com o trecho novo, "
                "visto depois do clique. O código carimba o passo do envio. Não use URL mudada como confirmação.")

    def register_tools(self):
        from browser_use import Tools
        from browser_use.agent.views import ActionResult

        tools = Tools(output_model=DeliveryOutput)
        if self.session.contract.tipo == "acao":
            for name in ("click", "send_keys"):
                registered = tools.registry.registry.actions.get(name)
                if registered is not None:
                    registered.function = self.guard_effect(name, registered.function, ActionResult)

        @tools.action("Registra um item no livro com evidência da página atual. Use assim que ler os dados, antes de navegar.", param_model=ItemObservation)
        async def record_delivery_item(params: ItemObservation):
            try:
                item = params.model_dump(exclude_none=True)
                reading = self.session.readings.get("server")
                if reading is None:
                    return ActionResult(error="A página ainda não teve leitura registrada; aguarde o próximo passo.")
                errors = self.session.observe(item, tab="server")
                receipt = self.session.receipt(item, errors, tab="server")
                # Erro só quando nada entrou no livro: aceitação parcial é avanço.
                failed = bool(errors) and not self.session.last_progress
                return ActionResult(error=receipt + "\n" + self.session.state_text()) if failed else ActionResult(extracted_content=receipt + "\n" + self.session.state_text())
            except (ValueError, KeyError) as exc:
                return ActionResult(error=str(exc))

        @tools.action("Descarta um candidato com motivo fechado e trecho da página atual. Duplicado é decidido pelo código.", param_model=DiscardObservation)
        async def discard_delivery_item(params: DiscardObservation):
            try:
                receipt = self.session.discard(params.model_dump(), tab="server")
                return ActionResult(extracted_content=receipt + "\n" + self.session.state_text())
            except (ValueError, KeyError) as exc:
                return ActionResult(error=str(exc))
        return tools

    @staticmethod
    def is_submit(node) -> bool:
        if node is None:
            return False
        attrs = getattr(node, "attributes", {}) or {}
        tag = str(getattr(node, "node_name", "")).casefold()
        kind = str(attrs.get("type", "")).casefold()
        if kind in {"checkbox", "radio"} or attrs.get("role") in {"switch", "checkbox", "radio"}:
            return False
        label = ServerDelivery.node_label(node)
        if re.search(r"\b(enviar|envie|submit|send|concluir|finalizar|confirmar|salvar|cadastrar|registrar|publicar|responder)\b", label, re.I):
            return True
        if tag == "input" and kind == "submit":
            return True
        parent = getattr(node, "parent_node", None)
        for _ in range(20):
            if parent is None:
                break
            if str(getattr(parent, "node_name", "")).casefold() == "form":
                return tag == "button" and kind in {"", "submit"}
            parent = getattr(parent, "parent_node", None)
        return False

    @staticmethod
    def node_label(node) -> str:
        """O rótulo do controle: aria-label, value e o texto dos filhos."""
        if node is None:
            return ""
        attrs = getattr(node, "attributes", {}) or {}

        def text(n, depth=0):
            if n is None or depth > 5:
                return ""
            return str(getattr(n, "node_value", "")) + " " + " ".join(
                text(c, depth + 1) for c in (getattr(n, "children_nodes", None) or [])[:30])
        return " ".join((str(attrs.get("aria-label", "")), str(attrs.get("value", "")), text(node)))

    def guard_effect(self, name, original, result_type):
        async def guarded(*, params=None, browser_session, **kwargs):
            node = None if name == "send_keys" else await browser_session.get_element_by_index(params.index)
            final = str(getattr(params, "keys", "")).casefold() in {"enter", "return"} if name == "send_keys" else self.is_submit(node)
            if not final:
                return await original(params=params, browser_session=browser_session, **kwargs)
            # A área de ANTES do clique: é dela que sai a identidade do envio
            # (`chave_do_efeito`) e a prova do efeito.
            try:
                snapshot = await asyncio.wait_for(self.sample(browser_session), timeout=2)
            except Exception:
                snapshot = {}
            region = snapshot.get("effect_region") or {}
            rotulo = "enter" if name == "send_keys" else self.node_label(node)
            key = chave_do_efeito(name, rotulo, {"effect_region": region, "url": snapshot.get("url", "")})
            # Um efeito por ENVIO, não por job: o "Responder" da Q2 não é o da
            # Q1, e o "Confirmar" do modal não é o "Enviar" que o abriu.
            if key in self.effects_done:
                return result_type(error="Este mesmo envio (mesmo botão, mesmos campos, mesma tela) já foi tentado. "
                                         "Leia a confirmação; não repita o efeito.")
            # Consumir antes do transporte: erro/timeout pode ocorrer DEPOIS do
            # efeito no site, e não autoriza uma segunda submissão.
            self.effects_done.add(key)
            self.effect_attempted = True
            self.regions[self.step] = region
            result = await original(params=params, browser_session=browser_session, **kwargs)
            if not getattr(result, "error", None):
                self.clicks.add(self.step)
                before = self.regions[self.step]
                self.session.ledger.effect = {"clicked": True, "operation_id": self.session.operation_id,
                                              "fields": before.get("fields", [])}
            return result
        return guarded

    async def sample(self, browser_session):
        cdp = await browser_session.get_or_create_cdp_session(focus=True)
        limit = str(self.session.config.material_max_chars)
        script = self.reader + "\n(() => ({url:location.href,scroll:{y:scrollY},evidence_version:2,evidence_catalog:globalThis.__neoReadCatalog(document.body," + limit + "),...globalThis.__neoEvidencePayload(document.body," + limit + "),effect_region:globalThis.__neoReadEffect(document.body," + limit + ")}))()"
        response = await cdp.cdp_client.send.Runtime.evaluate(
            params={"expression": script, "returnByValue": True}, session_id=cdp.session_id)
        snapshot = response.get("result", {}).get("value")
        if isinstance(snapshot, dict) and isinstance(snapshot.get("effect_region"), dict):
            snapshot["effect_region"]["tab"] = str(browser_session.agent_focus_target_id)
        return snapshot

    async def start(self, agent):
        """CDP carimba URL e passo, sem aceitar isso da saída do modelo."""
        try:
            self.step = agent.state.n_steps
            snapshot = await asyncio.wait_for(self.sample(agent.browser_session), timeout=2)
            if not isinstance(snapshot, dict):
                return
            step = agent.state.n_steps
            self.session.read(snapshot, tab="server", step=step)
            if "server" in self.session.readings:
                self.readings[step] = self.session.readings["server"]
            self.regions[step] = snapshot.get("effect_region")
            manager = getattr(agent, "_message_manager", None)
            if manager is not None and hasattr(manager, "task"):
                # Contextos de validação são limpos em prepare_step_state na
                # 0.13.4. Atualizar só a projeção da tarefa no prompt: sem
                # add_new_task, reset de flags ou acumular livros antigos.
                manager.task = agent.task + "\n\n" + self.session.state_text().replace("note.item", "record_delivery_item")
        except Exception as exc:
            # Falta de leitura produz partial, nunca complete por palavra do agente.
            self.read_errors.append(type(exc).__name__)
            return

    def end(self, agent):
        """Registra apenas cliques/Enter que a lib realmente executou sem erro."""
        if self.session.contract.tipo == "acao":
            return  # o wrapper carimba o comando e a região no instante real
        items = getattr(getattr(agent, "history", None), "history", []) or []
        if not items:
            return
        last = items[-1]
        results = getattr(last, "result", []) or []
        if any(getattr(r, "error", None) for r in results):
            return
        actions = getattr(getattr(last, "model_output", None), "action", []) or []
        for action in actions:
            raw = action.model_dump(exclude_none=True) if hasattr(action, "model_dump") else action
            if isinstance(raw, dict) and ("click" in raw or str((raw.get("send_keys") or {}).get("keys", "")).casefold() == "enter"):
                self.clicks.add(len(items))

    def check(self, history, *, step: int, judge: bool | None = None):
        self.feedback = []
        try:
            raw = history.final_result()
            output = DeliveryOutput.model_validate_json(raw) if isinstance(raw, str) else DeliveryOutput.model_validate(raw)
            for observation in output.observacoes:
                reading = self.readings.get(observation.passo)
                if reading is None:
                    self.feedback.append(f"passo {observation.passo}: não há leitura registrada")
                    continue
                raw = observation.model_dump(exclude_none=True)
                if raw["campos"]:
                    self.feedback.extend(self.session.ledger.observe(reading, raw))
            self.session.ledger.refresh_coverage()
            if self.session.contract.tipo == "acao" and self.clicks and output.confirmacao:
                from .termino import confirm_effect

                # O número devolvido pelo modelo não carimba o clique. Há um
                # único comando final permitido pelo wrapper desta autorização.
                effect_step = next(iter(self.clicks))
                after_step = max(self.regions, default=0)
                before = self.regions.get(effect_step) or {}
                after = self.regions.get(after_step) or {}
                self.session.ledger.effect = confirm_effect(
                    before=before.get("text", ""), after=after.get("text", ""), excerpt=output.confirmacao,
                    clicked=(before.get("form_present") is True and after_step > effect_step
                             and bool(before.get("tab")) and before.get("tab") == after.get("tab")),
                    operation_id=self.session.operation_id, fields=before.get("fields", []))
        except (ValueError, TypeError):
            self.feedback.append("falta saída estruturada de observações com evidência")
        self.result = self.session.finish("done", judge=judge)
        pending = self.session.gate.check(self.session.ledger, step)
        return list(dict.fromkeys(self.feedback + pending))

    def finish(self, termination: str, judge: bool | None = None):
        self.result = self.session.finish(termination, judge=judge)
        self.result["diagnostics"] = {"read_steps": sorted(self.readings), "read_errors": self.read_errors,
                                      "observation_errors": self.feedback}
        return self.result

    def pending(self):
        from .termino import gaps
        return gaps(self.session.ledger)
