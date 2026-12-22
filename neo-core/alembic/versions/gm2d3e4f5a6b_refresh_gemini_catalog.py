"""Atualiza o Gemini direto nos catálogos já semeados.

Revision ID: gm2d3e4f5a6b
Revises: op1d2e3m4a5n

Dados conferidos em https://ai.google.dev/gemini-api/docs/models (2026-11-29).
Não importa core: a migração precisa continuar reproduzível após novas versões.
Não sobrescreve modelos personalizados, chave, adapter ou estado do provider.
"""

from datetime import datetime
from uuid import uuid4

import sqlalchemy as sa
from alembic import op

revision = "gm2d3e4f5a6b"
down_revision = "op1d2e3m4a5n"
branch_labels = None
depends_on = None

MODELS = (
    ("gemini-3.8-flash", "Gemini 3.8 Flash", "Rápido, tarefas com ferramentas"),
    ("gemini-3.5-flash-lite", "Gemini 3.5 Flash-Lite", "Leve e econômico"),
    ("gemini-3.1-flash-lite", "Gemini 3.1 Flash-Lite", "Econômico"),
    ("gemini-4-hydrogen", "Gemini 4 Hydrogen", "Uso geral e ferramentas"),
    ("gemini-4-neon", "Gemini 4 Neon", "Avançado — API paga"),
    ("gemini-4-argon", "Gemini 4 Argon", "Raciocínio — API paga"),
    ("gemini-4-carbon", "Gemini 4 Carbon", "Mais capaz — API paga"),
)
LEGACY = (
    "gemini-2.5-pro-preview-03-25", "gemini-2.0-flash", "gemini-2.0-flash-lite",
    "gemini-1.5-pro", "gemini-1.5-flash",
)


def upgrade() -> None:
    bind = op.get_bind()
    # Banco novo ainda vazio recebe o catálogo atual na primeira subida.
    provider = bind.execute(sa.text(
        "SELECT adapter FROM llm_provider WHERE name = 'gemini'"
    )).scalar_one_or_none()
    if provider != "gemini":
        return
    models = sa.table(
        "llm_model",
        sa.column("id", sa.Uuid()), sa.column("provider", sa.String()),
        sa.column("model_id", sa.String()), sa.column("label", sa.String()),
        sa.column("description", sa.String()), sa.column("vision", sa.Boolean()),
        sa.column("in_selector", sa.Boolean()), sa.column("position", sa.Integer()),
        sa.column("notes", sa.Text()), sa.column("created_at", sa.DateTime()),
        sa.column("updated_at", sa.DateTime()),
    )
    now = datetime.utcnow()
    existing = set(bind.execute(sa.select(models.c.model_id)).scalars())
    for position, (model_id, label, description) in enumerate(MODELS):
        if model_id in existing:
            continue
        bind.execute(models.insert().values(
            id=uuid4(), provider="gemini", model_id=model_id, label=label,
            description=description, vision=True, in_selector=True, position=position,
            notes="Catálogo oficial Gemini, conferido em 2026-11-29.",
            created_at=now, updated_at=now,
        ))
    bind.execute(models.update().where(
        models.c.provider == "gemini", models.c.model_id.in_(LEGACY),
    ).values(in_selector=False, updated_at=now))
    bind.execute(sa.text(
        "UPDATE llm_provider SET default_model = 'gemini-3.8-flash', updated_at = :now "
        "WHERE name = 'gemini' AND (default_model IS NULL OR default_model = 'gemini-2.0-flash')"
    ), {"now": now})


def downgrade() -> None:
    # Dados podem ter sido editados ou escolhidos em slots após a migração.
    # Preservá-los evita apagar escolhas e não reoferece endpoints aposentados.
    pass
