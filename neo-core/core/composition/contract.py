"""Contrato versionado para composições de itens identificáveis."""
from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Identity = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
Color = Annotated[str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$")]
#: Rótulo desenhado junto do item ("Brasão", "Bandeira"): curto, cabe na célula.
Caption = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def entity_url(qid: str) -> str:
    """Registro público da entidade; é a origem gravada em cada fonte resolvida."""
    return f"https://www.wikidata.org/wiki/Special:EntityData/{qid}.json"


MediaOrigin = Literal[
    "P154", "P94", "P41", "P18", "enwiki_nao_livre", "ptwiki_nao_livre", "enwiki", "ptwiki",
]


class MediaRef(ContractModel):
    """Mídia escolhida pelo resolvedor a partir da entidade (core/composition/resolver.py).

    A prova é a cadeia QID → propriedade ou artigo ligado por sitelink → arquivo.
    ``a_conferir`` marca a imagem que não veio de uma fonte própria do tipo pedido
    (a imagem principal de um artigo pode ser a foto da sede, e não o logo).
    """

    url: Annotated[str, StringConstraints(max_length=2048)]
    arquivo: Annotated[str, StringConstraints(min_length=1, max_length=512)]
    origem: MediaOrigin
    livre: bool
    a_conferir: bool = False


class Source(ContractModel):
    record_url: Annotated[str, StringConstraints(max_length=2048)] | None = None
    file_id: UUID | None = None
    media: MediaRef | None = None

    @model_validator(mode="after")
    def one_source(self):
        if bool(self.record_url) == bool(self.file_id):
            raise ValueError("indique uma página de entidade ou um arquivo do catálogo")
        if self.media and not self.record_url:
            raise ValueError("a mídia resolvida exige a entidade de origem")
        return self


class Item(ContractModel):
    id: Identity
    name: Label
    media: Literal["image", "logo", "flag", "coat"] = "image"
    sources: tuple[Source, ...] = ()
    caption: Caption | None = None
    #: Largura ÷ altura da foto, medida no arquivo. Só o mosaico usa; sem ela, quadrada.
    aspect: float | None = Field(default=None, gt=0)


class Layout(ContractModel):
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    columns: int = Field(gt=0)
    padding: int = Field(default=16, ge=0)
    background: Color = "#ffffff"
    title: Label | None = None
    #: Onde fica o rótulo dos itens que têm ``caption`` (caso 89ff536d, "os nomes ao lado").
    caption_side: Literal["below", "right"] = "below"
    #: ``mosaic``: linhas de altura variável, cada célula na proporção da sua foto
    #: (``columns`` não vale). Feito para foto: nada é cortado e não sobra buraco.
    mode: Literal["grid", "mosaic"] = "grid"


class Contract(ContractModel):
    schema_version: Literal[1] = 1
    items: tuple[Item, ...] = Field(min_length=1)
    layout: Layout
    selection: Literal["explicit", "all", "one_per_group", "sample"] = "explicit"
    selection_source: str | None = None
    selection_edition: Label | None = None
    selection_groups: tuple[Label, ...] = ()
    selection_sha256: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")] | None = None
    empty_groups: tuple[Label, ...] = ()
    allow_partial: bool = False
    allow_duplicate_images: bool = False
    reference_id: UUID | None = None
    reference_sha256: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")] | None = None
    replace_reference: bool = False

    @model_validator(mode="after")
    def validate_identity(self):
        if len({item.id for item in self.items}) != len(self.items):
            raise ValueError("os itens precisam ter IDs distintos")
        for item in self.items:
            for source in item.sources:
                if source.media and source.record_url != entity_url(item.id):
                    raise ValueError("a mídia resolvida precisa vir da entidade do próprio item")
        if bool(self.reference_id) != bool(self.reference_sha256):
            raise ValueError("a referência exige ID e hash")
        if self.replace_reference and self.reference_id is None:
            raise ValueError("a substituição exige uma referência")
        if self.selection != "explicit" and not all(
            (self.selection_source, self.selection_edition, self.selection_sha256)
        ):
            raise ValueError("essa seleção exige fonte, edição e hash")
        return self


class RosterEntry(ContractModel):
    item: Item
    group: Label


def select_all(entries: tuple[RosterEntry, ...], groups: tuple[str, ...]):
    """Aplica o filtro sobre uma lista estruturada da edição ou catálogo."""
    by_group: dict[str, list[Item]] = {}
    for entry in entries:
        by_group.setdefault(entry.group.casefold(), []).append(entry.item)
    keys = {group.casefold(): group for group in groups}
    return (
        tuple(item for key in keys for item in by_group.get(key, [])),
        tuple(group for key, group in keys.items() if key not in by_group),
    )
