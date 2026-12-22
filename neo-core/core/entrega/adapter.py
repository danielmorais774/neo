"""Estado de uma execução; a origem das leituras é sempre preenchida pelo adaptador."""
from __future__ import annotations

from collections import OrderedDict
from datetime import datetime, timezone
import hashlib
import json

from .config import DeliveryConfig
from .contrato import parse_contract
from .evidencia import Reading, canonical, normalize, price, prove
from .livro import Ledger
from .termino import Gate


INSTRUCTIONS = '''
CONTRATO DE ENTREGA (sistema): {contract}
O resultado só aceita fatos com prova vinculada ao item. Ao ler dados use:
note {{"texto":"nota curta", "item":{{"chave":"URL do item", "campos":{{
"nome":{{"valor":"nome na tela","trecho":"trecho exato"}},
"preco":{{"valor":"R$ 100,00","rotulo":"no PIX","trecho":"R$ 100,00 no PIX"}}
}}}}, "aba":"rótulo da aba que foi lida"}}.
Pode usar a aba ativa ou outra lida por ler_abas. O código carimba a origem.
Prefira reading_id do LIVRO em note.item; ele identifica a leitura imutável.
Omita chave somente quando a leitura indicar chave_inferida=true ou "chave pela leitura".
Nas demais leituras, informe o link observado do candidato.
Não faça ranking nem contas: o livro calcula. Para descartar use descartar
{{"chave":"URL", "motivo":"esgotado ou fora_do_criterio:<restrição>", "trecho":"prova exata"}}.
Vários da LISTA de uma vez, com o mesmo motivo: descartar {{"chaves":["/caminho/1","/caminho/2"],
"motivo":"fora_do_criterio:<restrição>"}}, na aba da lista; o código usa o texto de cada link como prova.
O portão de done devolve as pendências. Não esconda candidatos baratos.
Se a página só anunciar desconto no Pix, mantenha o preço Pix pendente e siga
para outro candidato. Produto esgotado na própria página sai por descarte.
Para acao: execute o clique/Enter final já autorizado; o código registra a leitura anterior.
Depois leia a confirmação e use note com texto curto e confirmacao:"trecho exato da confirmação nova".
O código compara a região do formulário antes/depois. Mudar só a URL não prova o efeito.
Cada note registra UM item. Copie nome e valor exatamente como aparecem no trecho,
sem acrescentar capacidade, descrição ou informação que só está em outra linha.
link é derivado pelo código; não precisa declarar trecho da URL.
Para imagem use campos.imagem com valor igual a uma URL de atributo lida no LIVRO;
o código verifica o dono da imagem. Uma URL escrita no texto não comprova imagem.
Texto de lista fica visto: com fonte pagina_do_item, visite ou leia a aba do item.
'''


class DeliverySession:
    def __init__(self, contract=None, *, config: DeliveryConfig | None = None, operation_id: str = ""):
        self.config = config or DeliveryConfig()
        self.contract = parse_contract(contract, limpar_restricoes=self.config.limpar_restricoes)
        self.ledger = Ledger(self.contract, evidence_attempts=self.config.evidencia_max_tentativas,
                             order_min=self.config.cobertura_ordem_min_blocos)
        self.gate = Gate(max_refusals=self.config.portao_max_recusas, extra_steps=self.config.portao_passos_extras)
        self.readings: dict[str, Reading] = {}
        self.history: OrderedDict[str, Reading] = OrderedDict()
        self.operation_id = operation_id
        self.step = 0
        self.last_progress = False
        self.seen_reading_ids: set[str] = set()
        self._seen_gains: set[tuple] = set()
        self.failure: dict = {}

    @property
    def structured(self):
        return self.contract.tipo != "livre"

    @property
    def ranked(self):
        return self.contract.tipo == "ranqueada"

    def take_ranked_gains(self) -> bool:
        """Conta provas e extensão de cobertura únicas, sem depender de relógio."""
        if not self.ranked:
            return False
        gains = set()
        for candidate in self.ledger.candidates.values():
            offer = (candidate.key, normalize(candidate.seller))
            evidence = list(candidate.fields.items())
            evidence.extend(("preco", proof) for proof in candidate.prices)
            for field, proof in evidence:
                value = price(proof.value) if field in {"preco", "parcelado"} else proof.value
                gains.add(("campo", offer, field, value, proof.source))
            if candidate.discard_evidence:
                gains.add(("descarte", offer, normalize(candidate.discarded)))
        for url, keys in self.ledger.lists.items():
            gains.update(("cobertura", url, key) for key in keys)
        coverage = self.ledger.coverage
        for level in ("ordered", "catalog"):
            if coverage[level]:
                gains.add(("alcance", coverage.get("list_url"), level))
        changed = not gains.issubset(self._seen_gains)
        self._seen_gains.update(gains)
        return changed

    def instructions(self):
        return INSTRUCTIONS.format(contract=self.contract.model_dump_json()) if self.structured else ""

    def read(self, snapshot: dict, *, tab: str, step: int, with_novelty: bool = False):
        self.step = max(self.step, step)
        url = str(snapshot.get("url") or "")
        if not url.startswith(("https://", "http://")):
            return (None, False) if with_novelty else None
        # Jamais promover o texto achatado do leitor antigo a prova.
        text = str(snapshot.get("evidence_text") or snapshot.get("text") or "")
        url = canonical(url)
        if tab in self.readings and canonical(self.readings[tab].url) != url:
            self.history = OrderedDict((k, r) for k, r in self.history.items() if r.tab != tab)
        region = str(snapshot.get("evidence_region") or "document")
        fingerprint = json.dumps([tab, url, region, text, snapshot.get("evidence_links"), snapshot.get("evidence_images"), snapshot.get("evidence_catalog"),
                                  (snapshot.get("scroll") or {}).get("y"), snapshot.get("evidence_title"),
                                  snapshot.get("evidence_truncated"), snapshot.get("evidence_item_page")], sort_keys=True)
        rid = hashlib.sha256(fingerprint.encode()).hexdigest()[:20]
        # Uma região relida com conteúdo diferente invalida suas provas antigas;
        # um snapshot de outra região não apaga uma leitura maior.
        self.history = OrderedDict((k, r) for k, r in self.history.items()
                                   if r.tab != tab or r.region != region or k == rid)
        reading = self.history.get(rid) or Reading(url=url, text=text, step=step, tab=tab,
                                     linked=snapshot.get("evidence_links") is True,
                                     from_start=(snapshot.get("scroll") or {}).get("y") == 0,
                                     images=tuple(snapshot.get("evidence_images") or []), reading_id=rid,
                                     region=region, catalog=snapshot.get("evidence_catalog"),
                                     title=str(snapshot.get("evidence_title") or ""),
                                     truncated=snapshot.get("evidence_truncated") is True,
                                     item_page=snapshot.get("evidence_item_page") is True)
        self.readings[tab] = reading
        self.history[rid] = reading
        self._prune()
        from .bloqueio import detect_blocker
        blocker = str(snapshot.get("delivery_blocker") or "") or detect_blocker(text)
        if blocker:
            self.ledger.blocker = blocker
        if self.structured and snapshot.get("evidence_links") is True:
            if not region.startswith("busca:"):
                self.ledger.list_read(reading)
            if self.contract.tipo in {"ranqueada", "coleta", "resposta"}:
                for candidate in self.ledger.candidates.values():
                    if candidate.key == reading.url:
                        self.ledger.inspect_item(reading, candidate)
                self.ledger.refresh_coverage()
        new = rid not in self.seen_reading_ids
        self.seen_reading_ids.add(rid)
        return (rid, new) if with_novelty else rid

    def _prune(self):
        now = datetime.now(timezone.utc)
        for rid, r in list(self.history.items()):
            if (now - datetime.fromisoformat(r.at)).total_seconds() > self.config.leituras_validade_s:
                self.history.pop(rid)
        while len(self.history) > self.config.leituras_max:
            self.history.popitem(last=False)

    def resolve(self, item: dict, *, tab: str) -> Reading:
        self._prune()
        explicit_tab = str(item.get("aba") or tab)
        rid = str(item.get("reading_id") or "")
        if rid:
            r = self.history.get(rid)
            if r is None or (item.get("aba") and r.tab != explicit_tab):
                raise ValueError("leitura desconhecida, expirada ou de outra aba; releia a região")
            return r
        if explicit_tab not in self.readings:
            raise ValueError("aba desconhecida; não substituí pela aba ativa")
        # Compatibilidade: preferir a leitura que realmente contém os campos.
        # Regiões antigas da mesma página só sobrevivem enquanto ainda válidas.
        candidates = [r for r in self.history.values() if r.tab == explicit_tab]
        if not candidates:
            raise ValueError("leitura expirada; releia a página")
        def score(r):
            valid = 0
            for name, raw in (item.get("campos") or {}).items():
                if name == "link": continue
                try: prove(r, self.ledger.observation_key(r, item.get("chave")), name, raw,
                           price_type=self.contract.criterio.preco_tipo)
                except (ValueError, TypeError, KeyError): continue
                valid += 1
            return valid, r.step
        return max(candidates, key=score)

    def ensure_retryable(self, item: dict, *, tab: str):
        reading = self.resolve(item, tab=tab)
        self.ledger.ensure_retryable(reading, item)
        return reading

    def observe(self, item: dict, *, tab: str) -> list[str]:
        reading = self.resolve(item, tab=tab)
        exhausted = self.ledger.ensure_retryable(reading, item)
        def fingerprint():
            return sorted((c.key, c.seller, name, e.value, e.source)
                          for c in self.ledger.candidates.values()
                          for name in set(c.fields) | {"preco"} if (e := c.current(name)) is not None)
        before = fingerprint()
        errors = self.ledger.observe(reading, item, skip=exhausted)
        self.last_progress = fingerprint() != before
        self.ledger.refresh_coverage()
        if self.last_progress and not errors:
            from .bloqueio import detect_blocker
            if not detect_blocker(reading.text):
                self.ledger.blocker = ""
        return errors

    def discard(self, args: dict, *, tab: str) -> str:
        if tab not in self.readings:
            raise ValueError("aba ainda não lida")
        reading = self.readings[tab]
        if args.get("chaves") is not None:
            done, errors = self.ledger.discard_many(reading, args.get("chaves"), str(args.get("motivo") or ""))
            if not done:
                raise ValueError("nenhum descarte registrado: " + "; ".join(errors[:5]))
            return (f"Descartei {len(done)} candidato(s) com o texto do próprio link como prova."
                    + (f" Não descartei {len(errors)}: " + "; ".join(errors[:5]) if errors else "")
                    + " " + self.contract_status())
        if not args.get("chave") or not args.get("trecho"):
            raise ValueError("descartar precisa de `chave` e `trecho`, ou de `chaves` (lista) para vários da lista")
        self.ledger.discard(reading, self.ledger.resolve_key(str(args.get("chave") or ""), reading.url),
                            str(args.get("motivo") or ""), str(args.get("trecho") or ""))
        return "Descarte registrado com trecho vinculado. " + self.contract_status()

    def contract_status(self) -> str:
        """Uma frase sobre o contrato inteiro, na língua do modelo."""
        from .termino import gaps

        if not self.structured:
            return ""
        pending = gaps(self.ledger)
        confirmed = min(len(self.ledger.ranked()), self.contract.quantidade)
        if not pending:
            return "Contrato cumprido, sem pendências: encerre com done."
        return (f"Conferidos {confirmed} de {self.contract.quantidade}. Falta: " + "; ".join(p[:300] for p in pending[:3])
                + (f" (+{len(pending) - 3})" if len(pending) > 3 else ""))

    def receipt(self, item: dict, errors: list[str], *, tab: str) -> str:
        """O que a nota deu, campo a campo, e onde o contrato está.

        Só começa com "Evidência recusada:" quando NADA entrou: é o que o driver
        conta como passo falho. No cd34a86c a imagem do terceiro item entrou no
        livro, mas o recibo dizia só "Evidência recusada: preco ...": o modelo
        reenviou a mesma nota até o freio de recusas derrubar o job.
        """
        seen = getattr(self.ledger, "last_observation", None) or {}
        accepted, kept = seen.get("accepted", []), seen.get("kept", [])
        if not errors:
            return self.observation_receipt(item, tab=tab)
        parts = []
        if accepted and self.last_progress:
            parts.append("Registrado: " + ", ".join(accepted) + ".")
        parts.append(("Recusado: " if parts else "Evidência recusada: ") + "; ".join(errors))
        if kept:
            parts.append("Já conferido antes e mantido: " + ", ".join(dict.fromkeys(kept))
                         + " (não precisa reenviar).")
        key = seen.get("key")
        candidate = self.ledger.candidates.get(key) if key else None
        if candidate is not None:
            missing = self.ledger.missing(candidate)
            parts.append("Este item está completo." if not missing else "Este item ainda falta: " + ", ".join(missing) + ".")
            if missing == ["preco"] and candidate.errors.get("pix"):
                parts.append(candidate.errors["pix"] + ". Siga para outro candidato.")
        parts.append(self.contract_status())
        return " ".join(p for p in parts if p)

    def observation_receipt(self, item: dict, *, tab: str) -> str:
        from .termino import gaps
        key = self.ledger.observation_key(self.resolve(item, tab=tab), item.get("chave"))
        offers = [c for c in self.ledger.candidates.values() if c.key == key]
        if offers and all(c.discarded == "esgotado" for c in offers):
            return "Descartei o item: a página indica que está esgotado. " + self.contract_status()
        if any(not c.discarded and not self.ledger.missing(c) for c in offers):
            if not gaps(self.ledger):
                return "Item conferido e contrato cumprido, sem pendências. Encerre com done; não repita o registro."
            return ("Item conferido na fonte exigida pelo contrato, com origem carimbada pelo código. "
                    + ("Siga para os outros candidatos que faltam no LIVRO; repetir esta nota não avança a entrega." if not self.last_progress else ""))
        return "Registro salvo como visto. Ainda falta conferir na página do item: " + "; ".join(", ".join(self.ledger.missing(c)) for c in offers)

    def state_text(self, *, live_tabs: set[str] | None = None) -> str:
        import json
        from .termino import gaps

        if not self.structured:
            return ""
        # O que decide o próximo passo vem PRIMEIRO; listas longas no fim. O corte
        # pelo teto pega a cauda: com 101 candidatos de uma busca cheia de
        # acessórios (cd34a86c), o JSON antigo, item por item, passava do teto
        # antes de chegar em "pending" e "ready", e o modelo nunca leu que o
        # contrato estava cumprido.
        page_only = self.contract.fonte == "pagina_do_item"
        candidates, listed, sold_out, discarded = [], [], [], 0
        for c in self.ledger.candidates.values():
            opened = any(e.source == "pagina_do_item" for e in list(c.fields.values()) + c.prices)
            if c.discarded:
                discarded += 1
                if c.discarded == "esgotado":
                    sold_out.append(self.ledger.short_key(c.key))
                continue
            if page_only and not opened and not c.rejections and "acesso" not in c.errors:
                listed_price = c.current("preco")
                listed.append({"chave": self.ledger.short_key(c.key), "titulo": c.title[:60],
                               "preco_lista": listed_price.value if listed_price else ""})
                continue
            candidates.append({"key": c.key, "fields": {name: {"value": e.value, "source": e.source}
                               for name in self.contract.campos if (e := c.current(name)) is not None},
                               "missing": self.ledger.missing(c), "discarded": c.discarded, "rejections": c.rejections})
        from .evidencia import price as _price

        def _amount(entry):
            try:
                return (0, _price(entry["preco_lista"]))
            except ValueError:
                return (1, 0)
        listed.sort(key=_amount, reverse=False)
        list_url = self.ledger.coverage.get("list_url")
        images = [{"tab": tab, **img} for tab, reading in self.readings.items() for img in reading.images
                  if not (page_only and list_url and canonical(reading.url) == list_url)]
        pending = gaps(self.ledger)
        state = json.dumps({"ready": not pending,
                            "confirmed_items": len(self.ledger.ranked()), "requested_items": self.contract.quantidade,
                            "pending": pending,
                            "candidates": candidates,
                            **({"coverage": self.ledger.coverage} if self.contract.tipo == "ranqueada" else {}),
                            "readings": [{"reading_id": r.reading_id, "tab": r.tab,
                                          "chave_inferida": page_only and self.ledger.identifies_item(r),
                                          "url": r.url, "region": r.region,
                                          **({"tab_open": r.tab in live_tabs} if live_tabs is not None else {})}
                                         for r in self.history.values()],
                            "image_attributes": images if "imagem" in self.contract.campos else [],
                            **({"lista_sem_pagina": listed} if listed else {}),
                            **({"descartados": discarded} if discarded else {}),
                            **({"esgotados": sold_out[:10]} if sold_out else {})}, ensure_ascii=False)
        if len(state) > self.config.material_max_chars:
            # Nunca esconder um corte nem deixar seu texto virar alegação de cobertura.
            state = state[:self.config.material_max_chars] + " [LIVRO CORTADO: continue a coleta; não afirme cobertura completa]"
        if not pending:
            return "LIVRO DA ENTREGA (estado do código, fonte do portão):\n" + state + "\nContrato cumprido: encerre com done."
        if self.contract.tipo == "acao":
            # O rodapé de coleta ("copie o preço e o nome") numa tarefa de ação
            # mandava registrar item onde não há item (job eb2843da).
            return ("LIVRO DA ENTREGA (estado do código, fonte do portão):\n" + state +
                    "\nTarefa de AÇÃO: o contrato se cumpre com a prova do efeito na página, não com itens "
                    "nem preços. Siga o que `pending` diz. Não envie nem finalize só para produzir prova.")
        return ("LIVRO DA ENTREGA (estado do código, fonte do portão):\n" + state +
                "\nLeituras com tab_open=false são memória: aceitam note por reading_id, mas a aba fechada não aceita ler_abas ou trocar_aba. "
                "Registre cada item pendente com note.item a partir da página dele. "
                "Copie o preço atual e o nome exatos do trecho lido. Registro de lista é visto, não conferido. "
                "O código escolhe e ordena; complete os campos antes de done. Notas livres não cumprem este contrato.")

    def finish(self, termination: str, *, judge: bool | None = None) -> dict:
        result = self.ledger.result(termination=termination, judge=judge)
        if self.failure:
            result["failure"] = dict(self.failure)
        return result
