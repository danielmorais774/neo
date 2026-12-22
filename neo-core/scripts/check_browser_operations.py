"""Exercise the actual Postgres conflict path in an isolated disposable schema.

No JobManager, browser, model or production job is invoked. The schema is
removed in finally. Run from neo-core: python scripts/check_browser_operations.py.
"""
import asyncio
import sys
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from core.jobs.operations import OperationManager
from db.async_client import AsyncPostgresClient
from db.models.agent_job import AgentJob
from shared.config import get_settings


async def main():
    dsn = get_settings().database_url
    admin = create_async_engine(dsn)
    schema = "operation_check_" + uuid4().hex
    engine = None
    try:
        async with admin.begin() as c:
            await c.execute(text(f'CREATE SCHEMA "{schema}"'))
            await c.execute(text(f'CREATE TABLE "{schema}".agent_job (LIKE public.agent_job INCLUDING ALL)'))
        engine = create_async_engine(dsn, connect_args={"server_settings": {"search_path": schema}})
        db = object.__new__(AsyncPostgresClient)
        db.engine = engine
        db.session_factory = async_sessionmaker(engine, expire_on_commit=False)
        uid, sid, turn = uuid4(), uuid4(), uuid4()

        def manager(**kwargs):
            return OperationManager(db, user_id=uid, session_id=sid,
                                    turn_id=kwargs.get("turn", turn), slot=kwargs.get("slot", "main"))

        def job(title):
            return AgentJob(kind="browser", user_id=uid, session_id=sid, title=title,
                            spec_json={"task": title})

        # Distinct pooled connections race against the UNIQUE index.
        results = await asyncio.gather(*(manager().create(job(f"wording {i}")) for i in range(12)))
        ids = {j.id for j, _ in results}
        assert len(ids) == 1 and sum(created for _, created in results) == 1
        stored = await manager().existing()
        original_spec = stored.spec_json.copy()
        await db.update_agent_job(stored.id, status="completed", result_summary="confirmed",
                                  notified_at=stored.created_at)
        # Fresh manager/client lookup simulates reconstruction after restart.
        replay, created = await manager().create(job("another phrasing after success"))
        assert not created and replay.id == stored.id
        assert replay.status == "completed" and replay.result_summary == "confirmed"
        assert replay.notified_at is not None and replay.spec_json == original_spec
        await db.update_agent_job(stored.id, status="failed")
        failed, created = await manager().create(job("retry without new authorization"))
        assert not created and failed.status == "failed"
        assert (await manager(turn=uuid4()).create(job("new turn")))[1]
        assert (await manager(slot="pipeline:1").create(job("independent step")))[1]
        # Several legacy/unkeyed jobs remain legal.
        await db.create_agent_job(job("legacy 1"))
        await db.create_agent_job(job("legacy 2"))
        async with engine.connect() as c:
            count = (await c.execute(text("SELECT count(*) FROM agent_job"))).scalar_one()
        assert count == 5
        print("PASS: 12 concurrent creates -> 1 job; terminal replay; distinct turns/slots; NULL compatibility")
    finally:
        if engine is not None:
            await engine.dispose()
        async with admin.begin() as c:
            await c.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await admin.dispose()


if __name__ == "__main__":
    asyncio.run(main())
