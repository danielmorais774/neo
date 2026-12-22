"""Migração do catálogo já existente: preserva chaves e escolhas do painel."""

import importlib.util
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, select

from core.llm import catalog, catalog_seed
from core.llm.gemini_provider import GeminiProvider
from db.models.llm_catalog import LLMModel, LLMProvider


def _migration():
    path = Path(__file__).parents[1] / "alembic/versions/gm2d3e4f5a6b_refresh_gemini_catalog.py"
    spec = importlib.util.spec_from_file_location("gemini_upgrade", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("default", ["gemini-2.0-flash", "gemini-custom"])
def test_existing_catalog_upgrade_preserves_credentials_and_customizations(default):
    migration = _migration()
    engine = create_engine("sqlite://")
    LLMProvider.__table__.create(engine)
    LLMModel.__table__.create(engine)
    with engine.begin() as connection:
        now = datetime.utcnow()
        connection.execute(LLMProvider.__table__.insert().values(
            name="gemini", label="Meu Gemini", adapter="gemini", enabled=False,
            api_key_encrypted=b"encrypted-test-value", default_model=default,
            created_at=now, updated_at=now,
        ))
        for model_id, shown in [("gemini-2.0-flash", True), ("gemini-custom", True),
                                ("gemini-3.8-flash", False)]:
            connection.execute(LLMModel.__table__.insert().values(
                id=uuid4(), created_at=now, updated_at=now,
                provider="gemini", model_id=model_id, label="Escolha minha",
                in_selector=shown, position=99,
            ))
        migration.op = Operations(MigrationContext.configure(connection))
        migration.upgrade()
        migration.upgrade()  # Reexecutar não duplica nem apaga ajustes.
        provider = connection.execute(select(LLMProvider.__table__)).mappings().one()
        assert provider["api_key_encrypted"] == b"encrypted-test-value"
        assert provider["label"] == "Meu Gemini"
        assert provider["enabled"] is False
        assert provider["default_model"] == (
            "gemini-3.8-flash" if default == "gemini-2.0-flash" else default
        )
        rows = {r["model_id"]: r for r in connection.execute(
            select(LLMModel.__table__)
        ).mappings()}
        assert len(rows) == len(migration.MODELS) + 2
        assert rows["gemini-2.0-flash"]["in_selector"] is False
        assert rows["gemini-custom"]["in_selector"] is True
        assert rows["gemini-3.8-flash"]["in_selector"] is False
        assert rows["gemini-3.8-flash"]["label"] == "Escolha minha"
        assert rows["gemini-4-hydrogen"]["vision"] is True
        assert rows["gemini-4-hydrogen"]["in_selector"] is True


def test_seed_and_upgrade_offer_same_current_models():
    migration = _migration()
    assert tuple(migration.MODELS) == catalog_seed.SELECTOR["gemini"]
    seed = catalog.build_seed_catalog()
    assert GeminiProvider.DEFAULT_MODEL == "gemini-3.8-flash"
    for model_id, _, _ in migration.MODELS:
        model = seed.model_by_id[model_id]
        assert model.provider == "gemini"
        assert model.vision and model.in_selector
    for model_id in migration.LEGACY:
        assert seed.model_by_id[model_id].in_selector is False
