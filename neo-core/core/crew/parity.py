"""Read the same closed window of Oficina outcomes, attempts and quota coverage."""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import text


async def report(db, user_id: UUID, start: datetime, end: datetime) -> dict:
    if start.utcoffset() is None or end.utcoffset() is None or start >= end:
        raise ValueError("Informe um intervalo crescente com fuso explícito.")
    params = {"user_id": user_id, "start": start, "end": end}
    async with db.get_session() as session:
        await session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
        runs = (await session.execute(text("""
            WITH roots AS (
                SELECT id, recipe, created_at, approved_at, finished_at, status
                FROM crew_task
                WHERE user_id = :user_id AND id = root_id
                    AND created_at >= :start AND created_at < :end
            ), attempts AS (
                SELECT t.root_id, min(a.started_at) AS first_started,
                    count(*) FILTER (WHERE a.payload->'step'->>'kind' = 'correct') AS review_loops
                FROM roots r JOIN crew_task t ON t.user_id = :user_id AND t.root_id = r.id
                JOIN crew_assignment a ON (a.user_id, a.task_id) = (t.user_id, t.id)
                WHERE a.started_at < :end AND a.revision = t.revision
                GROUP BY t.root_id
            ), cohort AS (
                SELECT r.recipe, a.first_started, COALESCE(a.review_loops, 0) AS review_loops,
                    CASE WHEN r.finished_at < :end THEN r.status
                         WHEN r.approved_at < :end THEN 'open' ELSE 'proposed' END AS outcome,
                    CASE WHEN r.finished_at < :end
                         THEN extract(epoch FROM r.finished_at - COALESCE(a.first_started, r.approved_at))
                    END AS duration_s
                FROM roots r LEFT JOIN attempts a ON a.root_id = r.id
            )
            SELECT recipe, count(*) AS submitted, count(first_started) AS started,
                count(*) FILTER (WHERE outcome IN ('delivered', 'merged')) AS delivered,
                count(*) FILTER (WHERE outcome = 'partial') AS partial,
                count(*) FILTER (WHERE outcome = 'failed') AS failed,
                count(*) FILTER (WHERE outcome = 'cancelled') AS cancelled,
                count(*) FILTER (WHERE outcome = 'open') AS open,
                count(*) FILTER (WHERE outcome = 'proposed') AS proposed,
                sum(review_loops)::bigint AS review_loops,
                percentile_cont(0.5) WITHIN GROUP (ORDER BY duration_s) AS duration_p50_s,
                percentile_cont(0.9) WITHIN GROUP (ORDER BY duration_s) AS duration_p90_s
            FROM cohort GROUP BY recipe ORDER BY recipe
        """), params)).mappings().all()
        requests = (await session.execute(text("""
            SELECT q.kind, q.answer->>'decision' AS decision, count(*) AS answered
            FROM crew_request q
            WHERE q.user_id = :user_id AND q.status = 'answered'
                AND q.answered_at >= :start AND q.answered_at < :end
            GROUP BY q.kind, q.answer->>'decision' ORDER BY q.kind, decision
        """), params)).mappings().all()
        legacy = (await session.execute(text("""
            SELECT CASE WHEN spec_json->>'chamado_id' IS NOT NULL THEN 'chamado' ELSE kind END AS entry,
                count(*) AS submitted,
                count(*) FILTER (WHERE started_at < :legacy_end) AS started,
                count(*) FILTER (WHERE finished_at < :legacy_end AND status = 'completed') AS completed,
                count(*) FILTER (WHERE finished_at < :legacy_end AND status IN ('failed', 'timeout')) AS failed,
                count(*) FILTER (WHERE finished_at < :legacy_end AND status = 'cancelled') AS cancelled,
                percentile_cont(0.5) WITHIN GROUP (
                    ORDER BY extract(epoch FROM finished_at - started_at)
                ) FILTER (WHERE finished_at < :legacy_end) AS duration_p50_s
            FROM agent_job
            WHERE user_id = :user_id AND kind IN ('claude_code', 'claude_sessao')
                AND created_at >= :legacy_start AND created_at < :legacy_end
            GROUP BY entry ORDER BY entry
        """), {**params, "legacy_start": start.astimezone(timezone.utc).replace(tzinfo=None),
               "legacy_end": end.astimezone(timezone.utc).replace(tzinfo=None)})).mappings().all()
        quota = (await session.execute(text("""
            SELECT a.provider, a.host, a.label, count(q.hour) AS hours_observed,
                   max(q.peak_pct) AS peak_pct, max(q.observed_at) AS last_observed
            FROM crew_account a LEFT JOIN crew_quota_hour q ON (q.user_id, q.account_id) = (a.user_id, a.id)
                AND q.hour >= :start AND q.hour + interval '1 hour' <= :end
            WHERE a.user_id = :user_id GROUP BY a.id, a.provider, a.host, a.label
            ORDER BY a.provider, a.host, a.label
        """), params)).mappings().all()
    return {
        "start": start.isoformat(), "end": end.isoformat(),
        "runs": [dict(row) for row in runs], "legacy_jobs": [dict(row) for row in legacy],
        "answered_requests": [dict(row) for row in requests],
        "accounts": [{**row, "last_observed": row["last_observed"].isoformat() if row["last_observed"] else None}
                     for row in quota],
    }
