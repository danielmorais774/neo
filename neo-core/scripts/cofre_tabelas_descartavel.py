"""Aplica só as migrações do Cofre e do gateway num Postgres descartável, sem mexer no alembic_version.

Uso (de neo-core/): python scripts/cofre_tabelas_descartavel.py postgresql://neo@127.0.0.1:55434/etapa_p6
O banco descartável da Oficina só tem as migrações cr*/st*; o aceite da P6 (tests/crew/test_planner_p6.py) usa o
Cofre e o gateway reais e precisa destas tabelas. Nunca rode contra o banco de produção.
"""
import importlib.util
import sys

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine

dsn = sys.argv[1]
paths = ["alembic/versions/m6n7o8p9q0r1_create_service_gateway_tables.py",
         "alembic/versions/p9q0r1s2t3u4_add_openapi_spec_to_connection.py",
         "alembic/versions/o8p9q0r1s2t3_create_credential_table.py",
         "alembic/versions/u4v5w6x7y8z9_add_credential_fields.py"]
engine = create_engine(dsn)
with engine.begin() as conn:
    ctx = MigrationContext.configure(conn)
    with Operations.context(ctx):
        for path in paths:
            spec = importlib.util.spec_from_file_location(path, path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            module.upgrade()
            print("ok", path)
