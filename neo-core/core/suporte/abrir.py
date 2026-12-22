"""G5 + G6 — "abre a correção": do chamado com ficha pronta ao coder rodando.

A decisão de abrir é do Daniel, num turno limpo (o portão nega em turno
contaminado, de agenda ou de fora). O que a tool recebe do modelo é, no máximo, o
ID do chamado: o texto da issue e o pedido ao coder saem da FICHA gravada, por
código. O que o Daniel leu no chat (resumo, passos, esperado × atual) é o que o
coder recebe.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from core.suporte import estados
from core.suporte.issue import IssueRecusada, texto_da_issue
from core.suporte.papeis import MODO_DO_CODER, NEGADAS_DO_CODER, PERMITIDAS_DO_CODER, prompt_do_coder
from db.models.agent_job import AgentJob

_MIN_PREFIXO = 6


class AberturaRecusada(Exception):
    """Não dá para abrir; a mensagem diz ao modelo (e ao Daniel) o que fazer."""


@dataclass
class Preparo:
    chamado: AgentJob
    titulo: str
    corpo: str
    spec_do_coder: dict[str, Any]


def _info(job: AgentJob) -> dict[str, Any]:
    return dict((job.extra_metadata or {}).get("chamado") or {})


def _rotulo(job: AgentJob) -> str:
    spec = job.spec_json or {}
    return f"{str(job.id)[:8]} ({str(spec.get('assunto') or '(sem assunto)')[:60]})"


def esperando_decisao(chamados: list[AgentJob]) -> list[AgentJob]:
    return [c for c in chamados if _info(c).get("estado") == estados.FICHA_PRONTA]


def dica_dos_esperando(chamados: list[AgentJob]) -> str:
    """Frase para o modelo achar o chamado certo quando citou um que não espera decisão."""
    esperando = esperando_decisao(chamados)
    if not esperando:
        return ""
    lista = "; ".join(_rotulo(c) for c in esperando[:5])
    return f" O que espera a decisão do Daniel agora: {lista}. Chame de novo SEM o parâmetro `chamado` (ou com esse id)."


def escolher_chamado(chamados: list[AgentJob], ref: str = "") -> AgentJob:
    """O chamado a abrir. Sem referência, só se houver UM esperando decisão (sem chute)."""
    ref = (ref or "").strip().lower()
    if ref:
        if len(ref) < _MIN_PREFIXO:
            raise AberturaRecusada(f"o id do chamado precisa de pelo menos {_MIN_PREFIXO} caracteres.")
        achados = [c for c in chamados if str(c.id).lower().startswith(ref)]
        if not achados:
            raise AberturaRecusada(f"não achei o chamado '{ref}'.")
        if len(achados) > 1:
            raise AberturaRecusada(f"'{ref}' casa com mais de um chamado; passe mais caracteres do id.")
        return achados[0]
    esperando = esperando_decisao(chamados)
    if not esperando:
        raise AberturaRecusada("não há chamado com ficha pronta esperando a decisão de abrir a correção.")
    if len(esperando) > 1:
        lista = "; ".join(_rotulo(c) for c in esperando[:5])
        raise AberturaRecusada(
            f"há {len(esperando)} chamados esperando ({lista}). Pergunte ao Daniel qual abrir e passe o id."
        )
    return esperando[0]


def preparar(chamado: AgentJob, *, cfg: Any, device_id: str, autoridade: dict[str, Any] | None) -> Preparo:
    """Valida o chamado e monta o spec do coder. Levanta :class:`AberturaRecusada`."""
    info = _info(chamado)
    estado = info.get("estado")
    if estado != estados.FICHA_PRONTA:
        explicacoes = {
            estados.SUSPEITO: "é um chamado SUSPEITO: nenhum agente é chamado para ele",
            estados.RESPOSTA_PRONTA: "não é bug (ou falta informação): não há correção a abrir",
            estados.CODANDO: "o coder já está nele",
            estados.PR_ABERTO: f"já tem PR ({info.get('pr_url') or 'aberto'})",
        }
        raise AberturaRecusada(
            f"o chamado {_rotulo(chamado)} está em '{estado}': " + explicacoes.get(str(estado), "não espera essa decisão")
        )
    if not str(getattr(cfg, "coder_pasta", "") or "").strip():
        raise AberturaRecusada("`[suporte] coder_pasta` não está configurada no neo.toml.")
    ficha = info.get("ficha")
    if not isinstance(ficha, dict):
        raise AberturaRecusada("o chamado não tem ficha gravada.")
    try:
        titulo, corpo = texto_da_issue(ficha, remetente=str((chamado.spec_json or {}).get("de") or ""))
    except IssueRecusada as exc:
        raise AberturaRecusada(f"não dá para montar a issue: {exc}") from exc

    spec = {
        "objetivo": prompt_do_coder(titulo, corpo),
        "contexto": "",
        "entregaveis": ["Issue publicada", "Pull request aberto com `Closes #N`"],
        "pasta": cfg.coder_pasta,
        "corpo": "local",
        "device_id": device_id,
        "modelo": cfg.coder_modelo,
        "max_rodadas": 3,
        "modo_permissao": MODO_DO_CODER,
        "liberadas": list(PERMITIDAS_DO_CODER),
        "negadas": list(NEGADAS_DO_CODER),
        "papel": "coder",
        "resumo_da_confirmacao": (
            f"Corrigir um chamado de suporte do forno-azul-demo: publicar a issue \"{titulo}\", "
            "corrigir o código, rodar os testes e abrir o pull request. O merge continua sendo seu."
        ),
        "chamado_id": str(chamado.id),
        "autoridade": autoridade,
    }
    return Preparo(chamado=chamado, titulo=titulo, corpo=corpo, spec_do_coder=spec)


def meta_depois_de_abrir(chamado: AgentJob, coder_job_id: str) -> dict[str, Any]:
    """O ``extra_metadata`` do chamado com o coder em andamento."""
    meta = dict(chamado.extra_metadata or {})
    info = _info(chamado)
    voltas = int(info.get("voltas") or 0)
    estado = estados.avancar(estados.FICHA_PRONTA, "daniel_abriu", voltas=voltas).estado
    estado = estados.avancar(estado, "coder_iniciou", voltas=voltas).estado
    historico = list(info.get("historico") or [])
    historico.append({"estado": estado, "quando": datetime.utcnow().isoformat(timespec="seconds")})
    meta["chamado"] = {
        **info,
        "estado": estado,
        "coder_job_id": coder_job_id,
        "historico": historico,
    }
    return meta
