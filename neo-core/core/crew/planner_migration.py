"""Aplica o SQL revisado em um PostgreSQL descartável cadastrado no Core."""
from __future__ import annotations

import hashlib
import os
from urllib.parse import urlsplit

import asyncpg

from core.crew.execution import PROTOCOL, TaskConflict, approval_hash

EFFECT = "db.migration.apply"


def destination(target):
    dsn = os.environ.get(target.dsn_env, "")
    try:
        url = urlsplit(dsn)
        port = url.port or 5432
        if (url.scheme == "postgresql" and url.hostname in ("127.0.0.1", "::1")
                and url.username and url.path[1:] and "/" not in url.path[1:] and not (url.query or url.fragment)):
            identity = approval_hash({"host": url.hostname, "port": port, "database": url.path, "user": url.username})
            return dsn, identity
    except ValueError:
        pass
    raise TaskConflict("O destino da migração precisa apontar para o PostgreSQL descartável em loopback.")


async def source(work, review, target):
    from core.crew.planner_run import host_request

    head = review["result"]["head_sha"]
    result = await host_request(work["approval"]["device_id"], "crew.migration.source", {
        "protocol": PROTOCOL, "assignment_id": str(review["id"]), "head_sha": head, "path": target.path,
    })
    sql = result.get("sql")
    if (result.get("head_sha") != head or result.get("path") != target.path or not isinstance(sql, str)
            or not sql.strip() or not 1 <= len(sql.encode()) <= 16_384 or "\x00" in sql):
        raise TaskConflict("O Mac não confirmou o arquivo SQL do commit revisado.")
    return sql, hashlib.sha256(sql.encode()).hexdigest()


async def apply(dsn, scope, sql):
    """O efeito e seu recibo são gravados na mesma transação do destino."""
    key = approval_hash({"repo": scope["repo"], "path": scope["path"]})
    conn = await asyncpg.connect(dsn, timeout=4, command_timeout=8)
    try:
        async with conn.transaction():
            privileged = await conn.fetchval("""
                SELECT rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls
                    OR pg_has_role('pg_execute_server_program', 'MEMBER')
                    OR pg_has_role('pg_read_server_files', 'MEMBER') OR pg_has_role('pg_write_server_files', 'MEMBER')
                FROM pg_roles WHERE rolname = current_user
            """)
            if privileged:
                raise TaskConflict("Configure uma conta sem privilégios de administração para o banco descartável.")
            await conn.execute("""
                SET LOCAL search_path TO public;
                SET LOCAL lock_timeout = '3s';
                SET LOCAL statement_timeout = '5s'
            """)
            await conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('neo_planner_migration', 0))")
            await conn.execute("CREATE SCHEMA IF NOT EXISTS neo_planner")
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS neo_planner.migration_receipt (
                    migration_key text PRIMARY KEY, sql_sha text NOT NULL, head_sha text NOT NULL,
                    applied_at timestamptz NOT NULL DEFAULT now()
                )
            """)
            row = await conn.fetchrow("""
                SELECT sql_sha, head_sha, applied_at FROM neo_planner.migration_receipt WHERE migration_key = $1
            """, key)
            if row is None:
                # EXECUTE dentro de DO impede COMMIT/ROLLBACK do arquivo aprovado.
                await conn.execute("SELECT set_config('neo_planner.sql', $1, true)", sql)
                await conn.execute("""
                    DO $neo$ BEGIN EXECUTE current_setting('neo_planner.sql'); END; $neo$
                """)
                row = await conn.fetchrow("""
                    INSERT INTO neo_planner.migration_receipt (migration_key, sql_sha, head_sha)
                    VALUES ($1, $2, $3) RETURNING sql_sha, head_sha, applied_at
                """, key, scope["sql_sha"], scope["head_sha"])
            elif row["sql_sha"] != scope["sql_sha"]:
                raise TaskConflict("O destino já tem um recibo desse arquivo com conteúdo diferente.")
            return {"id": key, "applied_head": row["head_sha"], "applied_at": row["applied_at"].isoformat()}
    finally:
        await conn.close(timeout=3)
