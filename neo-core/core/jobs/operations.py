"""Code-owned identities for asynchronous browser workflows.

The turn is the persisted input message; the slot is assigned by the pipeline,
never a tool argument. One workflow may visit several targets. A distinct
step of the initial plan gets a distinct slot; handoffs/corrections inherit it.
"""
from __future__ import annotations

from uuid import UUID, uuid5, NAMESPACE_URL


class OperationManager:
    def __init__(self, db, *, user_id, session_id, turn_id, slot="main"):
        self.db = db
        self.user_id = user_id
        self.session_id = session_id
        self.operation_id = uuid5(
            NAMESPACE_URL,
            f"neo:browser-operation:v1:{user_id}:{session_id}:{UUID(str(turn_id))}:{slot}",
        )

    def _owned(self, job):
        if job is not None and (job.user_id != self.user_id or job.session_id != self.session_id):
            raise ValueError("operation owner mismatch")
        return job

    async def existing(self):
        # Database failure must stop enqueue; never silently fall back to a new
        # operation when the persistence layer cannot prove whether one exists.
        return self._owned(await self.db.get_agent_job_by_operation(self.operation_id))

    async def create(self, job):
        job.operation_id = self.operation_id
        stored = self._owned(await self.db.create_agent_job(job))
        return stored, stored.id == job.id

    @staticmethod
    def result(job):
        return {
            "ok": True, "job_id": str(job.id),
            "operation_id": str(job.operation_id), "title": job.title,
            "status": job.status, "reused": True,
            "session": (job.spec_json or {}).get("session"),
            "result_summary": job.result_summary or "",
            "note": (
                "Esta operação já tem um job. Não foi criada outra execução. "
                "Use o estado e o resultado existentes; se ainda estiver rodando, "
                "avise que o resultado chegará automaticamente e encerre o turno. "
                "Falha ou timeout não autorizam repetir efeitos automaticamente."
            ),
        }
