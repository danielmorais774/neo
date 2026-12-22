"""Autorização derivada, pendências da raiz e acesso por conta do Planejador (P6 de pln_20261216_wqba).

- **Autorização derivada.** Só o Core concede. A origem é um campo do acordo vindo do pedido ou uma ação explícita
  do dono, como gravar o plano pelo cartão. Cada concessão fica presa ao efeito, ao alvo e ao despacho ou conteúdo
  exatos, vence e é conferida de novo imediatamente antes do efeito. Revogar ou cancelar a invalida.
- **Pendência da raiz.** Uma por trabalho, causa e alvo, durável antes do primeiro despacho. Reúne os nós afetados,
  deixa o resto seguir e é fechada junto com a liberação dos nós, na mesma transação. Uma resposta é consumida uma vez.
- **Conta.** Uma conexão do gateway de serviços cuja credencial está no Cofre. O acesso é conferido pelo mesmo pipeline
  do gateway (validar, política, broker, HTTP). A Oficina só vê o nome da conexão e o estado; o segredo nunca chega
  ao acordo, ao nó, ao cartão, ao chat ou ao Zion. Esta fase não cria caminho novo de credencial (D11).
"""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol
from uuid import uuid4

from sqlalchemy import text

logger = logging.getLogger(__name__)

# Ação do acordo → efeito do catálogo (§3). O nome do efeito é o que a pausa "antes de" compila.
EFEITOS = {
    "usar_conta": "credential.use",
    "gravar_plano": "plan.record",
    "escrever": "worktree.write",
    "comando": "host.command",
    "migrar": "db.migration.apply",
    "integrar": "git.integrate",
    "publicar": "publish",
    "deploy": "deploy",
}
# Causas cuja pendência depende de uma decisão ou ação do dono.
CAUSAS = ("credencial", "pausa", "acordo_expirado")
DECISOES = {
    "credencial": ("verificar", "recusar"),
    "pausa": ("liberar", "recusar"),
    "acordo_expirado": ("renovar", "recusar"),
}


class Negada(Exception):
    """A autorização derivada não pode ser concedida ou deixou de valer."""

    def __init__(self, reason: str, *, pausa: dict | None = None):
        super().__init__(reason)
        self.reason = reason
        self.pausa = pausa


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _instant(value) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


# ── acesso por conta ─────────────────────────────────────────────────────────
class AccessProbe(Protocol):
    async def names(self) -> list[str]: ...

    async def version(self, slug: str) -> str | None: ...

    async def verify(self, slug: str) -> dict: ...


class GatewayAccess:
    """Confere a conta pelo gateway de serviços: a credencial é aplicada pelo broker, longe da Oficina."""

    def __init__(self, gateway: Any, credentials: Any = None):
        self.gateway = gateway
        self.credentials = credentials

    async def names(self) -> list[str]:
        return sorted(conn.id for conn in await self.gateway.registry.list_enabled())

    async def _state(self, slug: str) -> tuple[Any, str]:
        conn = await self.gateway.registry.get(slug)
        if conn is None or not conn.enabled:
            return None, "A conexão não está cadastrada nem habilitada no Cofre de serviços."
        ref = conn.credential_ref
        updated = None
        if ref and ref.startswith("fernet://"):
            if self.credentials is None:
                return None, "O Cofre está indisponível no Core."
            info = await self.credentials.get_info(ref.removeprefix("fernet://"))
            if info is None:
                return None, "A credencial da conexão não está no Cofre."
            updated = info.updated_at.isoformat()
        elif not ref and str(getattr(conn.auth_type, "value", conn.auth_type)) != "none":
            return None, "A conexão ainda não tem credencial."
        version = hashlib.sha256(json.dumps([slug, conn.base_url, ref, updated]).encode()).hexdigest()
        return conn, version

    async def version(self, slug: str) -> str | None:
        conn, version = await self._state(slug)
        return version if conn else None

    async def verify(self, slug: str) -> dict:
        conn, detail = await self._state(slug)
        if conn is None:
            return {"estado": "pendente", "detalhe": detail, "versao": None}
        path = conn.capabilities.get("healthcheck") if isinstance(conn.capabilities, dict) else None
        result = await self.gateway.handle_request(
            {"service": slug, "method": "GET", "path": path if isinstance(path, str) and path else "/"},
            source="oficina",
        )
        if result.get("ok"):
            return {"estado": "ok", "detalhe": f"Acesso conferido (HTTP {result.get('status')}).", "versao": detail}
        if result.get("error") == "upstream_unreachable":
            return {"estado": "espera", "detalhe": "O serviço não respondeu. Tento de novo com recuo.",
                    "versao": detail}
        status = result.get("status")
        if status in (401, 403) or result.get("error") == "credential_unavailable":
            message = "A conta conectada não tem acesso ao alvo" + (f" (HTTP {status})." if status else ".")
        elif result.get("denied") or result.get("pending_confirmation"):
            message = "A política da conexão não libera a leitura de verificação."
        else:
            message = f"A verificação falhou ({result.get('error') or f'HTTP {status}'})."
        return {"estado": "pendente", "detalhe": message, "versao": detail}


_probe: AccessProbe | None = None


def set_probe(probe: AccessProbe | None) -> None:
    global _probe
    _probe = probe


def probe() -> AccessProbe | None:
    return _probe


async def account_names() -> list[str]:
    """Contas que o pedido pode autorizar: só os nomes das conexões habilitadas."""
    if _probe is None:
        return []
    try:
        return await _probe.names()
    except Exception:  # Cofre ou gateway fora do ar: nenhuma conta é oferecida ao pedido.
        logger.exception("Oficina: não consegui listar as contas do Cofre")
        return []


def _backoff(cfg, checks: int) -> timedelta:
    return timedelta(seconds=min(cfg.pendencia_reverificar_max_s, cfg.pendencia_reverificar_s * 2 ** min(checks, 12)))


async def access_state(slug: str, *, cached: dict | None, pending: dict | None, cfg, now: datetime) -> dict:
    """Estado da conta. Só consulta a rede quando a credencial mudou, o dono pediu, o recuo venceu ou o cache expirou."""
    current = _probe
    if current is None:
        return {"estado": "pendente", "versao": None, "verificado": now.isoformat(),
                "detalhe": "O gateway de serviços está desligado no Core; o Cofre não cobre esta conta."}
    try:
        version = await current.version(slug)
    except Exception:
        version = None
    if pending is not None:
        checked = _instant(pending["checked_at"])
        due = (pending["recheck"] or checked is None or version != pending["payload"].get("versao")
               or now - checked >= _backoff(cfg, pending["checks"]))
        if not due:
            return {**pending["payload"].get("verificacao", {}), "sem_mudanca": True}
    elif cached:
        checked = _instant(cached.get("verificado"))
        if (cached.get("estado") == "ok" and cached.get("versao") == version and checked
                and now - checked < timedelta(seconds=cfg.acesso_validade_s)):
            return {**cached, "sem_mudanca": True}
    try:
        result = await current.verify(slug)
    except Exception as exc:
        logger.info("Oficina: verificação da conta %s falhou: %s", slug, exc)
        result = {"estado": "espera", "detalhe": "A verificação não terminou. Tento de novo com recuo.",
                  "versao": version}
    estado = result.get("estado") if result.get("estado") in ("ok", "pendente", "espera") else "pendente"
    return {"estado": estado, "detalhe": str(result.get("detalhe") or "")[:300], "versao": result.get("versao"),
            "verificado": now.isoformat()}


# ── autorização derivada ─────────────────────────────────────────────────────
def authorized(agreement: dict, action: str, target: str) -> bool:
    return any(list(item[:3]) == [action, target, "pedido"] for item in agreement.get("autorizacoes", []))


def pause_point(agreement: dict, action: str) -> dict | None:
    """Ponto "aguardar antes do efeito" que o pedido associou a esta ação, se houver (§3, catálogo)."""
    effect = EFEITOS.get(action)
    for point in agreement.get("retornos", []):
        if (point.get("efeito") == "aguardar" and point.get("momento") == "antes"
                and point.get("trigger") == {"kind": "efeito", "id": effect}):
            return point
    return None


def expired(agreement: dict, now: datetime) -> bool:
    until = _instant(agreement.get("valido_ate"))
    return until is not None and until <= now


async def released(session, params, effect: str) -> bool:
    return (await session.execute(text("""
        SELECT 1 FROM crew_planner_pending WHERE user_id = :user_id AND root_id = :root AND cause = 'pausa'
            AND target = :effect AND status = 'resolvida' LIMIT 1
    """), {**params, "effect": effect})).first() is not None


async def derive(session, params, work: dict, *, action: str, target: str, binding: str, scope: dict,
                 origin: str, ttl_min: int, now: datetime | None = None) -> dict:
    """Concede, ou devolve a já concedida, a autorização de um efeito exato. Levanta `Negada` com o motivo."""
    now = now or _now()
    agreement = work["agreement"]
    if work["status"] in ("cancelled", "paused"):
        raise Negada("O trabalho está pausado ou cancelado.")
    if origin == "pedido":
        # Uma gravação cobre vários destinos (repositório e Zion): cada um precisa vir do pedido.
        if not all(authorized(agreement, action, item) for item in scope.get("destinos") or [target]):
            raise Negada(f"O pedido não autoriza {action} em {target}.")
        if expired(agreement, now):
            raise Negada("O acordo deste trabalho venceu.")
        point = pause_point(agreement, action)
        if point and not await released(session, params, EFEITOS[action]):
            raise Negada("O dono pediu para parar antes deste efeito.", pausa=point)
    elif origin != "dono":
        raise Negada("Origem de autorização desconhecida.")
    until = now + timedelta(minutes=ttl_min)
    limit = _instant(agreement.get("valido_ate")) if origin == "pedido" else None
    if limit is not None:
        until = min(until, limit)
    row = (await session.execute(text("""
        INSERT INTO crew_planner_grant (id, user_id, root_id, agreement_version, agreement_hash, action, target,
                                        binding, scope, origin, expires_at)
        VALUES (:id, :user_id, :root, :version, :hash, :action, :target, :binding, CAST(:scope AS jsonb), :origin,
                :until)
        ON CONFLICT (user_id, root_id, action, target, binding) DO NOTHING
        RETURNING id, action, target, binding, scope, origin, status, expires_at
    """), {**params, "id": uuid4(), "version": work["agreement_version"], "hash": work.get("agreement_hash") or "",
           "action": action, "target": target, "binding": binding, "scope": json.dumps(scope, default=str),
           "origin": origin, "until": until})).mappings().one_or_none()
    if row is None:
        row = (await session.execute(text("""
            SELECT id, action, target, binding, scope, origin, status, expires_at FROM crew_planner_grant
            WHERE user_id = :user_id AND root_id = :root AND action = :action AND target = :target
                AND binding = :binding
        """), {**params, "action": action, "target": target, "binding": binding})).mappings().one()
        if row["status"] != "ativa" or row["expires_at"] <= now:
            raise Negada("A autorização deste efeito já foi usada, revogada ou venceu.")
    return dict(row)


async def check(session, params, grant_id, *, now: datetime | None = None) -> dict:
    """Confere a concessão imediatamente antes do efeito, com a linha travada. Invalida o que deixou de valer."""
    now = now or _now()
    row = (await session.execute(text("""
        SELECT g.id, g.root_id, g.action, g.target, g.binding, g.scope, g.origin, g.status, g.expires_at,
               t.status AS root_status
        FROM crew_planner_grant g JOIN crew_task t ON (t.user_id, t.id) = (g.user_id, g.root_id)
        WHERE g.user_id = :user_id AND g.id = :grant FOR UPDATE OF g
    """), {**params, "grant": grant_id})).mappings().one_or_none()
    if row is None:
        raise Negada("Autorização inexistente.")
    if row["status"] != "ativa":
        raise Negada(f"A autorização está {row['status']}.")
    reason = None
    if row["expires_at"] <= now:
        reason, status = "A autorização venceu.", "expirada"
    elif row["root_status"] == "cancelled":
        reason, status = "O trabalho foi cancelado.", "revogada"
    elif row["origin"] == "pedido":
        agreement = (await session.execute(text("""
            SELECT agreement FROM crew_planner_agreement WHERE user_id = :user_id AND root_id = :root
            ORDER BY version DESC LIMIT 1
        """), {**params, "root": row["root_id"]})).scalar_one()
        targets = row["scope"].get("destinos") or [row["target"]]
        if not all(authorized(agreement, row["action"], target) for target in targets):
            reason, status = "O dono revogou esta autorização.", "revogada"
    if reason:
        await session.execute(text("""
            UPDATE crew_planner_grant SET status = :status, closed_at = now(), reason = :reason
            WHERE user_id = :user_id AND id = :grant AND status = 'ativa'
        """), {**params, "grant": grant_id, "status": status, "reason": reason})
        raise Negada(reason)
    return dict(row)


async def close(session, params, grant_id, status: str = "usada", reason: str | None = None) -> None:
    await session.execute(text("""
        UPDATE crew_planner_grant SET status = :status, closed_at = now(), reason = :reason
        WHERE user_id = :user_id AND id = :grant AND status = 'ativa'
    """), {**params, "grant": grant_id, "status": status, "reason": reason})


async def close_attempt(session, params, child_id, status: str, reason: str) -> None:
    """Fecha as autorizações presas a uma tentativa que terminou ou recebeu parada: nenhuma sobrevive ao despacho.

    Entregue fecha como ``usada``; parada, falha ou despacho sumido fecham como ``revogada``. A que já venceu
    fica ``expirada``.
    """
    await session.execute(text("""
        UPDATE crew_planner_grant
        SET status = CASE WHEN expires_at <= now() THEN 'expirada' ELSE :status END,
            closed_at = now(), reason = :reason
        WHERE user_id = :user_id AND root_id = :root AND status = 'ativa' AND scope->>'child_id' = :child
    """), {**params, "child": str(child_id), "status": status, "reason": reason})


async def revoke(session, params, *, pairs: list[tuple[str, str]] | None, reason: str) -> list[dict]:
    """Revoga as concessões ativas da raiz. `pairs=None` revoga todas; senão, as que tocam cada (ação, alvo)."""
    rows = (await session.execute(text("""
        SELECT id, action, target, scope FROM crew_planner_grant
        WHERE user_id = :user_id AND root_id = :root AND status = 'ativa' FOR UPDATE
    """), params)).mappings().all()
    revoked = []
    for row in rows:
        targets = row["scope"].get("destinos") or [row["target"]]
        if pairs is not None and not any(row["action"] == action and target in targets for action, target in pairs):
            continue
        await close(session, params, row["id"], "revogada", reason)
        revoked.append(dict(row))
    return revoked


async def grants(session, params) -> list[dict]:
    rows = await session.execute(text("""
        SELECT id, action, target, binding, origin, status, expires_at, created_at, closed_at, reason
        FROM crew_planner_grant WHERE user_id = :user_id AND root_id = :root ORDER BY created_at
    """), params)
    return [dict(row) for row in rows.mappings()]


async def account_uses(session, params) -> dict[str, list[str]]:
    """Contas que uma tentativa iniciada pôde usar, por conta e com os nós. Entra no relato de efeitos."""
    rows = await session.execute(text("""
        SELECT g.target, g.binding FROM crew_planner_grant g
        JOIN crew_assignment a ON a.user_id = g.user_id AND CAST(a.task_id AS text) = g.scope->>'child_id'
        WHERE g.user_id = :user_id AND g.root_id = :root AND g.action = 'usar_conta' AND a.started_at IS NOT NULL
        ORDER BY g.created_at
    """), params)
    uses: dict[str, list[str]] = {}
    for target, binding in rows.all():
        key = binding.split(":")[2] if binding.count(":") >= 3 else binding
        if key not in uses.setdefault(target, []):
            uses[target].append(key)
    return uses


# ── pendências da raiz ───────────────────────────────────────────────────────
_PENDING = """id, cause, target, status, nodes, payload, version, checks, checked_at, recheck, deadline, created_at,
              resolved_at, resolution"""


async def pendings(session, params, *, only_open: bool = False, lock: bool = False) -> list[dict]:
    rows = await session.execute(text(f"""
        SELECT {_PENDING} FROM crew_planner_pending WHERE user_id = :user_id AND root_id = :root
            {"AND status = 'aberta'" if only_open else ""} ORDER BY created_at {"FOR UPDATE" if lock else ""}
    """), params)
    return [dict(row) for row in rows.mappings()]


async def open_pending(session, params, *, cause: str, target: str, nodes: list[str], payload: dict,
                       deadline: datetime) -> tuple[dict, bool]:
    """Abre a pendência ou atualiza a aberta (mesma causa e alvo). Devolve `(linha, criada)`."""
    row = (await session.execute(text(f"""
        INSERT INTO crew_planner_pending (id, user_id, root_id, cause, target, nodes, payload, deadline)
        VALUES (:id, :user_id, :root, :cause, :target, CAST(:nodes AS jsonb), CAST(:payload AS jsonb), :deadline)
        ON CONFLICT (user_id, root_id, cause, target) WHERE status = 'aberta' DO NOTHING
        RETURNING {_PENDING}
    """), {**params, "id": uuid4(), "cause": cause, "target": target, "nodes": json.dumps(sorted(set(nodes))),
           "payload": json.dumps(payload, default=str), "deadline": deadline})).mappings().one_or_none()
    if row is not None:
        return dict(row), True
    row = (await session.execute(text(f"""
        UPDATE crew_planner_pending
        SET nodes = (SELECT jsonb_agg(DISTINCT value ORDER BY value)
                     FROM jsonb_array_elements_text(nodes || CAST(:nodes AS jsonb))),
            payload = payload || CAST(:payload AS jsonb)
        WHERE user_id = :user_id AND root_id = :root AND cause = :cause AND target = :target AND status = 'aberta'
        RETURNING {_PENDING}
    """), {**params, "cause": cause, "target": target, "nodes": json.dumps(sorted(set(nodes))),
           "payload": json.dumps(payload, default=str)})).mappings().one()
    return dict(row), False


async def note_check(session, params, pending_id, verification: dict) -> None:
    """Grava a última verificação da conta na pendência aberta, sem segredo e sem novo aviso."""
    await session.execute(text("""
        UPDATE crew_planner_pending
        SET checks = checks + 1, checked_at = now(), recheck = false,
            payload = payload || jsonb_build_object('verificacao', CAST(:check AS jsonb), 'versao', CAST(:version AS text))
        WHERE user_id = :user_id AND id = :id AND status = 'aberta'
    """), {**params, "id": pending_id, "check": json.dumps({k: v for k, v in verification.items()
                                                            if k in ("estado", "detalhe", "verificado")}),
           "version": verification.get("versao")})


async def finish(session, params, pending_id, status: str, resolution: dict) -> bool:
    changed = await session.execute(text("""
        UPDATE crew_planner_pending SET status = :status, resolution = CAST(:resolution AS jsonb),
            resolved_at = now(), version = version + 1
        WHERE user_id = :user_id AND id = :id AND status = 'aberta'
    """), {**params, "id": pending_id, "status": status, "resolution": json.dumps(resolution, default=str)})
    return bool(changed.rowcount)


async def cancel_all(session, params, reason: str) -> None:
    await session.execute(text("""
        UPDATE crew_planner_pending SET status = 'cancelada', resolved_at = now(), version = version + 1,
            resolution = jsonb_build_object('motivo', CAST(:reason AS text))
        WHERE user_id = :user_id AND root_id = :root AND status = 'aberta'
    """), {**params, "reason": reason})


async def remembered(session, params, submission) -> dict | None:
    if submission is None:
        return None
    return (await session.execute(text("""
        SELECT root_id, pending_id, decision, result FROM crew_planner_answer
        WHERE user_id = :user_id AND submission_id = :submission
    """), {**params, "submission": submission})).mappings().one_or_none()


async def remember(session, params, submission, pending_id, decision: str, result: dict) -> None:
    if submission is None:
        return
    await session.execute(text("""
        INSERT INTO crew_planner_answer (user_id, submission_id, root_id, pending_id, decision, result)
        VALUES (:user_id, :submission, :root, :pending, :decision, CAST(:result AS jsonb))
    """), {**params, "submission": submission, "pending": pending_id, "decision": decision,
           "result": json.dumps(result, default=str)})


def public(row: dict) -> dict:
    """Pendência como o cartão mostra: causa, alvo, nós, motivo, ação segura e a última verificação."""
    payload = row["payload"]
    return {
        "id": str(row["id"]), "causa": row["cause"], "alvo": row["target"], "status": row["status"],
        "version": row["version"], "nos": row["nodes"], "prazo": row["deadline"],
        "mensagem": payload.get("mensagem"), "servico": payload.get("servico"), "permissao": payload.get("permissao"),
        "acao_segura": payload.get("acao_segura"), "acao": payload.get("acao"),
        "verificacao": {k: v for k, v in (payload.get("verificacao") or {}).items()
                        if k in ("estado", "detalhe", "verificado")},
        "decisoes": list(DECISOES.get(row["cause"], ())), "resolucao": row["resolution"],
    }
