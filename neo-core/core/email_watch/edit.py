"""Edição confirmada das linhas de uma caixa por conversa."""

from __future__ import annotations

import time
from typing import Any, Callable

from pydantic import BaseModel, ConfigDict, Field

from core.authority.gate import release_service
from core.authority.turn import PRINCIPAL_ADMIN, current_authority
from core.email_watch.decide import clean_line
from core.email_watch.owner import owner_id
from core.email_watch.rules import RuleSection, parse_sections
from core.mailbox.tools import MailboxToolExecutor
from core.skills.library import SkillLibrary
from db.models.release_request import STATUS_APROVADA
from shared import ToolParameter, ToolResult, ToolSchema
from shared.ajustes import ajustes

RULE_ADD = "email_watch_rule_add"
RULE_REMOVE = "email_watch_rule_remove"
RULE_TOOLS = frozenset({RULE_ADD, RULE_REMOVE})
EDIT_RELEASE = "email_watch_rule"

TOOLS = [
    ToolSchema(
        name=RULE_ADD, module="email_watch", execution="server-side",
        description="Pede confirmação para acrescentar uma regra do vigia na caixa indicada.",
        parameters={
            "mailbox": ToolParameter(type="string", required=True, description="Endereço de e-mail da caixa."),
            "line": ToolParameter(type="string", required=True, description="Uma regra em uma única linha, sem o marcador."),
            "after": ToolParameter(type="integer", required=False, description="Número da linha após a qual inserir."),
        },
    ),
    ToolSchema(
        name=RULE_REMOVE, module="email_watch", execution="server-side",
        description="Pede confirmação para remover uma regra numerada da caixa indicada.",
        parameters={
            "mailbox": ToolParameter(type="string", required=True, description="Endereço de e-mail da caixa."),
            "line_number": ToolParameter(type="integer", required=True, description="Número da regra na seção."),
        },
    ),
]


class EditRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skill: str
    mailbox: str = Field(min_length=3, max_length=254)
    line: str = Field(min_length=1, max_length=500)
    remove: bool
    position: int | None = Field(default=None, ge=1)
    rules_hash: str | None = None


def _body(library: SkillLibrary, skill: str) -> tuple[str, dict[str, RuleSection]]:
    library.maybe_reload()
    source = library.read_source(skill)
    if source["parse_error"] or not source["loaded"]:
        raise ValueError(f"Revise o frontmatter da skill {skill} antes de editar.")
    return source["body"], parse_sections(source["body"])


def apply_to_body(body: str, sections: dict[str, RuleSection], edit: EditRequest) -> str:
    section = sections.get(edit.mailbox)
    if edit.rules_hash != (section.rules_hash if section else None):
        raise ValueError("A seção mudou enquanto a aprovação estava pendente. Abra outro pedido.")
    if section is None:
        if edit.remove:
            raise ValueError("A caixa não tem seção para editar.")
        return f"{body}\n\n## [watch][{edit.mailbox}]\n- {edit.line}"

    lines = body.splitlines()
    offsets = section.rule_offsets
    if edit.remove:
        if edit.position is None or edit.position > len(offsets) or section.rules[edit.position - 1] != edit.line:
            raise ValueError("A linha aprovada mudou. Abra outro pedido.")
        del lines[offsets[edit.position - 1]]
    else:
        if edit.position is not None and edit.position > len(offsets):
            raise ValueError("A posição informada não existe na seção.")
        index = offsets[(edit.position or len(offsets)) - 1] + 1 if offsets else section.start + 1
        lines.insert(index, f"- {edit.line}")
    return "\n".join(lines)


class RuleEditor:
    def __init__(self, library: SkillLibrary, get_store: Callable[[], Any], db: Any) -> None:
        self.library = library
        self.get_store = get_store
        self.db = db

    async def propose(self, tool_name: str, args: dict) -> dict:
        authority = current_authority()
        if authority is None or authority.principal != PRINCIPAL_ADMIN or authority.tainted:
            raise ValueError("Só um pedido seu em turno sem conteúdo de terceiros pode editar o vigia.")
        if authority.user_id is None or authority.session_id is None:
            raise ValueError("A edição precisa de usuário e conversa identificados.")
        if authority.user_id != await owner_id(self.db):
            raise ValueError("A edição das regras é reservada ao dono do vigia.")
        mailbox = str(args.get("mailbox") or "").strip().lower()
        skill = ajustes().email_watch.skill
        body, sections = _body(self.library, skill)
        section = sections.get(mailbox)
        remove = tool_name == RULE_REMOVE
        position = args.get("line_number") if remove else args.get("after")
        if remove:
            if section is None or position is None or not 1 <= position <= len(section.rules):
                raise ValueError("Esse número de linha não existe na seção.")
            line = section.rules[position - 1]
        else:
            line = str(args.get("line") or "").strip().removeprefix("- ").strip()
            if clean_line(line, 500) != line or not line:
                raise ValueError("Escreva uma regra de até 500 caracteres em uma única linha.")
            if section is None:
                if position is not None:
                    raise ValueError("A caixa ainda não tem regras. Acrescente a primeira sem indicar posição.")
                await MailboxToolExecutor(self.get_store()).mailbox_for_address(mailbox, touch=False)
        edit = EditRequest(
            skill=skill, mailbox=mailbox, line=line, remove=remove, position=position,
            rules_hash=section.rules_hash if section else None,
        )
        apply_to_body(body, sections, edit)

        service = release_service()
        if service is None:
            raise ValueError("O serviço de confirmação está indisponível.")
        evidence = edit.model_dump_json()
        # O JSON precisa caber inteiro, inclusive caracteres escapados, para a confirmação reproduzir a edição.
        if len(evidence) > 1200:
            raise ValueError("A linha é longa demais para o card.")
        verb = "Remover" if remove else "Acrescentar"
        view = await service.create(
            user_id=authority.user_id, session_id=authority.session_id, origem="admin",
            campos=["regra do vigia de e-mail"], destino=mailbox, destino_tipo="chat",
            finalidade=f"{verb} uma regra em {mailbox}", tool=EDIT_RELEASE,
            evidencia=evidence, payload=evidence, preview=f"- {line}", exact_payload=True,
        )
        return {"ok": True, "status": view.status, "pedido_id": view.id,
                "mensagem": "Veja a linha e a caixa no card e confirme para gravar."}

    async def apply_approved(self, row: Any, service: Any) -> bool:
        if row.status != STATUS_APROVADA or row.origem != "admin" or row.decided_by != row.user_id:
            return False
        if row.user_id != await owner_id(self.db):
            return False
        edit = EditRequest.model_validate_json(row.origem_evidencia)
        if edit.skill != ajustes().email_watch.skill:
            raise ValueError("A skill configurada para o vigia mudou. Abra outro pedido.")
        await service.consume(row.id, payload=row.origem_evidencia)
        body, sections = _body(self.library, edit.skill)
        new_body = apply_to_body(body, sections, edit)
        self.library.replace_body(edit.skill, old_body=body, new_body=new_body)
        return True

    async def execute_tool_call(self, tool_call: Any) -> ToolResult:
        started = time.monotonic()
        try:
            result = await self.propose(tool_call.name, tool_call.arguments)
        except Exception as exc:
            return ToolResult(
                tool_call_id=tool_call.id, name=tool_call.name, result=None, error=str(exc),
                execution_time=time.monotonic() - started,
            )
        return ToolResult(
            tool_call_id=tool_call.id, name=tool_call.name, result=result,
            execution_time=time.monotonic() - started,
        )
