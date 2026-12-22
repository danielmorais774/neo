"""E2: livro de ofertas, divergências e cobertura. Valores são Decimal."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from .contrato import Contract
from .evidencia import Evidence, Reading, amazon_detail_path, canonical, contains, multiple_sellers, normalize, pix_discount_only, price, prove, segments


_SOLD_OUT = re.compile(r"\b(esgotad[oa]|indispon[ií]vel|sem estoque|avise-me)\b")
_AVAILABILITY_QUALIFIER = re.compile(r"\b(nao|nunca|quando|caso|se)\b")
_PRODUCT_CONTROL = re.compile(r"\b(?:adicionar ao carrinho|comprar agora|avise-me)\b")


def _sold_out(text: str) -> bool:
    plain = normalize(text)
    return bool(_SOLD_OUT.search(plain) and not _AVAILABILITY_QUALIFIER.search(plain))


def product_id(name: str) -> str:
    # Capacidades (1TB, 2280) não são códigos de fabricante. Não adivinhar pelo modelo.
    tokens = re.findall(r"\b[A-Za-z][A-Za-z0-9]*(?:[/-][A-Za-z0-9]+)*\b", name)
    codes = [t.casefold() for t in tokens if len(t) >= 7 and any(c.isdigit() for c in t)
             and len(re.sub(r"[^a-z]", "", t.casefold())) >= 3]
    return "code:" + max(codes, key=len) if codes else "name:" + normalize(name)


@dataclass
class Candidate:
    key: str
    fields: dict[str, Evidence] = field(default_factory=dict)
    prices: list[Evidence] = field(default_factory=list)
    discarded: str = ""
    discard_evidence: dict = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)
    rejections: dict[str, str] = field(default_factory=dict)
    seller: str = ""
    # O texto do link na lista, cortado no preço: só para o livro mostrar ao
    # modelo O QUE é cada candidato (prova continua sendo a página/trecho).
    title: str = ""

    def add_price(self, evidence: Evidence):
        # Relê a mesma lista sem mudar o valor: não reabrir a divergência que
        # a página já resolveu. Uma mudança real daquele valor reabre o caso.
        previous = max((e for e in self.prices if e.source == evidence.source and e.url == evidence.url),
                       key=lambda e: (e.at, e.step), default=None)
        if evidence.source == "lista" and previous and price(previous.value) == price(evidence.value):
            return
        if evidence not in self.prices:
            self.prices.append(evidence)

    def current(self, field: str) -> Evidence | None:
        if field != "preco":
            return self.fields.get(field)
        return max(self.prices, key=lambda e: (e.source == "pagina_do_item", e.at, e.step), default=None)

    def conflict(self) -> bool:
        values = {price(e.value) for e in self.prices}
        if len(values) < 2:
            return False
        latest = max((e.at, e.step) for e in self.prices)
        return not any(e.source == "pagina_do_item" and (e.at, e.step) >= latest for e in self.prices)


class EvidenceExhausted(ValueError):
    def __init__(self, reading: Reading, detail: str):
        self.reading = reading
        super().__init__(detail)


class Ledger:
    def __init__(self, contract: Contract, *, evidence_attempts: int = 2, order_min: int = 5):
        self.contract = contract
        self.candidates: dict[str, Candidate] = {}
        self.attempts: dict[tuple[str, str], int] = {}
        self.evidence_attempts = evidence_attempts
        self.order_min = order_min
        self.coverage: dict = {"read": 0, "displayed": None, "ordered": False, "catalog": False, "scope_known": False, "visited": 0}
        self.lists: dict[str, list[str]] = {}
        self.effect: dict = {}
        #: O placar da série que o navegador local acompanha ("Questão N de M"),
        #: publicado a cada passo pelo driver: ``{"respondidas", "total"}``.
        #: Com ele, a pendência de `acao` aponta o placar, e não `confirmacao`.
        self.effect_progress: dict = {}
        self.downloads: list[dict] = []
        self.blocker = ""
        self.list_order: list[str] = []
        self.list_amounts: list = []
        self.list_from_start = False
        self.list_complete = False
        self.last_observation: dict = {}

    def proven(self, c: Candidate, name: str) -> bool:
        """O campo tem prova aceita na fonte que o contrato exige."""
        e = c.current(name)
        return (e is not None and name not in c.errors
                and (self.contract.fonte != "pagina_do_item" or e.source == "pagina_do_item"))

    def resolve_key(self, key: str, base: str) -> str:
        """URL do candidato a partir da URL inteira ou de um prefixo único do caminho.

        O livro mostra a chave encurtada (``/produto/715468``) para caber dezenas
        de candidatos no prompt; o prefixo tem que apontar para UM candidato só.
        """
        full = canonical(key, base)
        if any(c.key == full for c in self.candidates.values()):
            return full
        matches = {c.key for c in self.candidates.values() if c.key.startswith(full.rstrip("/") + "/")}
        return matches.pop() if len(matches) == 1 else full

    def short_key(self, key: str) -> str:
        """O menor começo do caminho que identifica o candidato (``/produto/715468``).

        Só encurta quando todos os candidatos são do mesmo site e a chave não tem
        query; ``resolve_key`` desfaz o encurtamento na volta.
        """
        from urllib.parse import urlsplit

        keys = {c.key for c in self.candidates.values()}
        parts = urlsplit(key)
        if parts.query or len({urlsplit(k).netloc for k in keys}) > 1:
            return key
        segs = [s for s in parts.path.split("/") if s]
        for n in range(1, len(segs)):
            prefix = "/" + "/".join(segs[:n])
            full = f"{parts.scheme}://{parts.netloc}{prefix}"
            if not any(k != key and (k == full or k.startswith(full + "/")) for k in keys):
                return prefix
        return parts.path or key

    def identifies_item(self, reading: Reading) -> bool:
        if not reading.linked or reading.url in self.lists:
            return False
        if reading.item_page or (reading.title and (reading.catalog or {}).get("certain") is not True
                                 and any(c.key == reading.url for c in self.candidates.values())):
            return True
        if reading.region not in {"document", "snapshot"} or not amazon_detail_path(reading.url):
            return False
        # A coleção pode estar truncada e o leitor pode não reconhecer o título.
        # A rota de detalhe e o controle de compra pertencente à página identificam o item.
        return any(owner == reading.url and _PRODUCT_CONTROL.search(normalize(text))
                   for owner, text in segments(reading, exclude_previous=True))

    def observation_key(self, reading: Reading, raw_key: str | None) -> str:
        item_page = self.contract.fonte == "pagina_do_item" and self.identifies_item(reading)
        if not isinstance(raw_key, str) or not raw_key.strip():
            if item_page and (raw_key is None or isinstance(raw_key, str)):
                return reading.url
            raise ValueError(f"observação exige chave do item na leitura {reading.reading_id or reading.tab}: "
                             "informe o link observado do candidato ou abra e leia a página dele")
        key = canonical(raw_key, reading.url)
        if key == reading.url and reading.url in self.lists:
            raise ValueError("a chave na lista deve ser o link lido do candidato")
        if item_page:
            target = urlsplit(key)
            page = urlsplit(reading.url)
            if not target.query and target[:3] == page[:3]:
                return reading.url
        return key

    def ensure_retryable(self, reading: Reading, item: dict) -> list[str]:
        """Campos desta nota cujas tentativas acabaram.

        Só recusa a nota INTEIRA quando ela não traz mais nada: um campo esgotado
        não pode barrar o campo novo que veio junto. No cd34a86c a imagem do
        terceiro item, válida, morreu quatro vezes atrelada ao preço que já estava
        provado, e o freio de recusas matou um job com o contrato cumprido.
        """
        key = self.observation_key(reading, item.get("chave"))
        offers = [(offer, c) for offer, c in self.candidates.items() if c.key == key]
        exhausted = []
        for offer, candidate in offers:
            for name, raw in (item.get("campos") or {}).items():
                if name not in candidate.rejections or name in exhausted: continue
                if self.attempts.get((offer, name), 0) < self.evidence_attempts: continue
                try: prove(reading, key, name, raw, price_type=self.contract.criterio.preco_tipo)
                except (ValueError, TypeError): exhausted.append(name)
        campos = item.get("campos") or {}

        def adds(name: str) -> bool:
            # Novo é campo sem prova aceita, ou com valor diferente do provado.
            # Reenviar igual o que já está no livro não destrava a nota.
            if not offers:
                return True
            for _, c in offers:
                if not self.proven(c, name):
                    return True
                raw = campos.get(name)
                if isinstance(raw, dict) and normalize(str(raw.get("valor") or "")) != normalize(c.current(name).value):
                    return True
            return False
        fresh = [name for name in campos if name != "link" and name not in exhausted
                 and (name in self.contract.campos or name == "vendedor") and adds(name)]
        if exhausted and not fresh:
            kept = [name for name in exhausted for _, c in offers if self.proven(c, name)]
            raise EvidenceExhausted(reading, "EVIDENCE_EXHAUSTED: " + ", ".join(exhausted) +
                             ": tentativas esgotadas; leia uma região com prova nova ou siga para outro candidato"
                             + (f" ({', '.join(dict.fromkeys(kept))} já conferido antes: a prova aceita continua valendo)" if kept else ""))
        return exhausted

    def observe(self, reading: Reading, item: dict, *, skip: tuple | list = ()) -> list[str]:
        """Prova campo a campo; o que cada campo deu fica em ``last_observation``.

        ``skip``: campos cujas tentativas acabaram (``ensure_retryable``). Não são
        provados de novo, nem contam tentativa: a nota segue com os outros.
        """
        self.last_observation = {"key": "", "accepted": [], "refused": {}, "kept": []}
        if not isinstance(item, dict) or not isinstance(item.get("campos"), dict) or not item["campos"]:
            raise ValueError("observação exige campos com valor e trecho")
        key = self.observation_key(reading, item.get("chave"))
        if reading.linked:
            from .evidencia import segments
            owners = {canonical(reading.url)} | {owner for owner, _ in segments(reading)}
            if key not in owners:
                raise ValueError("a chave não é a URL da página nem de um link lido nela")
        host = key.split("/", 3)[2].split(":")[0]
        if self.contract.onde and not any(host == h or host.endswith("." + h) for h in self.contract.onde):
            raise ValueError("item fora dos domínios do contrato")
        seller = ""
        if "vendedor" in (item.get("campos") or {}):
            # A URL pode trocar de vendedor; somente vendedor com prova define oferta.
            try:
                seller = normalize(prove(reading, key, "vendedor", item["campos"]["vendedor"]).value)
            except (ValueError, TypeError, AttributeError):
                pass
        offer_key = key + ("#seller=" + seller if seller else "")
        if seller and key in self.candidates and not self.candidates[key].seller:
            unidentified = self.candidates.pop(key)
            unidentified.seller = seller
            if offer_key in self.candidates:
                target = self.candidates[offer_key]
                target.prices.extend(e for e in unidentified.prices if e not in target.prices)
                for name, e in unidentified.fields.items():
                    target.fields.setdefault(name, e)
            else:
                self.candidates[offer_key] = unidentified
        candidate = self.candidates.setdefault(offer_key, Candidate(key, seller=seller))
        self.last_observation["key"] = offer_key
        if self.inspect_item(reading, candidate):
            return []
        errors = []
        for name, raw in (item.get("campos") or {}).items():
            if name not in self.contract.campos and name != "vendedor":
                continue  # campo opcional do schema que este pedido não solicitou
            if name == "link":
                # O link vem do endereço vinculado, nunca da narrativa.
                continue
            attempt = (offer_key, name)
            if name in skip:
                kept = self.proven(candidate, name)
                if kept:
                    self.last_observation["kept"].append(name)
                self.last_observation["refused"][name] = "tentativas esgotadas"
                errors.append(f"{name}: tentativas esgotadas; ignorei esta proposta"
                              + ("; a prova aceita antes continua valendo" if kept else ""))
                continue
            try:
                e = prove(reading, key, name, raw, price_type=self.contract.criterio.preco_tipo)
            except (ValueError, TypeError, AttributeError) as exc:
                self.attempts[attempt] = min(self.evidence_attempts, self.attempts.get(attempt, 0) + 1)
                # Recusar uma proposta não é prova contra um fato já aceito.
                # Divergência só nasce de outro valor que também passou por prove.
                candidate.rejections[name] = str(exc)
                prior = candidate.current(name)
                if prior is not None and self.proven(candidate, name):
                    self.last_observation["kept"].append(name)
                self.last_observation["refused"][name] = str(exc)
                suffix = f"; prova anterior de {name} preservada" if prior else ""
                errors.append((f"{name}: nao_conferido; " if prior is None and self.attempts[attempt] >= self.evidence_attempts else "") + str(exc) + suffix)
                continue
            before = candidate.current(name)
            candidate.rejections.pop(name, None)
            self.attempts.pop(attempt, None)
            if e.source == "pagina_do_item":
                candidate.errors.pop("acesso", None)
            if name == "preco":
                candidate.add_price(e)
                if e.source == "pagina_do_item":
                    candidate.errors.pop("pix", None)
            else:
                old = candidate.fields.get(name)
                if old is None or (e.source == "pagina_do_item", e.at, e.step) >= (old.source == "pagina_do_item", old.at, old.step):
                    candidate.fields[name] = e
            after = candidate.current(name)
            # "Registrado" no recibo é só o que MUDOU o livro: reprovar igual não é novidade.
            if before is None or (after is not None and (normalize(before.value), before.source) != (normalize(after.value), after.source)):
                self.last_observation["accepted"].append(name)
        if candidate.fields or candidate.prices:
            proofs = [e for name, e in candidate.fields.items() if name != "link"] + candidate.prices
            e = max(proofs, key=lambda e: (e.source == "pagina_do_item", e.at, e.step))
            candidate.fields["link"] = Evidence(key, e.excerpt, "", e.url, key, e.step, e.tab, e.at, e.source)
        return errors

    def inspect_item(self, reading: Reading, candidate: Candidate) -> bool:
        if not reading.linked or canonical(reading.url) != candidate.key:
            return False
        owned = [segment for owner, segment in segments(reading, exclude_previous=True)
                 if owner == candidate.key]
        if multiple_sellers("\n".join(owned)):
            return False
        for segment in owned:
            for line in segment.splitlines():
                if _sold_out(line):
                    proof = prove(reading, candidate.key, "descarte", {"valor": line.strip(), "trecho": line.strip()})
                    candidate.discarded, candidate.discard_evidence = "esgotado", proof.dict()
                    return True
        if self.contract.criterio.preco_tipo == "pix":
            gap = pix_discount_only(reading, candidate.key)
            if gap:
                candidate.errors["pix"] = gap
        return False

    def _validate_discard_reason(self, reason: str) -> None:
        if reason == "esgotado":
            return
        prefix, separator, explanation = reason.partition(":")
        if prefix == "fora_do_criterio" and separator and any(
            contains(normalize(explanation), normalize(rule)) for rule in self.contract.restricoes
        ):
            return
        options = "; ".join(self.contract.restricoes)
        raise ValueError("motivo de descarte inválido. Use esgotado"
                         + (f" ou fora_do_criterio: seguido de uma restrição ({options})" if options else ""))

    def discard(self, reading: Reading, key: str, reason: str, excerpt: str):
        self._validate_discard_reason(reason)
        key = canonical(key, reading.url)
        offers = [candidate for candidate in self.candidates.values() if candidate.key == key]
        if reason == "esgotado" and not _sold_out(excerpt):
            raise ValueError("descarte esgotado sem prova de indisponibilidade")
        try:
            evidence = prove(reading, key, "descarte", {"valor": excerpt, "trecho": excerpt})
        except ValueError:
            if reason == "esgotado" or any(owner == key for owner, _ in segments(reading)):
                raise
            # As provas de lista já têm dono, origem e trecho assinalados pelo leitor.
            stored = [proof for candidate in offers for proof in candidate.prices if proof.source == "lista"]
            evidence = max(stored, key=lambda proof: (proof.at, proof.step), default=None)
            if evidence is None:
                raise
        for candidate in offers or [self.candidates.setdefault(key, Candidate(key))]:
            candidate.discarded, candidate.discard_evidence = reason, evidence.dict()
        self.refresh_coverage()

    def discard_many(self, reading: Reading, keys: list, reason: str) -> tuple[list[str], list[str]]:
        """Descarta vários candidatos de uma LISTA com o mesmo motivo.

        O trecho de cada um é o texto do próprio link na leitura, recortado pelo
        código: a mesma prova de dono que o descarte de um item exige, sem o
        modelo copiar sessenta trechos. Quem julga "fora do critério" continua
        sendo o modelo; o código só garante que o texto é daquele candidato. No
        cd34a86c a lista ordenada por preço trazia 63 itens mais baratos que o
        terceiro SSD (tinta, cabo, SSD SATA), e sem isso a entrega nunca fechava.
        """
        from .evidencia import segments

        if not isinstance(keys, list) or not keys:
            raise ValueError("descartar em lote exige `chaves` com uma lista de URLs")
        owned: dict[str, str] = {}
        for owner, text in segments(reading):
            # O maior pedaço contínuo do link: a prova é procurada pedaço a pedaço.
            if owner and owner != canonical(reading.url) and len(text.strip()) > len(owned.get(owner, "")):
                owned[owner] = text.strip()
        done, errors = [], []
        for raw in keys:
            try:
                key = self.resolve_key(str(raw or ""), reading.url)
                text = " ".join(owned.get(key, "").split())
                self.discard(reading, key, reason, text)
                done.append(key)
            except ValueError as exc:
                errors.append(f"{raw}: {exc}")
        return done, errors

    def inaccessible(self, key: str, error: str):
        c = self.candidates.setdefault(canonical(key), Candidate(canonical(key)))
        # Não conseguir abrir um candidato barato não o elimina do ranking.
        # Só esgotado/fora do critério, com prova, autoriza descarte.
        c.errors["acesso"] = error

    def missing(self, c: Candidate, *, ranking: bool = False) -> list[str]:
        missing = ["acesso à página: " + c.errors["acesso"]] if c.errors.get("acesso") else []
        for name in self.contract.campos:
            if ranking and name in {"imagem", "parcelado"}: continue
            e = c.current(name)
            if name == "preco" and c.errors.get("pix") and (e is None or e.source != "pagina_do_item"):
                missing.append(name)
                continue
            if e is None or name in c.errors or (self.contract.fonte == "pagina_do_item" and e.source != "pagina_do_item"):
                missing.append(name)
        if c.conflict():
            missing.append("divergência: releia a página depois dos valores divergentes")
        return missing

    def ranked(self) -> list[Candidate]:
        candidates = [c for c in self.candidates.values() if not c.discarded and not self.missing(c, ranking=self.contract.tipo == "ranqueada")]
        reverse = self.contract.criterio.ordem == "desc"
        candidates.sort(key=lambda c: price(c.current("preco").value) if c.current("preco") else 0, reverse=reverse)
        if self.contract.unidade == "produto":
            products = {}
            # A oferta mais barata conferida vale mesmo se o ranking é descendente.
            for c in sorted(candidates, key=lambda c: price(c.current("preco").value) if c.current("preco") else 0):
                name = c.current("nome")
                identity = product_id(name.value) if name else c.key
                products.setdefault(identity, c)
            candidates = sorted(products.values(), key=lambda c: price(c.current("preco").value) if c.current("preco") else 0, reverse=reverse)
        return candidates

    def list_read(self, reading: Reading):
        """Ordem é a ordem dos links do leitor, não a ordem ditada pelo modelo."""
        from .evidencia import segments, MONEY

        if (self.contract.tipo != "ranqueada" or self.identifies_item(reading)
                or canonical(reading.url) in {c.key for c in self.candidates.values()}):
            # Página de candidato já descoberto: os links são vitrine, não uma
            # nova lista filtrada. Não substituir o alcance nem criar candidatos.
            return

        owners, amounts = [], []
        complete = True
        census = reading
        if reading.catalog is not None:
            scoped = reading.catalog.get("text")
            if not scoped:
                # A região antes conhecida mudou ou deixou de ser reconhecida.
                # Uma falha de censo não significa que não visitamos itens.
                if self.coverage.get("list_url") == canonical(reading.url):
                    self.lists.pop(canonical(reading.url), None)
                    self.list_order, self.list_amounts = [], []
                    self.list_complete = False
                    self.coverage["scope_known"] = False
                    self.refresh_coverage()
                return
            from dataclasses import replace
            census = replace(reading, text=str(scoped))
        for owner, text in segments(census, exclude_previous=True):
            if not owner or owner == canonical(reading.url) or owner in owners:
                continue
            normal = normalize(text)
            if re.search(r"\b(patrocinad[oa]|sponsored|publicidade)\b", normal):
                continue
            matches = list(MONEY.finditer(normal))
            if not matches:
                continue
            owners.append(owner)
            offers = [c for c in self.candidates.values() if c.key == owner]
            c = offers[0] if len(offers) == 1 else self.candidates.setdefault(owner, Candidate(owner))
            if not c.title:
                c.title = " ".join(re.split(r"R\$", text, maxsplit=1)[0].split())[:90]
            # Um preço com rótulo dentro do próprio link basta para VISTO, não conferido.
            cash = None
            for i, m in enumerate(matches):
                left = matches[i-1].end() if i else 0
                right = matches[i+1].start() if i+1 < len(matches) else len(normal)
                excerpt = normal[left:right].strip()
                try:
                    e = prove(census, owner, "preco", {"valor": m.group(), "trecho": excerpt},
                              price_type=self.contract.criterio.preco_tipo)
                except ValueError:
                    continue
                if cash is not None:
                    cash = None
                    break
                cash = e
            if cash is None:
                complete = False
                continue
            c.add_price(cash)
            amounts.append(price(cash.value))
        if not owners:
            return  # uma página de item sem lista não apaga o alcance anterior
        self.coverage["scope_known"] = True
        self.lists[canonical(reading.url)] = owners
        self.list_order, self.list_amounts = owners, amounts
        self.list_from_start, self.list_complete = reading.from_start, complete
        if reading.catalog is not None:
            self.list_complete = complete and reading.catalog.get("certain") is True
        total = re.search(r"\b\d+\s*(?:-|a|de)\s*\d+\s+de\s+(\d+)\s+(?:resultados|produtos)\b", normalize(reading.text))
        self.coverage["displayed"] = int(total[1]) if total else None
        self.coverage["list_url"] = canonical(reading.url)
        self.refresh_coverage()

    def refresh_coverage(self):
        amounts = self.list_amounts
        ordered = (self.list_complete and self.list_from_start and len(amounts) >= self.order_min
                   and all(a <= b for a, b in zip(amounts, amounts[1:])))
        chosen = self.ranked()[:self.contract.quantidade]
        cut = bool(chosen and len(chosen) == self.contract.quantidade and amounts
                   and amounts[-1] > price(chosen[-1].current("preco").value))
        # Ordem descendente requer outra prova de corte; não alegar catálogo por extrapolação.
        visited = len({c.key for c in self.candidates.values()
                       if any(e.source == "pagina_do_item" for e in list(c.fields.values()) + c.prices)})
        self.coverage.update(visited=visited, read=len({k for ks in self.lists.values() for k in ks}),
                             ordered=ordered, catalog=ordered and cut and self.contract.criterio.ordem == "asc")

    def result(self, *, termination: str, judge: bool | None = None) -> dict:
        from .termino import outcome, gap_details

        state, gaps = outcome(self, termination=termination, judge=judge)
        chosen = self.ranked()[:self.contract.quantidade]
        def fields(c):
            return {k: e.dict() for k in self.contract.campos if (e := c.current(k)) is not None
                    and k not in c.errors and (self.contract.fonte != "pagina_do_item" or e.source == "pagina_do_item")}
        return {"v": 2, "contract": self.contract.model_dump(), "outcome": state, "gaps": gaps,
                "gap_details": gap_details(self), "blocker": self.blocker,
                "termination": termination, "coverage": dict(self.coverage),
                "items": [{"key": c.key, "fields": fields(c)} for c in chosen],
                "partial_items": [{"key": c.key, "fields": fields(c), "missing": self.missing(c)}
                                  for c in self.candidates.values() if state != "complete" and c not in chosen
                                  and not c.discarded and self.missing(c) and fields(c)],
                "candidates": [{"key": c.key, "missing": self.missing(c), "discarded": c.discarded,
                                "discard_evidence": c.discard_evidence, "errors": c.errors, "rejections": c.rejections,
                                "prices": [e.dict() for e in c.prices]} for c in self.candidates.values()],
                "effect": self.effect, "downloads": self.downloads}
