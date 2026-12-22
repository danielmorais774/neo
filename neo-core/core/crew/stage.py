"""Etapa de planejamento da Oficina: estado versionado, escritas idempotentes e aprovação por hash.

O estado da deliberação pertence à orquestração (P1 de pln_20261216_wqba). Nada aqui é reconstruído do
chat, de resumo feito por modelo ou da memória dos bots. Os bloqueios são decididos em código (P6): parecer
obrigatório ausente, achado bloqueante aberto, revisão mudada, critério sem verificação e carta sem aprovação.

Toda transição trava a linha da etapa (`SELECT … FOR UPDATE`) e roda numa transação só. Um reinício no meio
de uma transição não deixa meio estado: ou a transação inteira entrou, ou nada entrou, e o reenvio com a mesma
chave devolve o resultado anterior.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import re
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy import text


from core.crew import threads
from core.crew.store import TaskConflict
from shared.ajustes import ajustes

Texto = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
Curto = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=400)]
CriterioId = Annotated[str, StringConstraints(pattern=r"^C[0-9]{1,3}$")]
Gravidade = Literal["bloqueante", "alta", "media", "baixa"]
MotivoRecusa = Literal["falso_positivo", "risco_aceito", "duplicata", "fora_do_escopo"]
ItemKind = Literal["proposta", "replica", "achado", "resposta", "conferencia", "parecer"]
FINAIS = ("aprovada", "cancelada")
ABERTOS = ("aberto", "respondido")
# O que cada tipo de item pode apontar em `responde_a`.
RESPONDE = {"resposta": "achado", "replica": "proposta"}


class StageBlocked(TaskConflict):
    """A aprovação foi recusada por bloqueios decididos em código."""

    def __init__(self, blockers: list[dict]) -> None:
        super().__init__("A etapa tem bloqueios: " + "; ".join(item["message"] for item in blockers))
        self.blockers = blockers


class Conceito(BaseModel):
    model_config = ConfigDict(extra="forbid")
    termo: Curto
    definicao: Texto


class Criterio(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: CriterioId
    texto: Texto
    # Como o critério será conferido: teste, medição ou leitura do código. Vazio bloqueia a aprovação.
    verificacao: str = Field(default="", max_length=1000)


class Carta(BaseModel):
    """Objetivo, conceitos, regras de negócio, exclusões e critérios numerados (E0)."""

    model_config = ConfigDict(extra="forbid")
    objetivo: Texto
    conceitos: list[Conceito] = Field(default_factory=list, max_length=40)
    regras: list[Texto] = Field(default_factory=list, max_length=40)
    exclusoes: list[Texto] = Field(default_factory=list, max_length=40)
    criterios: list[Criterio] = Field(default_factory=list, max_length=40)
    duvidas: list[Texto] = Field(default_factory=list, max_length=40)

    @model_validator(mode="after")
    def unique_criteria(self) -> Carta:
        ids = [item.id for item in self.criterios]
        if len(set(ids)) != len(ids):
            raise ValueError("Cada critério precisa de um número próprio.")
        return self


class RequiredStep(BaseModel):
    """Parecer obrigatório: um item deste passo, deste bot, na etapa."""

    model_config = ConfigDict(extra="forbid")
    step: Curto
    author_bot_id: UUID
    label: str = Field(default="", max_length=80)


class ItemIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    kind: ItemKind
    body: str = Field(default="", max_length=40_000)
    padrao: str | None = Field(default=None, max_length=200)
    alvo: str | None = Field(default=None, max_length=400)
    gravidade: Gravidade | None = None
    evidencia: str | None = Field(default=None, max_length=4000)
    criterio: CriterioId | None = None
    responde_a: UUID | None = None

    @model_validator(mode="after")
    def shape(self) -> ItemIn:
        if self.kind == "achado" and not (self.alvo and self.evidencia and self.gravidade):
            raise ValueError("Achado sem alvo, evidência ou gravidade é recusado.")
        if self.kind == "resposta" and self.responde_a is None:
            raise ValueError("A resposta precisa apontar o achado.")
        if self.responde_a is not None and self.kind not in RESPONDE:
            raise ValueError("Só a resposta e a réplica apontam outro item.")
        if self.kind != "achado" and not self.body:
            raise ValueError("O item precisa de conteúdo.")
        return self


class Prova(BaseModel):
    """Prova posterior de um achado aceito (§6 do plano da etapa, D11 da memória dos bots).

    Só três formas contam: teste que falha antes e passa depois num commit identificado, medição comparável antes e
    depois pelo mesmo método, ou falha registrada no Zion e verificada. Recusa, consenso ou aprovação não são prova.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    tipo: Literal["teste", "medicao", "falha"]
    # Teste: o identificador do teste (arquivo::função). Medição: onde foi medida. Falha: o fai_ do Zion.
    teste: str | None = Field(default=None, min_length=1, max_length=300)
    referencia: str | None = Field(default=None, min_length=1, max_length=300)
    commit: str | None = Field(default=None, pattern=r"^[0-9a-f]{7,40}$")
    antes: str = Field(default="", max_length=300)
    depois: str = Field(default="", max_length=300)
    metodo: str = Field(default="", max_length=600)

    @model_validator(mode="after")
    def shape(self) -> Prova:
        if self.tipo == "teste" and not (self.teste and self.commit and self.antes == "falha"
                                         and self.depois == "passa"):
            raise ValueError("A prova por teste precisa do teste, do commit e de falha antes e passa depois.")
        if self.tipo == "medicao" and not (self.referencia and self.metodo and self.antes and self.depois
                                           and self.antes != self.depois):
            raise ValueError("A prova por medição precisa da referência, do método e de valores comparáveis antes "
                             "e depois.")
        if self.tipo == "falha" and not (self.referencia and _FALHA.fullmatch(self.referencia)):
            raise ValueError("A prova por falha precisa do identificador fai_ do Zion.")
        return self


_FALHA = re.compile(r"fai_[0-9]{8}_[a-z0-9]{4}")


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def revision_hash(carta: dict, proposta: str) -> str:
    return hashlib.sha256(_canonical({"carta": carta, "proposta": proposta}).encode()).hexdigest()


def carta_hash(carta: dict) -> str:
    return hashlib.sha256(_canonical(carta).encode()).hexdigest()


def carta_markdown(carta: dict) -> str:
    """A carta como texto estável, para a diferença entre revisões."""
    lines = [f"# Objetivo", carta.get("objetivo", ""), "", "# Conceitos"]
    lines += [f"- {item['termo']}: {item['definicao']}" for item in carta.get("conceitos", [])]
    lines += ["", "# Regras"] + [f"- {item}" for item in carta.get("regras", [])]
    lines += ["", "# Exclusões"] + [f"- {item}" for item in carta.get("exclusoes", [])]
    lines += ["", "# Critérios"]
    lines += [f"- {item['id']}: {item['texto']} (verificação: {item.get('verificacao') or '—'})"
              for item in carta.get("criterios", [])]
    lines += ["", "# Dúvidas"] + [f"- {item}" for item in carta.get("duvidas", [])]
    return "\n".join(lines)


_STAGE = """id, root_id, room_id, thread_id, domain, title, plan_path, plan_record, status, blocked_reason, revision, revision_hash,
    carta_hash, required_steps, papeis, version, created_at, updated_at"""
_ITEM = """id, kind, author_bot_id, step, born_in_revision, write_key, position, body, padrao, alvo, gravidade,
    evidencia, criterio, responde_a, status, motivo_recusa, resolved_in_revision, prova, version, created_at,
    updated_at"""


class StageStore:
    def __init__(self, db: Any, user_id: UUID) -> None:
        self.db = db
        self.user = {"user_id": user_id}

    async def _before_commit(self, session, operation: str) -> None:
        """Ponto de teste: um reinício aqui não pode deixar meio estado."""

    # ── leitura ───────────────────────────────────────────────────────────
    async def stages(self, room_id: UUID, thread_id: UUID | None = None) -> list[dict]:
        async with self.db.get_session() as session:
            thread = await threads.resolve(session, self.user, room_id, thread_id)
            rows = await session.execute(text(f"""
                SELECT {_STAGE} FROM crew_stage WHERE user_id = :user_id AND room_id = :room AND thread_id = :thread
                ORDER BY created_at DESC
            """), {**self.user, "room": room_id, "thread": thread["id"]})
            return [dict(row) for row in rows.mappings()]

    async def get(self, stage_id: UUID) -> dict | None:
        async with self.db.get_session() as session:
            stage = await self._stage(session, stage_id)
            if stage is None:
                return None
            return await self._details(session, stage)

    async def diff(self, stage_id: UUID, start: int, end: int) -> dict:
        async with self.db.get_session() as session:
            rows = {row["revision"]: row for row in (await session.execute(text("""
                SELECT revision, hash, carta, proposta FROM crew_stage_revision
                WHERE user_id = :user_id AND stage_id = :stage AND revision = ANY(CAST(:revisions AS integer[]))
            """), {**self.user, "stage": stage_id, "revisions": [start, end]})).mappings()}
        if start not in rows or end not in rows:
            raise LookupError("Revisão não encontrada.")
        before, after = rows[start], rows[end]

        def unified(a: str, b: str, name: str) -> str:
            return "\n".join(difflib.unified_diff(a.splitlines(), b.splitlines(),
                                                  f"{name} r{start}", f"{name} r{end}", lineterm=""))
        return {"from": start, "to": end, "from_hash": before["hash"], "to_hash": after["hash"],
                "carta": unified(carta_markdown(before["carta"]), carta_markdown(after["carta"]), "carta"),
                "proposta": unified(before["proposta"], after["proposta"], "proposta")}

    async def _stage(self, session, stage_id: UUID, *, lock: bool = False) -> dict | None:
        row = (await session.execute(text(f"""
            SELECT {_STAGE} FROM crew_stage WHERE user_id = :user_id AND id = :stage
            {"FOR UPDATE" if lock else ""}
        """), {**self.user, "stage": stage_id})).mappings().one_or_none()
        return dict(row) if row else None

    async def _locked(self, session, stage_id: UUID, *, root_id: UUID | None = None) -> dict:
        stage = await self._stage(session, stage_id, lock=True)
        if stage is None:
            raise LookupError("Etapa não encontrada.")
        if stage["root_id"] != root_id:
            raise TaskConflict("Use os controles no chat para alterar a etapa do Planejador.")
        return stage

    async def _revision(self, session, stage: dict) -> dict:
        return dict((await session.execute(text("""
            SELECT revision, hash, carta, proposta, created_by, created_at FROM crew_stage_revision
            WHERE user_id = :user_id AND stage_id = :stage AND revision = :revision
        """), {**self.user, "stage": stage["id"], "revision": stage["revision"]})).mappings().one())

    async def _items(self, session, stage_id: UUID) -> list[dict]:
        rows = await session.execute(text(f"""
            SELECT {_ITEM} FROM crew_stage_item WHERE user_id = :user_id AND stage_id = :stage
            ORDER BY created_at, write_key, position
        """), {**self.user, "stage": stage_id})
        return [dict(row) for row in rows.mappings()]

    async def _details(self, session, stage: dict) -> dict:
        revision = await self._revision(session, stage)
        items = await self._items(session, stage["id"])
        approvals = await self._approvals(session, stage["id"])
        return {**stage, "current": revision, "items": items, "approvals": approvals,
                "carta_desde": carta_desde(approvals),
                "blockers": blockers(stage, revision, items, carta_desde(approvals))}

    async def _approvals(self, session, stage_id: UUID) -> list[dict]:
        return [dict(row) for row in (await session.execute(text("""
            SELECT id, kind, revision, revision_hash, approved_by, decisoes, approved_at FROM crew_stage_approval
            WHERE user_id = :user_id AND stage_id = :stage ORDER BY approved_at
        """), {**self.user, "stage": stage_id})).mappings()]

    # ── transições ────────────────────────────────────────────────────────
    async def create(self, room: dict, *, title: str, carta: Carta, created_by: str,
                     required_steps: list[RequiredStep] = (), plan_path: str | None = None,
                     papeis: dict[str, UUID] | None = None, thread_id: UUID | None = None) -> dict:
        async with self.db.get_session() as session:
            stage_id = await self.insert(session, room, title=title, carta=carta, created_by=created_by,
                                         required_steps=required_steps, plan_path=plan_path, papeis=papeis,
                                         thread_id=thread_id)
            await self._before_commit(session, "create")
            await session.commit()
            return await self._details(session, await self._stage(session, stage_id))

    async def insert(self, session, room: dict, *, title: str, carta: Carta, created_by: str,
                     required_steps: list[RequiredStep] = (), plan_path: str | None = None,
                     papeis: dict[str, UUID] | None = None, root_id: UUID | None = None,
                     thread_id: UUID | None = None) -> UUID:
        if root_id is not None:
            inherited = await threads.root_thread(session, self.user, room["id"], root_id)
            if inherited is None:
                raise LookupError("A tarefa não pertence a uma conversa desta sala.")
            if thread_id is not None and thread_id != inherited:
                raise TaskConflict("A tarefa pertence a outra conversa.")
            thread_id = inherited
        thread = await threads.resolve(session, self.user, room["id"], thread_id)
        stage_id = uuid4()
        data = carta.model_dump(mode="json")
        digest = revision_hash(data, "")
        await session.execute(text("""
            INSERT INTO crew_stage (id, user_id, room_id, domain, title, plan_path, revision, revision_hash,
                                    required_steps, papeis, root_id, thread_id)
            VALUES (:id, :user_id, :room, :domain, :title, :plan_path, 1, :hash, CAST(:required AS jsonb),
                    CAST(:papeis AS jsonb), :root, :thread)
        """), {**self.user, "id": stage_id, "room": room["id"], "domain": room["zion_domain"], "title": title,
               "plan_path": plan_path, "hash": digest, "root": root_id, "thread": thread["id"],
               "required": _canonical([step.model_dump(mode="json") for step in required_steps]),
               "papeis": _canonical({key: str(value) for key, value in (papeis or {}).items()})})
        await session.execute(text("""
            INSERT INTO crew_stage_revision (user_id, stage_id, revision, hash, carta, proposta, created_by)
            VALUES (:user_id, :stage, 1, :hash, CAST(:carta AS jsonb), '', :by)
        """), {**self.user, "stage": stage_id, "hash": digest, "carta": _canonical(data), "by": created_by})
        if root_id is not None:
            await self._accept_planner_carta(session, stage_id, 1, digest, data, created_by)
        return stage_id

    async def accept_planner_carta(self, stage_id: UUID, *, root_id: UUID, by: str) -> None:
        """Aceita a carta atual de uma etapa do Planejador criada antes da P4, uma vez só."""
        async with self.db.get_session() as session:
            stage = await self._locked(session, stage_id, root_id=root_id)
            current = await self._revision(session, stage)
            if stage["status"] == "cancelada" or stage["carta_hash"] == carta_hash(current["carta"]):
                return
            await self._accept_planner_carta(session, stage_id, stage["revision"], stage["revision_hash"],
                                             current["carta"], by)
            await session.commit()

    async def _accept_planner_carta(self, session, stage_id: UUID, revision: int, digest: str, carta: dict,
                                    by: str) -> None:
        """Na etapa do Planejador, a carta sai do acordo e é aceita pelo coordenador (D2): o formulário fica opcional.

        Plano pronto continua diferente de plano aprovado: a aprovação final segue do dono, por hash.
        """
        await session.execute(text("""
            UPDATE crew_stage SET carta_hash = :carta, version = version + 1, updated_at = now(),
                status = CASE WHEN status IN ('carta', 'aprovada') THEN 'em_curso' ELSE status END
            WHERE user_id = :user_id AND id = :stage
        """), {**self.user, "stage": stage_id, "carta": carta_hash(carta)})
        await session.execute(text("""
            INSERT INTO crew_stage_approval (id, user_id, stage_id, kind, revision, revision_hash, approved_by)
            VALUES (:id, :user_id, :stage, 'carta', :revision, :hash, :by)
            ON CONFLICT (user_id, stage_id, kind, revision_hash) DO NOTHING
        """), {**self.user, "id": uuid4(), "stage": stage_id, "revision": revision, "hash": digest, "by": by})

    async def revise(self, stage_id: UUID, *, base_revision: int, created_by: str,
                     carta: Carta | None = None, proposta: str | None = None, root_id: UUID | None = None) -> dict:
        async with self.db.get_session() as session:
            await self.revise_in_transaction(session, stage_id, base_revision=base_revision, created_by=created_by,
                                             carta=carta, proposta=proposta, root_id=root_id)
            await self._before_commit(session, "revise")
            await session.commit()
            return await self._details(session, await self._stage(session, stage_id))

    async def revise_in_transaction(self, session, stage_id: UUID, *, base_revision: int, created_by: str,
                                    carta: Carta | None = None, proposta: str | None = None,
                                    root_id: UUID | None = None) -> None:
        stage = await self._locked(session, stage_id, root_id=root_id)
        _check_open(stage)
        current = await self._revision(session, stage)
        new_carta = carta.model_dump(mode="json") if carta is not None else current["carta"]
        new_proposta = proposta if proposta is not None else current["proposta"]
        limit = ajustes().crew_stage.proposta_max_chars
        if len(new_proposta) > limit:
            raise ValueError(f"A proposta passa de {limit} caracteres. Divida a etapa (P8).")
        digest = revision_hash(new_carta, new_proposta)
        # O mesmo conteúdo já é a revisão atual: um reenvio depois de um reinício não cria outra.
        if digest == current["hash"]:
            return
        if stage["revision"] != base_revision:
            raise TaskConflict(f"A etapa já está na revisão {stage['revision']}. Atualize antes de revisar.")
        # Carta nova volta a pedir aprovação da carta: os critérios mudaram.
        carta_changed = carta_hash(new_carta) != carta_hash(current["carta"])
        revision = stage["revision"] + 1
        await session.execute(text("""
            INSERT INTO crew_stage_revision (user_id, stage_id, revision, hash, carta, proposta, created_by)
            VALUES (:user_id, :stage, :revision, :hash, CAST(:carta AS jsonb), :proposta, :by)
        """), {**self.user, "stage": stage_id, "revision": revision, "hash": digest,
               "carta": _canonical(new_carta), "proposta": new_proposta, "by": created_by})
        await session.execute(text("""
            UPDATE crew_stage SET revision = :revision, revision_hash = :hash, version = version + 1,
                updated_at = now(),
                status = CASE WHEN :carta_changed THEN 'carta'
                              WHEN status IN ('aguardando_aprovacao', 'aprovada') THEN 'em_curso' ELSE status END,
                carta_hash = CASE WHEN :carta_changed THEN NULL ELSE carta_hash END
            WHERE user_id = :user_id AND id = :stage
        """), {**self.user, "stage": stage_id, "revision": revision, "hash": digest,
               "carta_changed": carta_changed})
        if carta_changed and root_id is not None:
            await self._accept_planner_carta(session, stage_id, revision, digest, new_carta, created_by)

    async def approve_carta(self, stage_id: UUID, *, revision_hash_: str, approved_by: str) -> dict:
        async with self.db.get_session() as session:
            stage = await self._locked(session, stage_id)
            _check_open(stage)
            current = await self._revision(session, stage)
            if revision_hash_ != stage["revision_hash"]:
                raise TaskConflict("A revisão mudou desde que você abriu a carta. Confira de novo antes de aprovar.")
            if stage["carta_hash"] == carta_hash(current["carta"]):
                return await self._details(session, stage)
            missing = [item for item in blockers(stage, current, [])
                       if item["code"] in ("carta_sem_criterios", "criterio_sem_verificacao")]
            if missing:
                raise StageBlocked(missing)
            await session.execute(text("""
                UPDATE crew_stage SET carta_hash = :carta, status = CASE WHEN status = 'carta' THEN 'em_curso' ELSE status END,
                    version = version + 1, updated_at = now()
                WHERE user_id = :user_id AND id = :stage
            """), {**self.user, "stage": stage_id, "carta": carta_hash(current["carta"])})
            await session.execute(text("""
                INSERT INTO crew_stage_approval (id, user_id, stage_id, kind, revision, revision_hash, approved_by)
                VALUES (:id, :user_id, :stage, 'carta', :revision, :hash, :by)
                ON CONFLICT (user_id, stage_id, kind, revision_hash) DO NOTHING
            """), {**self.user, "id": uuid4(), "stage": stage_id, "revision": stage["revision"],
                   "hash": stage["revision_hash"], "by": approved_by})
            await self._before_commit(session, "approve_carta")
            await session.commit()
            return await self._details(session, await self._stage(session, stage_id))

    async def write(self, stage_id: UUID, *, write_key: str, step: str, author_bot_id: UUID | None,
                    items: list[ItemIn], root_id: UUID | None = None) -> dict:
        """Grava os itens de um passo de uma vez. A mesma chave com o mesmo conteúdo devolve o anterior."""
        if not items:
            raise ValueError("Envie ao menos um item.")
        cfg = ajustes().crew_stage
        limits = item_limits(cfg)
        for item in items:
            if len(item.body) + len(item.evidencia or "") > limits[item.kind]:
                raise ValueError(f"Um item do tipo {item.kind} passa de {limits[item.kind]} caracteres. "
                                 "Material obrigatório não é cortado: divida o item.")
        if sum(item.kind == "achado" for item in items) > cfg.achados_max_por_auditor:
            raise ValueError(f"Envie até {cfg.achados_max_por_auditor} achados por passo.")
        payload = [item.model_dump(mode="json") for item in items]
        content = hashlib.sha256(_canonical({"step": step, "author": author_bot_id, "items": payload}).encode()).hexdigest()
        async with self.db.get_session() as session:
            stage = await self._locked(session, stage_id, root_id=root_id)
            previous = (await session.execute(text("""
                SELECT content_hash, item_ids FROM crew_stage_write
                WHERE user_id = :user_id AND stage_id = :stage AND write_key = :key
            """), {**self.user, "stage": stage_id, "key": write_key})).mappings().one_or_none()
            if previous is not None:
                if previous["content_hash"] != content:
                    raise TaskConflict("Esta chave de escrita já gravou outro conteúdo.")
                return {"created": False, "items": [item for item in await self._items(session, stage_id)
                                                    if item["id"] in previous["item_ids"]]}
            _check_open(stage)
            if stage["status"] == "carta":
                raise TaskConflict("A carta ainda não foi aprovada: sem carta aprovada, não há passo seguinte.")
            existing = {item["id"]: item for item in await self._items(session, stage_id)}
            for item in items:
                if item.responde_a is not None:
                    target = existing.get(item.responde_a)
                    if target is None or target["kind"] != RESPONDE[item.kind]:
                        raise ValueError(f"O item do tipo {item.kind} precisa apontar um item do tipo "
                                         f"{RESPONDE[item.kind]} desta etapa.")
            ids = [uuid4() for _ in items]
            await session.execute(text("""
                INSERT INTO crew_stage_write (user_id, stage_id, write_key, content_hash, item_ids)
                VALUES (:user_id, :stage, :key, :hash, CAST(:ids AS uuid[]))
            """), {**self.user, "stage": stage_id, "key": write_key, "hash": content, "ids": ids})
            for position, (item_id, item) in enumerate(zip(ids, items)):
                await session.execute(text("""
                    INSERT INTO crew_stage_item (id, user_id, stage_id, kind, author_bot_id, step, born_in_revision,
                        write_key, position, body, padrao, alvo, gravidade, evidencia, criterio, responde_a)
                    VALUES (:id, :user_id, :stage, :kind, :author, :step, :revision, :key, :position, :body,
                        :padrao, :alvo, :gravidade, :evidencia, :criterio, :responde_a)
                """), {**self.user, "id": item_id, "stage": stage_id, "author": author_bot_id, "step": step,
                       "revision": stage["revision"], "key": write_key, "position": position,
                       **item.model_dump(exclude={"kind"}), "kind": item.kind})
                if item.kind == "resposta":
                    await session.execute(text("""
                        UPDATE crew_stage_item SET status = 'respondido', version = version + 1, updated_at = now()
                        WHERE user_id = :user_id AND id = :target AND status = 'aberto'
                    """), {**self.user, "target": item.responde_a})
            await session.execute(text("""
                UPDATE crew_stage SET version = version + 1, updated_at = now(),
                    status = CASE WHEN status = 'aguardando_aprovacao' THEN 'em_curso' ELSE status END
                WHERE user_id = :user_id AND id = :stage
            """), {**self.user, "stage": stage_id})
            await self._before_commit(session, "write")
            await session.commit()
            return {"created": True, "items": [item for item in await self._items(session, stage_id) if item["id"] in ids]}

    async def close_item(self, stage_id: UUID, item_id: UUID, *, version: int,
                         status: Literal["aceito", "recusado"] | None = None,
                         motivo_recusa: MotivoRecusa | None = None, prova: dict | None = None,
                         falha_verificada: bool = False) -> dict:
        if status == "recusado" and motivo_recusa is None:
            raise ValueError("Recusar um achado exige um motivo fechado.")
        if status != "recusado" and motivo_recusa is not None:
            raise ValueError("O motivo vale só para a recusa.")
        if status is None and prova is None:
            raise ValueError("Informe a decisão ou a prova.")
        checked = Prova.model_validate(prova) if prova is not None else None
        if checked is not None and checked.tipo == "falha" and not falha_verificada:
            raise ValueError("A falha citada como prova precisa estar corrigida ou verificada no Zion.")
        async with self.db.get_session() as session:
            # Decidir um achado ou anexar a prova é intervenção do dono sobre um item (§2, Desktop): vale também na
            # etapa do Planejador, que segue sozinha a partir da decisão. O resto da etapa dele só muda pelo chat.
            stage = await self._stage(session, stage_id, lock=True)
            if stage is None:
                raise LookupError("Etapa não encontrada.")
            item = (await session.execute(text(f"""
                SELECT {_ITEM} FROM crew_stage_item WHERE user_id = :user_id AND stage_id = :stage AND id = :item
                FOR UPDATE
            """), {**self.user, "stage": stage_id, "item": item_id})).mappings().one_or_none()
            if item is None:
                raise LookupError("Item não encontrado.")
            if item["version"] != version:
                raise TaskConflict("O item mudou desde que você o abriu. Atualize e decida de novo.")
            if status is not None:
                _check_open(stage)
                if item["kind"] not in ("achado", "conferencia") or item["status"] not in ABERTOS:
                    raise TaskConflict("Só um achado aberto ou respondido pode ser aceito ou recusado.")
            elif item["status"] != "aceito":
                # A prova vem depois da aprovação e só para achado aceito (§4 do plano da etapa).
                raise TaskConflict("A prova é anexada só a um achado aceito.")
            data = checked.model_dump(mode="json", exclude_defaults=True) if checked is not None else None
            await session.execute(text("""
                UPDATE crew_stage_item SET
                    status = COALESCE(:status, status), motivo_recusa = COALESCE(:motivo, motivo_recusa),
                    resolved_in_revision = CASE WHEN CAST(:status AS text) IS NULL THEN resolved_in_revision ELSE :revision END,
                    prova = COALESCE(CAST(:prova AS jsonb), prova), version = version + 1, updated_at = now()
                WHERE user_id = :user_id AND id = :item
            """), {**self.user, "item": item_id, "status": status, "motivo": motivo_recusa,
                   "revision": stage["revision"], "prova": _canonical(data) if data is not None else None})
            if data is not None and item["kind"] == "achado" and item["author_bot_id"] is not None:
                # Saída do `achado_comprovado`: uma vez por achado e prova. Reprocessar a mesma prova não cria outro
                # evento; uma segunda prova diferente conta como prova independente.
                await session.execute(text("""
                    INSERT INTO crew_stage_proof_event (id, user_id, stage_id, achado_id, prova_hash, author_bot_id,
                                                        payload)
                    VALUES (:id, :user_id, :stage, :item, :hash, :author, CAST(:payload AS jsonb))
                    ON CONFLICT (user_id, achado_id, prova_hash) DO NOTHING
                """), {**self.user, "id": uuid4(), "stage": stage_id, "item": item_id,
                       "hash": hashlib.sha256(_canonical(data).encode()).hexdigest(),
                       "author": item["author_bot_id"], "payload": _canonical({
                           "kind": "achado_comprovado", "stage_id": str(stage_id), "achado_id": str(item_id),
                           "autor_bot_id": str(item["author_bot_id"]), "padrao": item["padrao"],
                           "alvo": item["alvo"], "gravidade": item["gravidade"], "criterio": item["criterio"],
                           "revision": stage["revision"], "prova": data,
                       })})
            await session.execute(text("""
                UPDATE crew_stage SET version = version + 1, updated_at = now() WHERE user_id = :user_id AND id = :stage
            """), {**self.user, "stage": stage_id})
            await self._before_commit(session, "close_item")
            await session.commit()
            return await self._details(session, await self._stage(session, stage_id))

    async def block(self, stage_id: UUID, reason: str) -> dict:
        async with self.db.get_session() as session:
            stage = await self._locked(session, stage_id)
            _check_open(stage)
            await session.execute(text("""
                UPDATE crew_stage SET status = 'bloqueada', blocked_reason = :reason, version = version + 1,
                    updated_at = now() WHERE user_id = :user_id AND id = :stage
            """), {**self.user, "stage": stage_id, "reason": reason[:500]})
            await session.commit()
            return await self._details(session, await self._stage(session, stage_id))

    async def unblock(self, stage_id: UUID, *, version: int) -> dict:
        """O Daniel leu o motivo e libera a etapa. Ela volta à carta se a carta atual não foi aprovada."""
        async with self.db.get_session() as session:
            stage = await self._locked(session, stage_id)
            _check_open(stage)
            if stage["status"] != "bloqueada":
                raise TaskConflict("A etapa não está bloqueada.")
            if stage["version"] != version:
                raise TaskConflict("A etapa mudou. Atualize antes de desbloquear.")
            current = await self._revision(session, stage)
            await session.execute(text("""
                UPDATE crew_stage SET status = :status, blocked_reason = NULL, version = version + 1, updated_at = now()
                WHERE user_id = :user_id AND id = :stage
            """), {**self.user, "stage": stage_id,
                   "status": "em_curso" if stage["carta_hash"] == carta_hash(current["carta"]) else "carta"})
            await session.commit()
            return await self._details(session, await self._stage(session, stage_id))

    async def approve(self, stage_id: UUID, *, revision_hash_: str, approved_by: str,
                      root_id: UUID | None = None) -> dict:
        async with self.db.get_session() as session:
            stage = await self._locked(session, stage_id, root_id=root_id)
            if stage["status"] == "aprovada" and stage["revision_hash"] == revision_hash_:
                return await self._details(session, stage)
            _check_open(stage)
            if revision_hash_ != stage["revision_hash"]:
                raise TaskConflict("A revisão mudou desde que você a abriu. A aprovação anterior não vale para a nova.")
            current = await self._revision(session, stage)
            items = await self._items(session, stage_id)
            found = blockers(stage, current, items, carta_desde(await self._approvals(session, stage_id)))
            if found:
                raise StageBlocked(found)
            decisoes = {
                "aceitos": [str(item["id"]) for item in items if item["status"] == "aceito"],
                "riscos_aceitos": [str(item["id"]) for item in items if item["motivo_recusa"] == "risco_aceito"],
                "falsos_positivos": [str(item["id"]) for item in items if item["motivo_recusa"] == "falso_positivo"],
            }
            await session.execute(text("""
                INSERT INTO crew_stage_approval (id, user_id, stage_id, kind, revision, revision_hash, approved_by, decisoes)
                VALUES (:id, :user_id, :stage, 'final', :revision, :hash, :by, CAST(:decisoes AS jsonb))
            """), {**self.user, "id": uuid4(), "stage": stage_id, "revision": stage["revision"],
                   "hash": stage["revision_hash"], "by": approved_by, "decisoes": _canonical(decisoes)})
            await session.execute(text("""
                UPDATE crew_stage SET status = 'aprovada', blocked_reason = NULL, version = version + 1, updated_at = now()
                WHERE user_id = :user_id AND id = :stage
            """), {**self.user, "stage": stage_id})
            await self._before_commit(session, "approve")
            await session.commit()
            return await self._details(session, await self._stage(session, stage_id))

    async def cancel(self, stage_id: UUID, *, version: int) -> dict:
        async with self.db.get_session() as session:
            stage = await self._locked(session, stage_id)
            _check_open(stage)
            if stage["version"] != version:
                raise TaskConflict("A etapa mudou. Atualize antes de cancelar.")
            await session.execute(text("""
                UPDATE crew_stage SET status = 'cancelada', version = version + 1, updated_at = now()
                WHERE user_id = :user_id AND id = :stage
            """), {**self.user, "stage": stage_id})
            await session.commit()
            return await self._details(session, await self._stage(session, stage_id))


def _check_open(stage: dict) -> None:
    # A etapa do Planejador continua aberta depois da aprovação do dono: a aprovação vale para aquele hash e uma
    # revisão nova pede outra decisão (§3, autorização de escrita). Só o cancelamento encerra.
    final = ("cancelada",) if stage.get("root_id") is not None else FINAIS
    if stage["status"] in final:
        raise TaskConflict(f"A etapa está {stage['status']} e não aceita mudanças.")


def item_limits(cfg) -> dict[str, int]:
    return {"proposta": cfg.proposta_max_chars, "replica": cfg.replica_max_chars, "parecer": cfg.replica_max_chars,
            "achado": cfg.achado_max_chars, "resposta": cfg.achado_max_chars, "conferencia": cfg.achado_max_chars}


def carta_desde(approvals: list[dict]) -> int | None:
    """Revisão da última aprovação da carta. Parecer anterior a ela foi dado sobre outra carta."""
    revisions = [item["revision"] for item in approvals if item["kind"] == "carta"]
    return max(revisions) if revisions else None


def blockers(stage: dict, revision: dict, items: list[dict], desde: int | None = None) -> list[dict]:
    """Tudo o que impede a aprovação, decidido em código."""
    found = []
    carta = revision["carta"]
    if not carta.get("criterios"):
        found.append({"code": "carta_sem_criterios", "message": "A carta não tem critérios numerados."})
    for item in carta.get("criterios", []):
        if not (item.get("verificacao") or "").strip():
            found.append({"code": "criterio_sem_verificacao", "ref": item["id"],
                          "message": f"O critério {item['id']} não diz como será verificado."})
    if stage["carta_hash"] != carta_hash(carta):
        found.append({"code": "carta_nao_aprovada", "message": "A carta desta revisão não foi aprovada."})
    if stage["status"] == "bloqueada":
        found.append({"code": "bloqueada", "message": stage["blocked_reason"] or "A etapa está bloqueada."})
    given = {(item["step"], str(item["author_bot_id"])) for item in items
             if item["kind"] != "resposta" and (desde is None or item["born_in_revision"] >= desde)}
    for step in stage["required_steps"] or []:
        if (step["step"], str(step["author_bot_id"])) not in given:
            name = step.get("label") or step["author_bot_id"]
            found.append({"code": "parecer_ausente", "ref": step["step"],
                          "message": f"Falta o parecer obrigatório de {name} em {step['step']}."})
    for item in items:
        if item["kind"] == "achado" and item["gravidade"] == "bloqueante" and item["status"] in ABERTOS:
            found.append({"code": "achado_bloqueante_aberto", "ref": str(item["id"]),
                          "message": f"Achado bloqueante aberto: {item['alvo']}."})
    return found
