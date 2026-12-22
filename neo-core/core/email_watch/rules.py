"""Gramática das seções de vigia dentro do corpo de uma skill."""

from __future__ import annotations

import re
from dataclasses import dataclass
from hashlib import sha256

from core.skills.library import SkillLibrary

_WATCH_HEADING = re.compile(r"^## \[(watch|watch-off)\]\[([^\s\[\]@]+@[^\s\[\]@]+)\]\s*$")
_HEADING = re.compile(r"^#{1,2}(?:\s|$)")


@dataclass(frozen=True)
class RuleSection:
    mailbox: str
    active: bool
    rules: tuple[str, ...]
    context: str
    rules_hash: str
    start: int
    end: int
    rule_offsets: tuple[int, ...]


def parse_sections(body: str) -> dict[str, RuleSection]:
    lines = body.splitlines()
    headings = [index for index, line in enumerate(lines) if _HEADING.match(line)]
    sections: dict[str, RuleSection] = {}
    for start, end in zip(headings, [*headings[1:], len(lines)]):
        match = _WATCH_HEADING.fullmatch(lines[start])
        if match is None:
            continue
        state, address = match.groups()
        mailbox = address.lower()
        if mailbox in sections:
            raise ValueError(f"Caixa repetida na skill do vigia: {mailbox}.")
        offsets = tuple(index for index in range(start + 1, end) if lines[index].startswith("- "))
        sections[mailbox] = RuleSection(
            mailbox=mailbox,
            active=state == "watch",
            rules=tuple(lines[index][2:] for index in offsets),
            context="\n".join(line for line in lines[start + 1:end] if not line.startswith("- ")).strip(),
            rules_hash=sha256("\n".join(lines[start:end]).encode("utf-8")).hexdigest(),
            start=start,
            end=end,
            rule_offsets=offsets,
        )
    return sections


def read_sections(library: SkillLibrary, name: str) -> dict[str, RuleSection]:
    library.maybe_reload()
    source = library.read_source(name)
    if source["parse_error"] or not source["loaded"]:
        raise ValueError(f"Não foi possível carregar a skill {name}. Revise o frontmatter.")
    return parse_sections(source["body"])
