"""The schema as it stood before Alembic (database/migrations up to 008).

Every statement in baseline.sql is safe to run on a database that already has it,
so new and existing installations upgrade with the same command.
"""
from pathlib import Path

from alembic import op

revision = "0001"
down_revision = None


def upgrade() -> None:
    sql = (Path(__file__).parent.parent / "baseline.sql").read_text(encoding="utf-8")
    op.get_bind().exec_driver_sql(sql)
