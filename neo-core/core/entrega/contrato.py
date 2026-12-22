"""E0: contrato explícito. Ausência mantém os jobs antigos em modo livre."""
from __future__ import annotations

import json
import unicodedata
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Criterion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    campo: Literal["preco"] = "preco"
    ordem: Literal["asc", "desc"] = "asc"
    preco_tipo: Literal["a_vista", "parcelado", "pix"] = "a_vista"


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    tipo: Literal["ranqueada", "coleta", "acao", "arquivo", "resposta", "livre"] = "livre"
    quantidade: int = Field(default=1, ge=1)
    unidade: Literal["produto", "oferta"] = "produto"
    criterio: Criterion = Field(default_factory=Criterion)
    restricoes: list[str] = Field(default_factory=list)
    onde: list[str] = Field(default_factory=list)
    campos: list[str] = Field(default_factory=list)
    fonte: Literal["pagina_do_item", "lista"] = "pagina_do_item"

    @model_validator(mode="after")
    def coherent(self):
        allowed = {"nome", "preco", "parcelado", "vendedor", "link", "imagem", "valor"}
        if any(c not in allowed for c in self.campos) or len(set(self.campos)) != len(self.campos):
            raise ValueError("campos desconhecidos ou repetidos")
        if self.tipo == "ranqueada" and not {"nome", "preco", "link"} <= set(self.campos):
            raise ValueError("ranqueada exige nome, preco e link em campos")
        if self.tipo in {"coleta", "resposta"} and not self.campos:
            raise ValueError("coleta/resposta exige campos")
        for host in self.onde:
            parsed = urlsplit(host if "://" in host else "https://" + host)
            if not parsed.hostname or parsed.username or parsed.port or parsed.path not in ("", "/") or parsed.query:
                raise ValueError("onde deve conter domínios, sem caminho nem credencial")
        self.onde = [urlsplit(h if "://" in h else "https://" + h).hostname.lower() for h in self.onde]
        return self

    def phrase(self) -> str:
        verb = {"ranqueada": "Buscando", "coleta": "Coletando", "acao": "Executando",
                "arquivo": "Baixando", "resposta": "Conferindo", "livre": "Navegando"}[self.tipo]
        parts = [verb]
        if self.tipo == "ranqueada":
            parts[0] += f" os {self.quantidade} {'menores' if self.criterio.ordem == 'asc' else 'maiores'} preços"
        if self.restricoes:
            parts.append(", ".join(self.restricoes))
        if self.onde:
            parts.append(", ".join(self.onde))
        return " · ".join(parts)


def key(value):
    decomposed = unicodedata.normalize("NFD", str(value).casefold())
    plain = "".join(c for c in decomposed if unicodedata.category(c) != "Mn")
    return " ".join(plain.replace("_", " ").split())


_OPERATIONAL = {
    "nao comprar", "nao comprar nem adicionar ao carrinho", "nao adicionar ao carrinho",
    "somente leitura", "so leitura", "apenas leitura", "somente consulta",
    "conferir na pagina", "conferir na pagina do item", "nao finalizar compra",
    "somente leitura; nao comprar nem adicionar ao carrinho",
    "mostrar nome, preco pix e link do produto",
    "preco pix conferido na pagina individual do produto",
    "preco pix, link e miniatura verificados na pagina de cada produto",
    "conferir preco pix, link e miniatura na pagina do produto",
    "verificar preco pix na pagina do produto",
    "preco pix verificado na pagina de cada produto",
    "preco pix verificado na pagina do produto",
}
_AVAILABILITY = {"disponivel", "em estoque", "disponivel em estoque", "disponibilidade"}
_STOCK_FIELDS = {"estoque", "disponibilidade"}
_STOCK_NOTE = "Estoque não é campo do contrato. Produto esgotado sai por descarte."


def preserve_task_instructions(task: str, raw_contract) -> str:
    """Mantém no job as instruções operacionais expressas no contrato original."""
    try:
        data = json.loads(raw_contract) if isinstance(raw_contract, str) else raw_contract
    except ValueError:
        return task
    restrictions = data.get("restricoes") if isinstance(data, dict) else None
    if not isinstance(restrictions, list):
        return task
    instructions = dict.fromkeys(r for r in restrictions if isinstance(r, str)
                                 and key(r) in _OPERATIONAL and key(r) not in key(task))
    return task + "".join(f"\nInstrução da tarefa: {rule}." for rule in instructions)



def _prepare_contract(value, *, clean=True, notes=None):
    if not isinstance(value, dict):
        return value
    data = dict(value)
    fields = data.get("campos")
    if isinstance(fields, list) and any(isinstance(f, str) and key(f) in _STOCK_FIELDS for f in fields):
        data["campos"] = [f for f in fields if not isinstance(f, str) or key(f) not in _STOCK_FIELDS]
        if notes is not None:
            notes.append(_STOCK_NOTE)
    restrictions = data.get("restricoes")
    hosts = data.get("onde")
    if clean and isinstance(restrictions, list) and isinstance(hosts, list):
        names = set()
        for host in hosts:
            if isinstance(host, str):
                domain = urlsplit(host if "://" in host else "https://" + host).hostname
                if domain:
                    domain = domain.removeprefix("www.")
                    names.update({key(domain), key(domain.split(".")[0])})
                    if domain.endswith(".br"):
                        names.add(key(domain.split(".")[0] + " Brasil"))
        data["restricoes"] = [r for r in restrictions if not isinstance(r, str)
                              or key(r) not in _OPERATIONAL | _AVAILABILITY | names]
    return data


def parse_contract(value=None, *, start_url: str = "", limpar_restricoes: bool = True) -> Contract:
    if value is None or value == "":
        return Contract()
    if isinstance(value, str):
        value = json.loads(value)
    contract = Contract.model_validate(_prepare_contract(value, clean=limpar_restricoes))
    host = (urlsplit(start_url).hostname or "").lower()
    if host and contract.onde and not any(host == h or host.endswith("." + h) for h in contract.onde):
        raise ValueError("start_url está fora dos domínios do contrato")
    return contract


def normalize_contract(value=None, *, start_url: str = "", limpar_restricoes: bool = True) -> tuple[Contract, list[str]]:
    """Borda tolerante da tool; o livro continua recebendo um contrato estrito.

    Não concede autorização nem muda a tarefa. Na degradação, não há promessa
    de conferência estruturada, e o aviso segue com o job e a resposta da tool.
    """
    notes = []
    try:
        raw = json.loads(value) if isinstance(value, str) and value.strip() else value
        if raw is None:
            return Contract(), notes
        if not isinstance(raw, dict):
            raise ValueError("objeto esperado")
        data = {k: v for k, v in raw.items() if k in Contract.model_fields}
        notes.extend("Campo do contrato ignorado: " + str(k) for k in raw if k not in data)
        kind = data.get("tipo", "livre")
        if kind == "texto":
            # "Grave num arquivo o que foi lido": o livro não tem o que conferir, e
            # quem grava é o código no fim do job (core/jobs/texto_em_arquivo.py).
            kind = data["tipo"] = "livre"
        if kind in {"acao", "arquivo", "livre"}:
            for field in ("criterio", "unidade", "fonte", "campos", "quantidade"):
                data.pop(field, None)
        else:
            aliases = {"nome": "nome", "nome completo": "nome", "produto": "nome", "titulo": "nome",
                       "preco": "preco", "preco a vista": "preco", "preco no pix": "preco", "preco pix": "preco", "pix": "preco",
                       "parcelado": "parcelado", "preco parcelado": "parcelado", "vendedor": "vendedor",
                       "loja": "vendedor", "link": "link", "url": "link", "imagem": "imagem",
                       "miniatura": "imagem", "miniatura da imagem": "imagem", "imagem do produto": "imagem",
                       "valor": "valor", "estoque": "estoque", "disponibilidade": "estoque"}
            fields = data.get("campos", [])
            if isinstance(fields, str):
                fields = [fields]
            mapped = []
            for field in fields:
                name = aliases.get(key(field))
                if name and name not in mapped:
                    mapped.append(name)
                elif not name:
                    notes.append("Campo sem conferência estruturada: " + str(field))
            pix_requested = any(key(field) in {"preco no pix", "pix", "preco pix"} for field in fields)
            if kind == "ranqueada":
                mapped = list(dict.fromkeys(mapped + ["nome", "preco", "link"]))
                criterion = data.get("criterio") or {}
                if isinstance(criterion, dict):
                    order = key(criterion.get("ordem", "asc"))
                    payment = key(criterion.get("preco_tipo", "a_vista"))
                    if pix_requested:
                        payment = "pix"
                    data["criterio"] = {"campo": "preco", "ordem": {"crescente": "asc", "decrescente": "desc", "menor": "asc", "maior": "desc"}.get(order, order),
                                        "preco_tipo": {"a vista": "a_vista", "no pix": "pix", "preco no pix": "pix"}.get(payment, payment)}
            else:
                criterion = data.get("criterio")
                if pix_requested or (isinstance(criterion, dict) and key(criterion.get("preco_tipo")) in {"pix", "no pix"}):
                    data["criterio"] = {"preco_tipo": "pix"}
                else:
                    data.pop("criterio", None)
                data.pop("unidade", None)
            data["campos"] = mapped
            if "unidade" in data:
                data["unidade"] = {"produtos": "produto", "ofertas": "oferta"}.get(key(data["unidade"]), data["unidade"])
            if "fonte" in data:
                data["fonte"] = {"pagina do item": "pagina_do_item", "pagina do produto": "pagina_do_item", "listagem": "lista"}.get(key(data["fonte"]), data["fonte"])
        hosts = data.get("onde") or []
        if isinstance(hosts, str):
            hosts = [hosts]
        data["onde"] = list(dict.fromkeys(urlsplit(h if "://" in h else "https://" + h).hostname for h in hosts))
        if not data["onde"] and start_url:
            data["onde"] = [urlsplit(start_url).hostname]
        if isinstance(data.get("quantidade"), str) and data["quantidade"].isdigit():
            data["quantidade"] = int(data["quantidade"])
        data = _prepare_contract(data, clean=limpar_restricoes, notes=notes)
        return parse_contract(data, start_url=start_url, limpar_restricoes=limpar_restricoes), notes
    except (ValueError, TypeError, AttributeError):
        return Contract(), notes + ["A tarefa seguirá em modo livre: não foi possível conferir o contrato estruturado. Não afirme validação de campos nem ranking completo."]
