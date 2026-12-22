"""O envelope ``neo_answer@1``: o que a filha entrega pelo ``step_deliver`` (§6).

Schema fechado: ``{conclusion, text, files: [{file_id, name}], status}``. Na O5 do
repasse a mesma forma vira o ``envelope_out`` do portão MCP. Puro.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

SCHEMA = "neo_answer@1"
STATUSES = ("done", "partial", "failed")
MAX_FILES = 10
_CHAVES = {"conclusion", "text", "files", "status"}


@dataclass(frozen=True)
class Answer:
    conclusion: str
    text: str
    files: list[dict[str, str]] = field(default_factory=list)
    status: str = "done"

    def as_dict(self) -> dict[str, Any]:
        return {"schema": SCHEMA, "conclusion": self.conclusion, "text": self.text,
                "files": self.files, "status": self.status}

    @classmethod
    def from_dict(cls, d: dict[str, Any] | None) -> "Answer | None":
        if not isinstance(d, dict) or d.get("schema") != SCHEMA:
            return None
        return cls(conclusion=str(d.get("conclusion") or ""), text=str(d.get("text") or ""),
                   files=list(d.get("files") or []), status=str(d.get("status") or "done"))


def validate(args: dict[str, Any] | None, *, conclusion_max: int, text_max: int) -> tuple[Answer | None, list[str]]:
    """`(answer, erros)`. Erro de forma volta ao modelo como resultado da tool, para ele corrigir."""
    a = args or {}
    erros: list[str] = []
    sobra = set(a) - _CHAVES
    if sobra:
        erros.append(f"campos desconhecidos: {', '.join(sorted(sobra))}")
    conclusion = str(a.get("conclusion") or "").strip()
    text = str(a.get("text") or "").strip()
    status = str(a.get("status") or "done").strip().lower()
    if status not in STATUSES:
        erros.append(f"status deve ser um de {', '.join(STATUSES)}")
    if not conclusion:
        erros.append("conclusion vazia: uma ou duas frases dizendo o que foi feito")
    elif len(conclusion) > conclusion_max:
        erros.append(f"conclusion com {len(conclusion)} caracteres (máximo {conclusion_max})")
    if len(text) > text_max:
        erros.append(f"text com {len(text)} caracteres (máximo {text_max}); o arquivo leva o conteúdo")
    files: list[dict[str, str]] = []
    for f in a.get("files") or []:
        if isinstance(f, str):
            f = {"file_id": f}
        if not isinstance(f, dict) or not str(f.get("file_id") or "").strip():
            erros.append("cada arquivo precisa de file_id (o que o file_save devolveu)")
            continue
        files.append({"file_id": str(f["file_id"]).strip(), "name": str(f.get("name") or "").strip()})
    if len(files) > MAX_FILES:
        erros.append(f"no máximo {MAX_FILES} arquivos")
    if erros:
        return None, erros
    return Answer(conclusion=conclusion, text=text, files=files, status=status), []
