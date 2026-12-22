"""Tools do cérebro para a composição de imagens (docs/composicao-como-tool-do-cerebro-plan.md §4).

O cérebro conversa, pesquisa e entende "pode", "troca o fundo" e "deixa pra lá".
Estas tools resolvem a identidade em código (``resolver.py``), fixam as versões no
banco (``service.ToolFlow``), coletam, validam e publicam. O texto do desfecho vem
do recibo (``reply.outcome_reply``): o modelo não decide cobertura.

Toda falha volta com ``precisa_do_usuario``: falha de rede ou da Wikimedia é
``false`` (o cérebro tenta de novo ou explica, sem pedir ao usuário detalhes que
ele já deu — o defeito da sessão 5b166e92).
"""
from __future__ import annotations

import asyncio
import logging
import math
import re
import time
import unicodedata
from collections import Counter
from typing import Any
from urllib.parse import quote, unquote, urlsplit
from uuid import UUID

from PIL import Image, UnidentifiedImageError
from pydantic import ValidationError

from shared import ToolParameter, ToolResult, ToolSchema
from shared.ajustes import Composicao, ajustes

from .contract import Contract, Item, Layout, Source
from .png import CompositionError, altura_automatica, altura_do_mosaico
from .reply import outcome_desfecho, outcome_reply, plain

logger = logging.getLogger(__name__)

MIDIA = {"logo": "logo", "brasao": "coat", "bandeira": "flag", "foto": "image"}
#: De onde a lista saiu. Quem entende o pedido é o cérebro; o que vem depois é do
#: código: "conjunto" exige filtro e a lista é conferida (reteste de 30/11, bloco E:
#: com os campos opcionais, a lista dos "todos de X" saía da memória, sem conferência).
LISTA = ("nomeada", "conjunto", "livre")
#: "abaixo"/"direita" da tool → ``Layout.caption_side``.
POSICAO_DO_ROTULO = {"abaixo": "below", "direita": "right"}

#: "mosaico"/"grade" da tool → ``Layout.mode``.
DISPOSICAO = {"mosaico": "mosaic", "grade": "grid"}
#: Espaço em volta de cada foto no mosaico, em pixels.
_MARGEM_MOSAICO = 10

_LAYOUT = {
    "colunas": ToolParameter(type="integer", description="Itens por linha. Omita para o padrão: todos numa fila (até 6)."),
    "largura": ToolParameter(
        type="integer", description="Pixels, só o número que o usuário disse. Omita: 1500.",
    ),
    "altura": ToolParameter(
        type="integer", description="Pixels, só o número que o usuário disse. Omita: o código calcula.",
    ),
    "fundo": ToolParameter(type="string", description="Cor de fundo #rrggbb (padrão #ffffff)."),
    "titulo": ToolParameter(type="string", description="Texto do título. Omita para imagem sem título."),
    # Caso 89ff536d (02/12): "coloca os nomes de cada imagem, ao lado direito" não tinha
    # como ser feito, e o Neo pôs um título no lugar sem avisar.
    "rotulos": ToolParameter(
        type="array",
        items={
            "type": "object",
            "properties": {"item": {"type": "string"}, "texto": {"type": "string"}},
            "required": ["item", "texto"],
        },
        description=(
            "Só quando ele pede nome/legenda/rótulo em cada imagem: o texto desenhado junto de cada "
            "item ({item: nome do item, texto: 'Brasão'}), até 60 caracteres."
        ),
    ),
    "rotulos_posicao": ToolParameter(
        type="string", enum=list(POSICAO_DO_ROTULO),
        description="Onde fica o rótulo de cada item: 'abaixo' (padrão) ou 'direita'.",
    ),
}

COMPOSITION_TOOLS: list[ToolSchema] = [
    ToolSchema(
        name="composicao_propor",
        description=(
            "Monta e confere a LISTA de uma composição com itens identificáveis numa imagem só "
            "(bandeiras, escudos, logos, fotos de pessoas, animais ou coisas que têm página no "
            "Wikidata). O servidor resolve cada nome na entidade certa e escolhe a imagem dela: "
            "você não baixa, não desenha e não escreve script. Mande o NOME PRÓPRIO de cada "
            "entidade, como o título do artigo da Wikipédia ('Seleção Japonesa de Futebol', não "
            "'Japão'). Devolve a lista resolvida (com a descrição de cada item, para conferir), os "
            "pendentes e o próximo passo. Não serve para imagem única, arte livre ou editar foto."
        ),
        module="composition",
        execution="server-side",
        timeout=90,
        parameters={
            "itens": ToolParameter(
                type="array", items={"type": "string"}, required=True,
                description="Nomes próprios, na ordem em que aparecem na imagem (até 24).",
            ),
            "midia": ToolParameter(
                type="string", enum=list(MIDIA), required=True,
                description=(
                    "logo: marca de empresa e escudo/emblema de clube ou seleção. brasao: brasão "
                    "de armas de país, estado ou cidade (com logo sairia a marca do governo). "
                    "Itens de tipos diferentes na mesma imagem (o brasão E a bandeira de um país): "
                    "foto, com o título do artigo de cada símbolo ('Brasão de armas de Portugal', "
                    "'Bandeira de Portugal')."
                ),
            ),
            "lista": ToolParameter(
                type="string", enum=list(LISTA), required=True,
                description=(
                    "nomeada: ele escreveu cada item. conjunto: ele pediu todos (ou os N) de um grupo e a "
                    "lista é sua: mande filtro. livre: ele deixou a escolha com você."
                ),
            ),
            **_LAYOUT,
            "aguardar_aprovacao": ToolParameter(
                type="boolean",
                description="true só quando o usuário pediu para ver ou aprovar a lista antes de gerar.",
            ),
            "aceitar_parcial": ToolParameter(
                type="boolean", description="true só se o usuário autorizou entregar com itens faltando.",
            ),
            "nome_arquivo": ToolParameter(type="string", description="Nome do PNG (opcional)."),
            "lista_fonte": ToolParameter(
                type="string",
                description="Opcional: URL do artigo da Wikipédia com a lista. Sem ela, vale o artigo do grupo do filtro.",
            ),
            "filtro": ToolParameter(
                type="array", items={"type": "string"},
                description=(
                    "Com lista=conjunto: nome próprio do grupo e do que o restringe, como título de artigo e "
                    "sem 'todos os' ('América do Sul'; 'Mundial de Clubes FIFA de 2025', 'Brasil')."
                ),
            ),
        },
    ),
    ToolSchema(
        name="composicao_ajustar",
        description=(
            "Muda a composição vigente desta conversa (a do bloco 'Composição desta conversa') "
            "criando a versão seguinte: tirar ou pôr itens, escolher o candidato de um ambíguo, "
            "mudar o layout, autorizar parcial. É o caminho de 'faz igual com fundo preto', 'tira o "
            "Canadá' ou 'é o planeta, não o elemento'. Para uma composição nova, use composicao_propor."
        ),
        module="composition",
        execution="server-side",
        timeout=90,
        parameters={
            "operation_id": ToolParameter(type="string", description="Omitido: a versão vigente da conversa."),
            "remover": ToolParameter(type="array", items={"type": "string"}, description="Itens que saem."),
            "adicionar": ToolParameter(
                type="array", items={"type": "string"}, description="Nomes próprios que entram, no fim.",
            ),
            "escolher": ToolParameter(
                type="array",
                items={
                    "type": "object",
                    "properties": {"nome": {"type": "string"}, "qid": {"type": "string"}},
                    "required": ["nome", "qid"],
                },
                description="Para um pendente ambíguo: o QID escolhido, que tem de estar entre os candidatos dele.",
            ),
            **_LAYOUT,
            "disposicao": ToolParameter(
                type="string", enum=list(DISPOSICAO), description="Trocar entre mosaico e grade (fotos da conversa).",
            ),
            "sem_titulo": ToolParameter(type="boolean", description="true tira o título."),
            "sem_rotulos": ToolParameter(type="boolean", description="true tira os rótulos dos itens."),
            "aguardar_aprovacao": ToolParameter(
                type="boolean", description="true só se o usuário quer aprovar a nova lista antes.",
            ),
            "aceitar_parcial": ToolParameter(
                type="boolean", description="true só se o usuário autorizou entregar com itens faltando.",
            ),
        },
    ),
    ToolSchema(
        name="composicao_montar",
        description=(
            "Baixa as imagens da versão vigente, confere cada item e publica o PNG com recibo. "
            "Chame logo depois de composicao_propor quando o usuário não pediu para aprovar antes, "
            "ou no turno em que ele aprovou. O servidor confere a sua resposta pelo texto_do_estado e "
            "anexa a contagem, os faltantes e a imagem que você não disser. Com item faltando e "
            "parcial não autorizado, nada é publicado."
        ),
        module="composition",
        execution="server-side",
        timeout=120,
        parameters={
            "operation_id": ToolParameter(type="string", description="Omitido: a versão vigente da conversa."),
            "aceitar_parcial": ToolParameter(
                type="boolean", description="true só se o usuário autorizou agora entregar com itens faltando.",
            ),
            "tentar_faltantes": ToolParameter(
                type="boolean", description="true quando o usuário pediu para tentar de novo os que faltaram.",
            ),
        },
    ),
]
COMPOSITION_TOOLS.append(ToolSchema(
    name="composicao_fotos",
    description=(
        "Junta numa imagem só as fotos que JÁ estão nesta conversa (colagem, mosaico, grade): as que a "
        "busca por item entregou, as que ele anexou, as que você gerou. 'Monta uma imagem com todas elas' é "
        "ultima_busca=true, sem copiar id nenhum. Monta, confere que todas entraram e publica numa chamada. "
        "Não busca foto nova nem usa o sandbox. Mudança depois: composicao_ajustar e composicao_montar."
    ),
    module="composition",
    execution="server-side",
    timeout=120,
    parameters={
        "ultima_busca": ToolParameter(
            type="boolean", description="true: todas as fotos da última busca por item desta conversa.",
        ),
        "so": ToolParameter(
            type="array", items={"type": "string"},
            description="Com ultima_busca, só estes itens, pelo nome. Omita para todas.",
        ),
        "arquivos": ToolParameter(
            type="array",
            items={
                "type": "object",
                "properties": {"file_id": {"type": "string"}, "nome": {"type": "string"}},
                "required": ["file_id"],
            },
            description="Outras fotos do catálogo, na ordem em que aparecem. nome: o rótulo embaixo dela.",
        ),
        "sem_rotulos": ToolParameter(
            type="boolean", description="true só se ele não quer nome embaixo das fotos. Padrão: com o nome.",
        ),
        "disposicao": ToolParameter(
            type="string", enum=list(DISPOSICAO),
            description="mosaico (padrão): cada foto inteira, em células de tamanho variável. grade: células iguais.",
        ),
        **{k: _LAYOUT[k] for k in ("colunas", "largura", "altura", "fundo", "titulo")},
        "nome_arquivo": ToolParameter(type="string", description="Nome do PNG (opcional)."),
    },
))
COMPOSITION_TOOL_NAMES = frozenset(tool.name for tool in COMPOSITION_TOOLS)

_FALHAS: dict[str, tuple[bool, str]] = {
    "rate_limited": (False, "A Wikimedia pediu para esperar{espera}. Diga isso ao usuário e tente de novo depois: o que já foi resolvido fica guardado."),
    "resolution_timeout": (False, "A consulta à Wikimedia passou do prazo. Tente de novo; não peça detalhes ao usuário por causa disso."),
    "wikimedia_timeout": (False, "A consulta à Wikimedia passou do prazo. Tente de novo; não peça detalhes ao usuário por causa disso."),
    "wikimedia_unavailable": (False, "A Wikimedia está fora agora. Tente de novo mais tarde; não peça detalhes ao usuário por causa disso."),
    "wikimedia_error": (False, "A Wikimedia recusou a consulta. Não peça detalhes ao usuário por causa disso."),
    "wikimedia_invalid_response": (False, "A Wikimedia respondeu algo ilegível. Tente de novo."),
    "composition_disabled": (False, "A composição de imagens está desligada nesta conta."),
    "too_many_items": (True, "A lista passa do limite de itens desta composição. Pergunte ao usuário quais ficam."),
    "invalid_canvas": (False, "O tamanho pedido passa do limite de pixels. Diminua largura ou altura."),
    "invalid_slot": (False, "O layout não cabe: ajuste colunas, largura ou altura."),
    "caption_too_long": (False, "Um rótulo não cabe na célula nem com a fonte mínima: encurte o texto ou ponha o rótulo abaixo."),
    "reference_unavailable": (False, "A imagem anterior não está mais disponível como referência."),
    "running": (False, "Já há uma montagem desta composição rodando. Espere o resultado."),
    "invalid_turn": (False, "Este turno não tem a mensagem do usuário gravada; a composição não pode ser registrada."),
    "session_not_owned": (False, "Esta conversa não pertence ao usuário do turno."),
    "invalid_media": (False, "midia deve ser logo, brasao, bandeira ou foto."),
}


def _tipo_de_lista(args: dict) -> str:
    valor = str(args.get("lista") or "").strip()
    if valor in LISTA:
        return valor
    # Sem a declaração: quem mandou fonte ou filtro montou um conjunto.
    return "conjunto" if str(args.get("lista_fonte") or "").strip() or _names(args.get("filtro")) else "nomeada"


def _prefixos(texto: str) -> set[str]:
    return {t[:4] for t in re.findall(r"[a-z0-9]+", _fold(texto)) if len(t) >= 4}


def _nomeados(names: list[str], textos: list[str], fracao: float) -> list[str]:
    """Itens que o usuário escreveu: alguma palavra própria do item (que nenhum outro
    item da lista tem) com o mesmo começo de uma palavra dele. "Seleção Sueca de
    Futebol" ↔ "Suécia"; "Seleção" e "Futebol", comuns a todos, não contam. Nos clubes
    do Mundial (b92184d3), "Clube" casava "clubes" do pedido e nada mais."""
    escrito = set().union(*map(_prefixos, textos)) if textos else set()
    proprios = [_prefixos(name) for name in names]
    vezes = Counter(p for ps in proprios for p in ps)
    return [name for name, ps in zip(names, proprios) if ({p for p in ps if vezes[p] == 1} or ps) & escrito]


def _wiki_url(wiki: str, title: str) -> str:
    return f"https://{wiki[:-4]}.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}"


def _estado_da_lista(meta: dict, contract: Contract) -> dict | None:
    """A conferência do "todos de X" na versão que vai ser montada: o que a proposta
    achou faltando, menos o que entrou depois e o que o usuário tirou."""
    conf = meta.get("conferencia_lista")
    if not conf:
        return {"livre": True} if meta.get("lista") == "livre" else None
    have = {item.id for item in contract.items}
    fora = set(meta.get("lista_excluidos") or ())
    faltando = [label for qid, label in (conf.get("faltando") or {}).items() if qid not in have and qid not in fora]
    return {"grupo": conf.get("grupo"), "conferida": bool(conf.get("conferida")), "faltando": faltando}


def _falha(motivo: str, precisa_do_usuario: bool, mensagem: str, **extra) -> dict[str, Any]:
    return {"ok": False, "motivo": motivo, "precisa_do_usuario": precisa_do_usuario, "mensagem": mensagem, **extra}


def _falha_de(exc: CompositionError) -> dict[str, Any]:
    precisa, mensagem = _FALHAS.get(exc.code, (False, f"Falha na composição ({exc.code})."))
    espera = f" {math.ceil(exc.retry_after)} s" if exc.retry_after else ""
    extra = {"tentar_em_s": math.ceil(exc.retry_after)} if exc.retry_after else {}
    return _falha(exc.code, precisa, mensagem.format(espera=espera), **extra)


def _fold(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKD", str(text).casefold()).encode("ascii", "ignore").decode().split())


def _names(value: Any, limit: int = 48) -> list[str]:
    if isinstance(value, str):
        value = [value]
    out: list[str] = []
    for item in value or []:
        name = " ".join(str(item).split())[:200]
        if name and _fold(name) not in {_fold(n) for n in out}:
            out.append(name)
    return out[:limit]


def _uuid(value: Any) -> UUID | None:
    try:
        return UUID(str(value)) if value else None
    except ValueError:
        return None


def _wiki_page(url: str) -> tuple[str, str] | None:
    """Artigo da Wikipédia (pt/en) → (wiki, título). Outra fonte não tem a conferência."""
    parts = urlsplit(str(url or "").strip())
    host = (parts.hostname or "").lower()
    for lang in ("pt", "en"):
        if host in {f"{lang}.wikipedia.org", f"{lang}.m.wikipedia.org"} and parts.path.startswith("/wiki/"):
            title = unquote(parts.path[len("/wiki/"):]).replace("_", " ").strip()
            return (f"{lang}wiki", title) if title else None
    return None


_NUMERO = re.compile(r"\d[\d.]*")


def _numeros(texto: str) -> set[int]:
    """Números escritos pelo usuário ("1500x650", "1.500 px")."""
    out = set()
    for m in _NUMERO.finditer(texto or ""):
        digitos = m.group(0).replace(".", "")
        if digitos.isdigit():
            out.add(int(digitos))
    return out


def _geometria_dita(args: dict, ditos: set[int]) -> dict:
    """Só a geometria que o usuário pediu entra no layout; o resto o código calcula.

    E2E de 30/11: o modelo preenche todo campo opcional. "altura: 0" custou uma
    rodada recusada em 3 de 3 sessões, e na session-97979dee ele inventou
    "altura: 250" para 3 linhas de bandeiras, que saíram com 83 px cada. Zero,
    negativo ou vazio é "não informado". Largura e altura em pixels só valem se o
    número está na mensagem do usuário. Colunas ficam com o modelo: "numa fila só"
    e "em 3 colunas" são do texto.
    """
    out = dict(args)
    for key in ("colunas", "largura", "altura"):
        try:
            n = int(out.get(key))
        except (TypeError, ValueError):
            n = 0
        if n <= 0 or (key != "colunas" and n not in ditos):
            out.pop(key, None)
        else:
            out[key] = n
    for key in ("fundo", "titulo"):
        if not str(out.get(key) or "").strip():
            out.pop(key, None)
    return out


def _layout_mosaico(cfg: Composicao, args: dict, items, base: Layout | None = None) -> Layout:
    """Mosaico: a altura sai das fotos. Só um número dito por ele ("altura") a substitui."""
    values: dict[str, Any] = base.model_dump() if base else {"width": cfg.mosaico_largura, "padding": _MARGEM_MOSAICO}
    for key, field in (("largura", "width"), ("fundo", "background")):
        if args.get(key) not in (None, ""):
            values[field] = args[key]
    if args.get("titulo"):
        values["title"] = str(args["titulo"])[:160]
    if args.get("sem_titulo"):
        values["title"] = None
    natural = altura_do_mosaico(int(values["width"]), items, padding=values["padding"], title=bool(values.get("title")))
    values.update(mode="mosaic", columns=1, height=args.get("altura") or natural)
    return Layout.model_validate(values)


def _layout(
    cfg: Composicao, args: dict, count: int, base: Layout | None = None, auto_columns: bool = True,
    *, rotulos: bool = False, rotulos_mudaram: bool = False,
) -> Layout:
    """Layout pedido. Sem altura explícita, a área da imagem de cada célula sai quadrada
    (5 escudos numa fila de 1500 px = 300 px de altura); numa revisão sem mudança de
    geometria, a altura anterior fica. ``rotulos``: algum item terá rótulo (a célula
    reserva a faixa dele, ``png.altura_automatica``)."""
    count = max(1, count)
    values: dict[str, Any] = base.model_dump() if base else {"width": cfg.default_width}
    if base is None or auto_columns:
        values["columns"] = min(count, cfg.default_columns)
    for key, field in (("colunas", "columns"), ("largura", "width"), ("altura", "height"), ("fundo", "background")):
        if args.get(key) not in (None, ""):
            values[field] = args[key]
    if args.get("titulo"):
        values["title"] = str(args["titulo"])[:160]
    if args.get("sem_titulo"):
        values["title"] = None
    posicao = POSICAO_DO_ROTULO.get(str(args.get("rotulos_posicao") or ""))
    if posicao:
        values["caption_side"] = posicao
    values["columns"] = max(1, min(int(values["columns"]), count))
    geometry = base is None or rotulos_mudaram or any(
        args.get(k) not in (None, "", False) for k in ("colunas", "largura", "titulo", "sem_titulo", "rotulos_posicao")
    )
    geometry = geometry or (base is not None and values["columns"] != base.columns)
    if args.get("altura") in (None, "") and geometry:
        rows = math.ceil(count / values["columns"])
        values["height"] = altura_automatica(
            int(values["width"]), int(values["columns"]), rows, title=bool(values.get("title")),
            captions=values.get("caption_side", "below") if rotulos else None,
        )
    return Layout.model_validate(values)


def _rotulo_no_titulo(args: dict, texto: str, cfg: Composicao) -> dict | None:
    """Ele pediu nome em CADA item e a chamada manda só ``titulo``: recusa e explica."""
    if not str(args.get("titulo") or "").strip() or args.get("rotulos"):
        return None
    try:
        pede = re.search(cfg.pede_rotulos, _fold(texto)) if texto else None
    except re.error:
        logger.warning("[composition] pede_rotulos inválido no neo.toml")
        return None
    if not pede:
        return None
    return _falha(
        "rotulo_no_titulo", False,
        f"Ele pediu nome em cada item ('{pede.group(0)}'): isso é `rotulos=[{{item, texto}}]` (e "
        "`rotulos_posicao='direita'` se ele disse ao lado), não `titulo`. O título é uma linha só em cima "
        "da imagem inteira. Chame de novo com `rotulos`; mande `titulo` só se ele pediu um título.",
    )


def _rotulos_pedidos(args: dict, items, info: dict) -> tuple[dict[str, str], dict | None]:
    """``rotulos`` da tool → {QID: texto}. O item é achado pelo nome (o pedido ou o rótulo
    do Wikidata), como no ``remover``; nome que não está na lista é falha, não silêncio."""
    out: dict[str, str] = {}
    for entrada in args.get("rotulos") or []:
        if isinstance(entrada, dict):
            nome, texto = str(entrada.get("item") or ""), " ".join(str(entrada.get("texto") or "").split())
        else:
            continue
        if not texto:
            continue
        chave = _fold(nome)
        alvo = next((i for i in items if chave in {_fold(i.name), _fold(info.get(i.id, {}).get("nome", ""))}), None)
        if alvo is None:
            atuais = ", ".join(info.get(i.id, {}).get("nome", i.name) for i in items)
            return {}, _falha("rotulo_item_desconhecido", False, f"'{nome}' não está na lista. Itens: {atuais}.")
        out[alvo.id] = texto[:60]
    return out, None


def _aspecto(caminho) -> float:
    """Largura ÷ altura como a foto aparece (a de celular vem deitada, com a rotação no EXIF)."""
    with Image.open(caminho) as foto:
        largura, altura = foto.size
        deitada = foto.getexif().get(0x0112, 1) in (5, 6, 7, 8)
    return altura / largura if deitada else largura / altura


def _pendentes(resolved) -> list[dict[str, Any]]:
    out = []
    for item in resolved:
        if item.estado == "resolvido" and item.fontes:
            continue
        estado = item.estado if item.estado != "resolvido" else "sem_midia"
        candidatos = [{"qid": c.qid, "rotulo": c.label, "descricao": c.description} for c in item.alternativas]
        out.append({"nome": item.nome, "estado": estado, **({"candidatos": candidatos} if candidatos else {})})
    return out


def _view(row, contract: Contract, meta: dict) -> dict[str, Any]:
    info = meta.get("itens_info") or {}
    itens = []
    for item in contract.items:
        first = item.sources[0].media if item.sources else None
        itens.append({
            "nome": info.get(item.id, {}).get("nome", item.name), "rotulo": item.name, "qid": item.id,
            "descricao": info.get(item.id, {}).get("descricao", ""),
            "fonte": first.origem if first else None, "a_conferir": bool(first and first.a_conferir),
            **({"rotulo_na_imagem": item.caption} if item.caption else {}),
        })
    pendentes = meta.get("pendentes") or []
    aguardar = bool(meta.get("aguardar_aprovacao"))
    if pendentes:
        proximo = (
            "Mostre os pendentes ao usuário (com a descrição dos candidatos) e resolva com composicao_ajustar "
            "(escolher ou remover). composicao_montar recusa enquanto houver pendente."
        )
    elif aguardar:
        proximo = (
            "Mostre a lista ao usuário e espere a resposta dele. composicao_montar só vale no próximo turno; "
            "se ele aprovar, chame composicao_montar; se pedir mudança, composicao_ajustar."
        )
    else:
        proximo = "Chame composicao_montar agora, neste turno."
    # O estado da conferência nesta versão: o que entrou num ajuste não "pode faltar" mais.
    lista = _estado_da_lista(meta, contract)
    if lista and lista.get("faltando") and not pendentes:
        proximo = (
            "A conferência da lista acha que podem faltar: " + ", ".join(lista["faltando"][:12]) + ". Os que forem "
            "do grupo pedido entram com composicao_ajustar(adicionar) antes de montar. " + proximo
        )
    layout = contract.layout
    return {
        "ok": True, "operation_id": str(row.id), "versao": row.version, "itens": itens, "pendentes": pendentes,
        "repetidos": meta.get("repetidos") or [],
        "layout": {"largura": layout.width, "altura": layout.height,
                   **({"disposicao": "mosaico"} if layout.mode == "mosaic" else {"colunas": layout.columns}),
                   "fundo": layout.background, "titulo": layout.title,
                   **({"rotulos": {"below": "abaixo", "right": "direita"}[layout.caption_side]}
                      if any(i.caption for i in contract.items) else {})},
        "aceitar_parcial": contract.allow_partial, "aguardar_aprovacao": aguardar,
        "pode_montar": not pendentes, "proximo": proximo,
        **({"lista_fonte": meta["lista_fonte"]} if meta.get("lista_fonte") and not meta.get("ajuste_de") else {}),
        **({"lista": {"conferida": lista["conferida"], "pode_faltar": lista["faltando"]}}
           if lista and not lista.get("livre") else {}),
    }


class CompositionToolExecutor:
    """Executor por requisição: precisa do usuário, da conversa e da mensagem do turno."""

    def __init__(
        self, *, db, store, user_id, session_id, turn_id, contact: str = "",
        client_factory=None, cache=None, cfg: Composicao | None = None,
    ):
        self.db = db
        self.store = store
        self.user_id = user_id
        self.session_id = session_id
        self.turn_id = _uuid(turn_id)
        self.contact = contact
        self.client_factory = client_factory
        self.cache = cache
        self._cfg_override = cfg

    @property
    def cfg(self) -> Composicao:
        return self._cfg_override or ajustes().composicao

    def _client(self):
        if self.client_factory is not None:
            return self.client_factory()
        from .resolver import HttpWikimedia

        return HttpWikimedia(self.cfg, contact=self.contact)

    def _cache(self):
        if self.cache is not None:
            return self.cache
        from .cache import PostgresCache

        return PostgresCache(self.db, self.cfg.cache_dias)

    def _flow(self):
        from .service import CompositionService, ToolFlow

        return ToolFlow(CompositionService(self.db, self.store, self.cfg))

    async def _texto_do_turno(self) -> str:
        """A mensagem do usuário deste turno ("" se não der para ler)."""
        from db.models import ConversationMessage

        turno = _uuid(self.turn_id)
        if turno is None:
            return ""
        try:
            async with self.db.get_session() as tx:
                msg = await tx.get(ConversationMessage, turno)
        except Exception:  # noqa: BLE001 — sem o texto, a decisão fica com o código
            logger.warning("[composition] mensagem do turno ilegível", exc_info=True)
            return ""
        if msg is None or msg.user_id != self.user_id:
            return ""
        return msg.content or ""

    async def _numeros_do_turno(self, texto: str | None = None) -> set[int]:
        """Números da mensagem do usuário deste turno (a evidência da geometria)."""
        return _numeros(await self._texto_do_turno() if texto is None else texto)

    async def execute_tool_call(self, tool_call) -> ToolResult:
        started = time.monotonic()
        args = tool_call.arguments or {}
        try:
            if self.user_id is None or self.session_id is None or self.turn_id is None:
                result = _falha("sem_contexto", False, "A composição precisa do usuário, da conversa e da mensagem do turno.")
            elif not self.cfg.accepts_new(self.user_id):
                result = _falha_de(CompositionError("composition_disabled"))
            elif tool_call.name in ("composicao_propor", "composicao_ajustar"):
                texto = await self._texto_do_turno()
                recusa = _rotulo_no_titulo(args, texto, self.cfg)
                if recusa is not None:
                    result = recusa
                elif tool_call.name == "composicao_propor":
                    result = await self._propor(_geometria_dita(args, await self._numeros_do_turno(texto)))
                else:
                    result = await self._ajustar(_geometria_dita(args, await self._numeros_do_turno(texto)))
            elif tool_call.name == "composicao_montar":
                result = await self._montar(args)
            elif tool_call.name == "composicao_fotos":
                result = await self._fotos(_geometria_dita(args, await self._numeros_do_turno()))
            else:
                result = _falha("tool_desconhecida", False, f"Tool desconhecida: {tool_call.name}.")
        except CompositionError as exc:
            result = _falha_de(exc)
        except ValidationError as exc:
            first = exc.errors()[0] if exc.errors() else {}
            result = _falha(
                "argumento_invalido", False,
                f"Argumento inválido em {'.'.join(map(str, first.get('loc', ())))}: {first.get('msg', exc)}",
            )
        except Exception:  # noqa: BLE001 — falha interna nunca vira pergunta ao usuário
            logger.exception("[composition] %s falhou", tool_call.name)
            result = _falha("falha_interna", False, "Falha interna na composição. Não peça detalhes ao usuário por causa disso.")
        return ToolResult(
            tool_call_id=tool_call.id, name=tool_call.name, result=result,
            execution_time=time.monotonic() - started,
        )

    # ── propor ──────────────────────────────────────────────────────────────
    async def _propor(self, args: dict) -> dict:
        from .resolver import resolve

        cfg = self.cfg
        names = _names(args.get("itens"), limit=cfg.max_items + 1)
        if not names:
            return _falha(
                "itens_vazios", False,
                "Mande os nomes próprios em 'itens': o servidor não monta a lista sozinho. Num conjunto, mande "
                "os que você sabe com o filtro, e ele aponta o que faltar.",
            )
        lista = _tipo_de_lista(args)
        if lista != "conjunto":
            args, lista = await self._herdar_conjunto(args, names, lista)
        if lista == "nomeada":
            # A declaração do modelo é conferida: b92184d3 chamou de "nomeada" os clubes
            # que ele mesmo listou para "todos os clubes brasileiros do Mundial 2025".
            textos = await self._textos_do_usuario()
            escritos = _nomeados(names, textos, cfg.nomeada_min_fracao)
            if textos is not None and len(escritos) < math.ceil(cfg.nomeada_min_fracao * len(names)):
                return _falha(
                    "lista_nao_nomeada", False,
                    f"lista=nomeada vale só para itens que o usuário escreveu, e {len(escritos)} de {len(names)} "
                    "estão nas mensagens dele. Se ele pediu todos (ou os N) de um grupo, mande lista=conjunto com "
                    "filtro (o nome do grupo); se deixou a escolha com você, lista=livre.",
                )
        if lista == "conjunto" and not _names(args.get("filtro")) and not str(args.get("lista_fonte") or "").strip():
            return _falha(
                "conjunto_sem_filtro", False,
                "lista=conjunto precisa de filtro: o nome próprio do grupo ('América do Sul'; 'Copa do Mundo de "
                "Clubes da FIFA de 2025', 'Brasil'). O servidor confere pelo artigo dele quem falta.",
            )
        if len(names) > cfg.max_items:
            raise CompositionError("too_many_items")
        media = MIDIA.get(str(args.get("midia") or ""))
        if media is None:
            raise CompositionError("invalid_media")
        layout = _layout(cfg, args, len(names))
        async with self._client() as client:
            resolution = await resolve(names, media, client, cfg, self._cache())
            usable, repeated, info = [], [], {}
            for item in resolution.itens:
                if item.estado == "resolvido" and item.fontes:
                    if item.qid in info:
                        repeated.append(item.nome)
                        continue
                    info[item.qid] = {"nome": item.nome, "descricao": item.descricao}
                    usable.append(item)
            fonte = None
            if lista == "conjunto" or str(args.get("lista_fonte") or "").strip():
                fonte = await self._lista_fonte(args, usable, resolution.tipo, client)
        conferencia = None
        if fonte is not None or lista == "conjunto":
            fonte = fonte or {}
            conferencia = {
                "grupo": fonte.pop("_grupo", None), "faltando": fonte.pop("_faltando", {}),
                "conferida": bool((fonte.get("filtro") or {}).get("conferido")),
            }
        pendentes = _pendentes(resolution.itens)
        medida = {"requisicoes": resolution.requisicoes, "esperas": resolution.esperas,
                  "recursos": resolution.recursos, "cache": resolution.cache, "ms": resolution.ms}
        if not usable:
            return _falha(
                "nenhum_item_resolvido", True,
                "Nenhum nome virou uma entidade com imagem. Confira os nomes próprios ou pergunte ao usuário.",
                pendentes=pendentes,
            )
        itens_do_contrato = [item.item(media) for item in usable]
        rotulos, falha = _rotulos_pedidos(args, itens_do_contrato, info)
        if falha:
            return falha
        itens_do_contrato = [
            i.model_copy(update={"caption": rotulos[i.id]}) if i.id in rotulos else i for i in itens_do_contrato
        ]
        # Os pendentes reservam lugar: resolvidos depois, entram sem refazer o layout.
        layout = _layout(cfg, args, len(usable) + len(pendentes), rotulos=bool(rotulos))
        contract = Contract(
            items=tuple(itens_do_contrato), layout=layout,
            allow_partial=bool(args.get("aceitar_parcial")),
        )
        meta = {
            "midia": media, "tipo": resolution.tipo, "pendentes": pendentes, "repetidos": repeated,
            "itens_info": info, "aguardar_aprovacao": bool(args.get("aguardar_aprovacao")),
            "colunas_auto": args.get("colunas") in (None, ""), "lista_fonte": fonte or None, "medida": medida,
            "lista": lista, "conferencia_lista": conferencia,
            "filtro": _names(args.get("filtro"), limit=6), "fonte_pedida": str(args.get("lista_fonte") or "").strip(),
        }
        row = await self._flow().create_version(
            self.session_id, self.user_id, self.turn_id, contract=contract,
            name=str(args.get("nome_arquivo") or "composicao.png"), meta=meta,
        )
        return _view(row, contract, meta)

    async def _textos_do_usuario(self) -> list[str] | None:
        """As mensagens mais recentes do usuário nesta conversa (a do turno inclusive)."""
        from sqlmodel import select

        from db.models import ConversationMessage

        try:
            async with self.db.get_session() as tx:
                rows = (await tx.execute(
                    select(ConversationMessage.content)
                    .where(ConversationMessage.session_id == self.session_id,
                           ConversationMessage.user_id == self.user_id, ConversationMessage.role == "user")
                    .order_by(ConversationMessage.created_at.desc()).limit(self.cfg.nomeada_mensagens)
                )).scalars().all()
        except Exception:  # noqa: BLE001 — sem as mensagens, a declaração fica como veio
            logger.warning("[composition] mensagens do usuário ilegíveis", exc_info=True)
            return None
        return [str(text or "") for text in rows]

    async def _herdar_conjunto(self, args: dict, names: list[str], lista: str) -> tuple[dict, str]:
        """Proposta refeita no mesmo turno não larga a conferência: se a anterior era um
        conjunto com itens em comum, a nova também é (session-dda50480: depois de uma
        montagem recusada, o modelo repropôs como "nomeada" e a conferência sumiu)."""
        row, meta = await self._flow().current(self.session_id, self.user_id)
        if row is None or meta.get("turno") != str(self.turn_id) or meta.get("lista") != "conjunto":
            return args, lista
        antes = {_fold(info.get("nome", "")) for info in (meta.get("itens_info") or {}).values()}
        if not antes & {_fold(name) for name in names}:
            return args, lista
        herdado = {**args, "filtro": args.get("filtro") or meta.get("filtro"),
                   "lista_fonte": args.get("lista_fonte") or meta.get("fonte_pedida")}
        return herdado, "conjunto"

    async def _lista_fonte(self, args: dict, usable, kind: str | None, client) -> dict:
        """A conferência da lista é aviso: se ela falhar, a proposta segue sem ela."""
        source = str(args.get("lista_fonte") or "").strip()
        try:
            return await self._conferir_lista(source, args, usable, kind, client)
        except CompositionError as exc:
            logger.warning("[composition] conferência da lista-fonte falhou: %s", exc.code)
            return {"verificada": False, **({"fonte": source} if source else {}),
                    "nota": f"A conferência da lista falhou ({exc.code}); a proposta seguiu sem ela."}

    async def _conferir_lista(self, source: str, args: dict, usable, kind: str | None, client) -> dict:
        """Confere a lista do "todos de X" contra um artigo da Wikipédia.

        O artigo é a ``lista_fonte`` ou, sem ela, o do próprio grupo do filtro: o do nome
        que nenhum item alcança por relação ("Copa do Mundo de Clubes da FIFA de 2025"
        liga os clubes que disputaram) ou o do valor da relação ("América do Sul" liga
        os países). Quando o artigo é o do grupo e nenhuma relação liga os itens, vale o
        tipo deles entre as entidades ligadas."""
        from .resolver import group_articles, resolve_filter

        cfg = self.cfg
        names = _names(args.get("filtro"), limit=6)
        qids = [item.qid for item in usable]
        found, falha_filtro = None, None
        if names and kind:
            try:
                found = await resolve_filter(names, qids, client, cfg, self._cache())
            except CompositionError as exc:
                if not source:
                    raise
                falha_filtro = exc.code
        relacao = found if found is not None and len(found.covered) >= math.ceil(cfg.filtro_min_fracao * len(usable)) else None
        sem_relacao = {"conferido": False, "itens_com_a_relacao": f"{len(found.covered) if found else 0}/{len(usable)}"}
        page_needed = bool(source)
        if source:
            page = _wiki_page(source)
            if page is None:
                return {"verificada": False, "fonte": source,
                        "nota": "Só artigo da Wikipédia (pt ou en) tem a conferência da lista."}
            wiki, title = page
            grupo = (relacao and ", ".join(c.label or c.qid for c in relacao.values.values())) or title
            # Nenhum item alcança o filtro: o filtro é o grupo, e a fonte é a lista dele.
            do_grupo = not names or found is None or set(found.unresolved) == set(names)
        else:
            soltos = names if found is None else found.unresolved
            if not soltos and relacao is None:
                return {"verificada": False, "filtro": sem_relacao,
                        "nota": f"Nenhuma relação liga a maioria dos itens a {', '.join(names)}: o que falta não foi conferido."}
            chosen = [] if soltos else [c.qid for c in relacao.values.values()]
            # O artigo precisa ligar a maioria dos itens: é o que prova que é o do grupo,
            # sobretudo quando ele veio da busca de texto.
            need = math.ceil(cfg.filtro_min_fracao * len(usable))
            achado, testados = None, 0
            async for candidate in group_articles(soltos, client, cfg, self._cache(), qids=chosen):
                links = await client.page_links(candidate[0], candidate[1])
                testados += 1
                if len(set(qids) & set(links)) >= need:
                    achado = candidate, links
                    break
                if testados > cfg.lista_artigos_max:
                    break
            if achado is None:
                return {"verificada": False,
                        "nota": "Não achei na Wikipédia um artigo do grupo que ligue os itens; "
                                "com lista_fonte a lista é conferida."}
            (wiki, title, grupo), linked = achado
            source, do_grupo = _wiki_url(wiki, title), bool(soltos)
        if page_needed:
            linked = await client.page_links(wiki, title)
        if not linked:
            return {"verificada": False, "fonte": source, "nota": "O artigo não foi encontrado ou não liga a nada."}
        linked_set = set(linked)
        out: dict[str, Any] = {
            "verificada": True, "fonte": source, "_grupo": grupo,
            "fora_da_fonte": [item.rotulo for item in usable if item.qid not in linked_set],
        }
        if falha_filtro:
            out["filtro"] = {"conferido": False, "motivo": falha_filtro}
            out["nota"] = f"A conferência do que falta falhou ({falha_filtro}); o fora_da_fonte vale."
            return out
        if not kind:
            out["nota"] = "Os itens não têm um tipo comum: o que falta não foi conferido."
            return out
        if relacao is None and not do_grupo:
            if names:
                out["filtro"] = sem_relacao
                out["nota"] = f"Nenhuma relação liga a maioria dos itens a {', '.join(names)}: o que falta não foi conferido."
            return out
        try:
            return await self._conferir_membros(out, relacao, usable, kind, linked, client)
        except CompositionError as exc:
            # O que já foi conferido (fora_da_fonte) fica; só o filtro diz que não foi.
            logger.warning("[composition] filtro da lista-fonte falhou: %s", exc.code)
            out["filtro"] = {"conferido": False, "motivo": exc.code}
            out["nota"] = f"A conferência do que falta falhou ({exc.code}); o fora_da_fonte vale."
            return out

    async def _conferir_membros(self, out: dict, relacao, usable, kind: str, linked: list[str], client) -> dict:
        from .resolver import list_kinds

        qids = [item.qid for item in usable]
        kinds = await list_kinds(qids, client, self.cfg, self._cache()) or [kind]
        if relacao is not None:
            members = await client.members(linked, kinds, relacao.path, [c.qid for c in relacao.values.values()])
        else:
            members = await client.members(linked, kinds, (), [])
        have = set(qids)
        faltando = {qid: label or qid for qid, label in members.items() if qid not in have}
        if len(faltando) > self.cfg.lista_faltando_max:
            # Medido ao vivo em 30/11: o artigo do Mundial 2025 liga 34 clubes. Ou o grupo
            # não cabe numa composição, ou o artigo liga mais do que o grupo.
            out["filtro"] = {"conferido": False, "ligadas_do_tipo": len(members)}
            out["nota"] = (
                f"O artigo liga mais {len(faltando)} do mesmo tipo além dos itens: ou o grupo passa do que cabe "
                f"numa composição ({self.cfg.max_items}), ou o artigo não é só a lista dele. O que falta não foi apontado."
            )
            return out
        out["possivelmente_faltando"] = list(faltando.values())
        out["_faltando"] = faltando
        if relacao is None:
            out["filtro"] = {"conferido": True, "relacao": "ligadas pelo artigo do grupo",
                             "itens_no_artigo": f"{len(have & set(linked))}/{len(usable)}"}
            return out
        out["fora_do_filtro"] = [item.rotulo for item in usable if item.qid not in relacao.covered]
        out["filtro"] = {
            "conferido": True, "relacao": "/".join(relacao.path),
            "valores": [c.label or c.qid for c in relacao.values.values()],
            "itens_com_a_relacao": f"{len(relacao.covered)}/{len(usable)}",
        }
        if relacao.unresolved:
            out["filtro"]["nao_conferidos"] = relacao.unresolved
        return out

    # ── ajustar ─────────────────────────────────────────────────────────────
    async def _ajustar(self, args: dict) -> dict:
        from .resolver import resolve, resolve_entities

        cfg = self.cfg
        flow = self._flow()
        row, meta = await flow.current(self.session_id, self.user_id, _uuid(args.get("operation_id")))
        if row is None:
            return _falha("sem_composicao", False, "Não há composição nesta conversa. Use composicao_propor.")
        contract = Contract.model_validate(row.contract)
        media = meta.get("midia") or contract.items[0].media
        items = list(contract.items)
        pending = [dict(p) for p in meta.get("pendentes") or []]
        info = dict(meta.get("itens_info") or {})
        changed = False

        antes = {i.id for i in items}
        for name in _names(args.get("remover")):
            key = _fold(name)
            before = len(items) + len(pending)
            items = [i for i in items if key not in {_fold(i.name), _fold(info.get(i.id, {}).get("nome", ""))}]
            pending = [p for p in pending if _fold(p["nome"]) != key]
            if len(items) + len(pending) == before:
                atuais = ", ".join([i.name for i in items] + [p["nome"] for p in pending])
                return _falha("item_desconhecido", False, f"'{name}' não está na lista. Itens: {atuais}.")
            changed = True

        choices = []
        for choice in args.get("escolher") or []:
            name, qid = str((choice or {}).get("nome") or ""), str((choice or {}).get("qid") or "").strip()
            target = next((p for p in pending if _fold(p["nome"]) == _fold(name)), None)
            if target is None:
                return _falha("pendente_desconhecido", False, f"'{name}' não é um pendente desta composição.")
            options = {c["qid"] for c in target.get("candidatos", [])}
            if qid not in options:
                return _falha(
                    "escolha_fora_dos_candidatos", False,
                    f"{qid} não está entre os candidatos de '{name}': {', '.join(sorted(options)) or 'nenhum'}.",
                )
            choices.append((target["nome"], qid))
            pending.remove(target)

        added = _names(args.get("adicionar"))
        if choices or added:
            async with self._client() as client:
                fresh = []
                if choices:
                    fresh += await resolve_entities(choices, media, client, cfg, self._cache())
                if added:
                    fresh += (await resolve(added, media, client, cfg, self._cache(), kind_hint=meta.get("tipo"))).itens
            have = {i.id for i in items}
            for item in fresh:
                if item.estado == "resolvido" and item.fontes and item.qid not in have:
                    items.append(item.item(media))
                    info[item.qid] = {"nome": item.nome, "descricao": item.descricao}
                    have.add(item.qid)
            pending += _pendentes(fresh)
            changed = True

        layout_args = {
            k: args.get(k) for k in ("colunas", "largura", "altura", "fundo", "titulo", "sem_titulo", "rotulos_posicao")
        }
        auto_columns = bool(meta.get("colunas_auto", True)) and args.get("colunas") in (None, "")
        if any(v not in (None, "", False) for v in layout_args.values()):
            changed = True
        if not items:
            return _falha("lista_vazia", True, "A lista ficaria vazia. Pergunte ao usuário quais itens ficam.")
        tinha_rotulos = any(i.caption for i in items)
        if args.get("sem_rotulos"):
            items = [i.model_copy(update={"caption": None}) for i in items]
        rotulos, falha = _rotulos_pedidos(args, items, info)
        if falha:
            return falha
        items = [i.model_copy(update={"caption": rotulos[i.id]}) if i.id in rotulos else i for i in items]
        tem_rotulos = any(i.caption for i in items)
        rotulos_mudaram = bool(rotulos) or bool(args.get("sem_rotulos")) or tinha_rotulos != tem_rotulos
        changed = changed or rotulos_mudaram
        modo = DISPOSICAO.get(str(args.get("disposicao") or ""), contract.layout.mode)
        if args.get("colunas"):
            modo = "grid"
        changed = changed or modo != contract.layout.mode
        if modo == "mosaic":
            layout = _layout_mosaico(cfg, layout_args, items, base=contract.layout)
        else:
            # Vindo do mosaico, a grade nasce do zero: as medidas dele não valem para ela.
            base = contract.layout if contract.layout.mode == "grid" else None
            if base is None:
                layout_args = {"fundo": contract.layout.background, "titulo": contract.layout.title,
                               **{k: v for k, v in layout_args.items() if v not in (None, "")}}
            layout = _layout(
                cfg, layout_args, len(items) + len(pending), base=base, auto_columns=auto_columns,
                rotulos=tem_rotulos, rotulos_mudaram=tinha_rotulos != tem_rotulos,
            )
        allow_partial = contract.allow_partial or bool(args.get("aceitar_parcial"))
        changed = changed or allow_partial != contract.allow_partial or bool(args.get("aguardar_aprovacao"))
        if not changed:
            return _falha("nada_mudou", False, "Nenhuma mudança pedida. Para gerar a imagem, chame composicao_montar.")
        reference = {}
        if row.file_id and (row.result or {}).get("receipt"):
            reference = {"reference_id": row.file_id, "reference_sha256": row.result["receipt"]["sha256"],
                         "replace_reference": True}
        new_contract = Contract(items=tuple(items), layout=layout, allow_partial=allow_partial, **reference)
        # O que o usuário tirou não volta como "pode faltar" na conferência da lista.
        excluidos = set(meta.get("lista_excluidos") or ()) | (antes - {i.id for i in items})
        new_meta = {
            **meta, "pendentes": pending, "itens_info": info, "colunas_auto": auto_columns,
            "aguardar_aprovacao": bool(args.get("aguardar_aprovacao")), "ajuste_de": str(row.id), "repetidos": [],
            "lista_excluidos": sorted(excluidos),
        }
        new_row = await flow.create_version(
            self.session_id, self.user_id, self.turn_id, contract=new_contract, name=row.name, meta=new_meta,
            attachment_ids=[s.file_id for i in items for s in i.sources if s.file_id],
        )
        return _view(new_row, new_contract, new_meta)

    # ── fotos que já estão na conversa ──────────────────────────────────────
    async def _escolhidas(self, args: dict) -> tuple[list[tuple[str, str]], dict | None]:
        """[(file_id, nome)] do pedido, na ordem. A lista da busca vem do livro dela, não do modelo."""
        fotos: list[tuple[str, str]] = []
        if args.get("ultima_busca"):
            from core.lote.livro import ENTREGUE, dobrar
            from core.lote.servico import ultima_busca

            itens = await ultima_busca(self.db, self.session_id, self.user_id)
            if itens is None:
                return [], _falha(
                    "sem_busca", False,
                    "Esta conversa não tem busca por item. Mande as fotos em 'arquivos', com o file_id de cada uma.",
                )
            if any(not i.terminal for i in itens):
                return [], _falha(
                    "busca_em_andamento", False,
                    "A busca por item ainda está rodando. Diga que a imagem sai quando ela terminar.",
                )
            prontos = {dobrar(i.nome): i for i in itens if i.estado == ENTREGUE}
            so = _names(args.get("so"), limit=len(itens) + 1)
            # Nome que não bate é recusa: pular calado é entregar 6 de 20.
            fora = [nome for nome in so if dobrar(nome) not in prontos]
            if fora:
                return [], _falha(
                    "foto_desconhecida", False,
                    f"Não há foto de {', '.join(fora)} na última busca. As que existem: "
                    + ", ".join(i.nome for i in prontos.values()) + ".",
                )
            escolhidos = [prontos[dobrar(nome)] for nome in so] or list(prontos.values())
            fotos += [(str(i.resultado["file_id"]), i.nome) for i in escolhidos]
        for arquivo in args.get("arquivos") or []:
            if isinstance(arquivo, str):
                arquivo = {"file_id": arquivo}
            if isinstance(arquivo, dict) and str(arquivo.get("file_id") or "").strip():
                fotos.append((str(arquivo["file_id"]).strip(), " ".join(str(arquivo.get("nome") or "").split())))
        if not fotos:
            return [], _falha(
                "sem_fotos", False,
                "Diga quais fotos: ultima_busca=true para as da última busca por item, ou arquivos=[{file_id, nome}].",
            )
        unicas: dict[str, tuple[str, str]] = {}
        for fid, nome in fotos:
            unicas.setdefault(fid.casefold(), (fid, nome))
        return list(unicas.values()), None

    async def _fotos(self, args: dict) -> dict:
        cfg = self.cfg
        fotos, falha = await self._escolhidas(args)
        if falha:
            return falha
        if len(fotos) > cfg.arquivos_max:
            raise CompositionError("too_many_items")
        items, info, ruins, vistos, repetidas = [], {}, [], set(), []
        for fid, nome in fotos:
            entry = await self.store.get(fid) if _uuid(fid) else None
            if entry is not None and entry.user_id is None:
                # O anexo e o file_save podem entrar sem dono; só preenche o que está vazio.
                await self.store.assign_owner(entry.id, user_id=self.user_id, session_id=self.session_id)
                entry = await self.store.get(fid)
            if entry is None or entry.status != "available" or entry.user_id != self.user_id:
                ruins.append(f"{nome or fid} (não está no catálogo)")
                continue
            rotulo = nome or entry.name.rsplit(".", 1)[0]
            if entry.sha256 in vistos:
                repetidas.append(rotulo)
                continue
            try:
                aspecto = await asyncio.to_thread(_aspecto, self.store.blob_path(entry.sha256))
            except (OSError, UnidentifiedImageError, Image.DecompressionBombError, ZeroDivisionError):
                ruins.append(f"{rotulo} (não é uma imagem que dê para abrir)")
                continue
            vistos.add(entry.sha256)
            item_id = f"arquivo:{entry.id}"
            info[item_id] = {"nome": rotulo, "descricao": ""}
            items.append(Item(
                id=item_id, name=rotulo[:160], sources=(Source(file_id=entry.id),), aspect=aspecto,
                caption=nome[:60] if nome and not args.get("sem_rotulos") else None,
            ))
        if ruins:
            return _falha(
                "foto_indisponivel", False,
                f"{len(ruins)} de {len(fotos)} não dá para usar: {'; '.join(ruins)}. Confira o file_id no registro de "
                "arquivos da conversa. Se a foto não existe mais, diga a ele e chame de novo sem ela.",
            )
        # Coluna pedida é grade: no mosaico quem decide a linha é a proporção das fotos.
        mosaico = args.get("disposicao") != "grade" and not args.get("colunas")
        com_nome = any(i.caption for i in items)
        layout = (
            _layout_mosaico(cfg, args, items) if mosaico
            else _layout(cfg, args, len(items), rotulos=com_nome)
        )
        contract = Contract(items=tuple(items), layout=layout)
        meta = {
            "midia": "image", "tipo": None, "pendentes": [], "repetidos": repetidas, "itens_info": info,
            "aguardar_aprovacao": False, "colunas_auto": not args.get("colunas"), "lista": "fotos",
        }
        await self._flow().create_version(
            self.session_id, self.user_id, self.turn_id, contract=contract,
            name=str(args.get("nome_arquivo") or "fotos.png"), meta=meta,
            attachment_ids=[i.sources[0].file_id for i in items],
        )
        out = await self._montar({})
        if repetidas:
            out["repetidas"] = repetidas
        if out.get("ok"):
            out["proximo"] = (
                "A imagem e a contagem entram na resposta pelo código; escreva uma ou duas frases. As fotos soltas "
                "não vão junto. Só se ele pediu as duas coisas, escreva `[[IMAGE:file:<file_id>|nome]]` de cada uma."
            )
        return out

    # ── montar ──────────────────────────────────────────────────────────────
    async def _montar(self, args: dict) -> dict:
        result = await self._flow().mount(
            self.session_id, self.user_id, self.turn_id, _uuid(args.get("operation_id")),
            allow_partial=bool(args.get("aceitar_parcial")), retry=bool(args.get("tentar_faltantes")),
        )
        reason = result.get("reason")
        if result["state"] == "running":
            return _falha("em_andamento", False, "A montagem desta composição já está rodando. Espere o resultado.")
        if reason == "awaiting_approval":
            return _falha(
                "aguardando_aprovacao", True,
                "O usuário pediu para aprovar a lista antes: mostre a lista e espere a resposta dele. "
                "composicao_montar só vale no turno seguinte.",
            )
        if reason == "pending_items":
            return _falha(
                "itens_pendentes", True,
                "Há pendentes na lista: resolva com composicao_ajustar (escolher ou remover) antes de montar.",
                pendentes=result.get("pendentes") or [],
            )
        if reason == "superseded":
            return _falha(
                "versao_substituida", False,
                "Essa versão foi substituída por uma mais nova. Use a vigente (sem operation_id).",
                vigente=result.get("current"),
            )
        if reason == "operation_not_found":
            return _falha("sem_composicao", False, "Não há composição nesta conversa. Use composicao_propor.")
        lista = None
        if result.get("operation_id") and result["state"] in {"complete", "partial"}:
            row, meta = await self._flow().current(self.session_id, self.user_id, _uuid(result["operation_id"]))
            if row is not None:
                lista = _estado_da_lista(meta, Contract.model_validate(row.contract))
        text, _ = outcome_reply(result, lista)
        state = result["state"]
        failures = {key: codes[-3:] for key, codes in (result.get("failures") or {}).items()}
        out = {
            "ok": state in {"complete", "partial"}, "estado": state,
            "presentes": result.get("present", []), "faltam": result.get("missing", []),
            "operation_id": result.get("operation_id"), "versao": result.get("version"),
            "file_id": result.get("file_id"), "name": result.get("name"), "size_bytes": result.get("size_bytes"),
            "versao_de": result.get("versao_de"), "falhas": failures,
            "texto_do_estado": text, "precisa_do_usuario": bool(result.get("missing")) and not result.get("file_id"),
            # F4: o laço garante este texto na resposta, mesmo que o modelo o omita; cada
            # trecho leva os seus fatos, e a paráfrase que os traz não ganha o trecho repetido.
            "desfecho": outcome_desfecho(result, lista),
        }
        if result.get("file_id") and result.get("operation_id"):
            row, _ = await self._flow().current(self.session_id, self.user_id, _uuid(result["operation_id"]))
            usados = [
                str(s.file_id) for i in (Contract.model_validate(row.contract).items if row else ())
                for s in i.sources if s.file_id
            ]
            if usados:
                out["arquivos_usados"] = usados
        if reason:
            out["motivo"] = reason
        if result.get("missing") and not result.get("file_id"):
            out["mensagem"] = (
                "Faltaram itens e nada foi publicado. Diga quais faltaram e pergunte se ele aceita a versão parcial "
                "(composicao_montar com aceitar_parcial) ou quer tentar de novo (tentar_faltantes)."
            )
        return out


async def bloco_para_o_cerebro(db, store, session_id, user_id) -> str:
    """Estado da composição desta conversa, lido do banco a cada turno.

    O cérebro não precisa lembrar operation_id, versão nem o que faltou: o bloco
    diz, e as tools usam a versão vigente quando o id é omitido.
    """
    if db is None or session_id is None or user_id is None:
        return ""
    cfg = ajustes().composicao
    if not cfg.accepts_new(user_id):
        return ""
    from .service import CompositionService, ToolFlow

    try:
        row, meta = await ToolFlow(CompositionService(db, store, cfg)).current(session_id, user_id)
    except Exception as exc:  # noqa: BLE001 — sem o bloco o turno segue (tabela ainda sem migração)
        logger.debug("[composition] bloco indisponível: %s", exc)
        return ""
    if row is None:
        return ""
    try:
        contract = Contract.model_validate(row.contract)
    except ValidationError:
        return ""
    result = row.result or {}
    lines = [
        "## Composição desta conversa (tools composicao_*)",
        f"Versão {row.version} · estado {row.state} · operation_id {row.id}",
        f"Itens ({len(contract.items)}): " + ", ".join(plain(item.name) for item in contract.items),
    ]
    if meta.get("pendentes"):
        lines.append("Pendentes: " + ", ".join(f"{plain(p['nome'])} ({p['estado']})" for p in meta["pendentes"]))
    if result.get("missing"):
        lines.append("Faltaram na última montagem: " + ", ".join(map(plain, result["missing"])))
    if row.file_id:
        lines.append(f"Imagem publicada: file_id {row.file_id}")
    lista = _estado_da_lista(meta, contract)
    if lista is not None and not lista.get("livre"):
        grupo = plain(lista.get("grupo") or "o grupo")
        if not lista["conferida"]:
            lines.append("Lista do grupo: não conferida.")
        elif lista["faltando"]:
            lines.append(f"Lista de {grupo}: pode faltar " + ", ".join(map(plain, lista["faltando"][:8])))
        else:
            lines.append(f"Lista de {grupo}: conferida, nada faltando.")
    if row.state == "pending" and meta.get("aguardar_aprovacao"):
        lines.append(
            "A lista foi mostrada para aprovação. Se o usuário aprovou, chame composicao_montar; "
            "se pediu mudança, composicao_ajustar."
        )
    elif row.state == "pending":
        lines.append("Pronta para composicao_montar." if not meta.get("pendentes") else "Resolva os pendentes com composicao_ajustar.")
    elif row.state == "partial" and not row.file_id:
        lines.append(
            "Incompleta e nada publicado: com autorização, composicao_montar(aceitar_parcial=true); "
            "para tentar de novo os faltantes, composicao_montar(tentar_faltantes=true)."
        )
    elif row.state in {"complete", "partial"}:
        lines.append("Para mudar esta imagem: composicao_ajustar. Composição nova: composicao_propor.")
    elif row.state == "blocked":
        lines.append(f"A última montagem falhou ({result.get('reason', 'sem motivo')}). composicao_montar tenta de novo.")
    return "\n".join(lines)[:900]
