import os
from logging.config import fileConfig

from sqlalchemy import engine_from_config, pool, text
from sqlalchemy.engine import make_url
from sqlmodel import SQLModel

from alembic import context
from shared.config import get_settings

# Import all models so SQLModel.metadata knows about them
from db.models.user import User  # noqa: F401
from db.models.user_message import UserMessage  # noqa: F401
from db.models.conversation import ConversationSession, ConversationMessage  # noqa: F401
from db.models.user_preference import UserPreference  # noqa: F401
from db.models.pks import (  # noqa: F401
    PKSAuditLog,
    PKSCollection,
    PKSEntity,
    PKSEntityField,
    PKSEntityRelation,
    PKSSpace,
    PKSWorkspace,
    PKSWorkspaceLink,
)
from db.models.dataset import (  # noqa: F401
    DatasetAudit,
    DatasetDefinition,
    SkillInstall,
)

config = context.config

# Keep the migration driver aligned with the dependency installed in the image.
database_url = (
    os.environ.get("DATABASE_URL_SYNC")
    or os.environ.get("DATABASE_URL")
    or config.get_main_option("sqlalchemy.url")
)
if database_url:
    url = make_url(database_url)
    if url.drivername in {"postgresql", "postgresql+asyncpg"}:
        url = url.set(drivername="postgresql+psycopg2")
    config.set_main_option("sqlalchemy.url", url.render_as_string(hide_password=False).replace("%", "%%"))

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = SQLModel.metadata

# Schema dos cadastros generativos (docs/datasets-crud-plan.md §9.4). As tabelas
# de lá nascem em RUNTIME (DDL do instalador) e por isso não estão no
# SQLModel.metadata — sem este filtro, o primeiro `alembic revision
# --autogenerate` proporia DROP TABLE para todo cadastro do usuário.
settings = get_settings()
version_table_schema = settings.database_schema if settings.neo_environment == "development" else None


def include_object(obj, name, type_, reflected, compare_to):
    """Mantém o autogenerate cego para tudo que mora em ``neo_data``."""
    if getattr(obj, "schema", None) == settings.datasets_schema:
        return False
    return True


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        include_object=include_object,
        include_schemas=False,
        version_table_schema=version_table_schema,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_object=include_object,
            include_schemas=False,
            version_table_schema=version_table_schema,
        )

        with context.begin_transaction():
            if version_table_schema and not connection.scalar(
                text("SELECT current_schema() = :schema AND current_user = :schema"),
                {"schema": version_table_schema},
            ):
                raise RuntimeError("O Alembic Dev precisa conectar com a role e o schema neo_dev.")
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
