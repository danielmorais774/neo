"""Envelope tipado; erro de sintaxe nunca autoriza executar argumentos reparados."""
from pydantic import BaseModel, ConfigDict, Field


class StepDecision(BaseModel):
    model_config = ConfigDict(extra="allow")  # compatibilidade com argumentos antigos no topo
    thought: str | None = None
    anotar: list[str] | str = Field(default_factory=list)
    action: str = ""
    args: dict = Field(default_factory=dict)


class ProtocolError(ValueError):
    code = "protocol_error"
