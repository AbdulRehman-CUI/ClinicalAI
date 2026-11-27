"""Snapshot the current configuration state, including already-migrated databases.

This is not a reconstruction of the legacy table dropped by the original
20261120_0001. Recovering that historical table requires an external backup.
"""
from alembic import op
import sqlalchemy as sa

revision = "20261127_0001"
down_revision = "20261120_0001"
branch_labels = depends_on = None
SNAPSHOT = "workspace_llm_configurations_snapshot_20261127"


def upgrade():
    # No FK: cleanup of live workspaces must not erase this recovery snapshot.
    # Explicit, separate PK name avoids collisions with both historical schemas.
    op.create_table(
        SNAPSHOT,
        sa.Column("id", sa.String(32), nullable=False),
        sa.Column("workspace_id", sa.String(32), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("base_url", sa.String(2048)),
        sa.Column("provider", sa.String(16), nullable=False),
        sa.Column("model", sa.String(255), nullable=False),
        sa.Column("encrypted_api_key", sa.Text(), nullable=False),
        sa.Column("session_hash", sa.String(64)),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_llm_snapshot_20261127"),
    )
    columns = "id, workspace_id, active, base_url, provider, model, encrypted_api_key, session_hash, expires_at"
    op.execute(f"INSERT INTO {SNAPSHOT} ({columns}) SELECT {columns} FROM workspace_llm_configurations")


def downgrade():
    raise RuntimeError("Retain recovery snapshots; use a reviewed forward repair or verified restore.")
