"""Turn sensor_readings into a TimescaleDB hypertable (PostgreSQL only).

Revision ID: a1c2e3f4b5d6
Revises: df31194b3480
"""
from alembic import op

revision: str = "a1c2e3f4b5d6"
down_revision: str | None = "df31194b3480"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # SQLite (local development) keeps a plain table; the queries are identical.
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("CREATE EXTENSION IF NOT EXISTS timescaledb")
    op.execute(
        "SELECT create_hypertable('sensor_readings', 'ts', "
        "chunk_time_interval => INTERVAL '7 days', if_not_exists => TRUE, migrate_data => TRUE)"
    )


def downgrade() -> None:
    # A hypertable cannot be converted back in place; dropping the table in the
    # previous revision's downgrade removes it.
    pass
