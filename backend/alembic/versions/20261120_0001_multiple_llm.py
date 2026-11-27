"""Preserve existing ciphertext, expiry, session binding and active selection.

Safety amendment 2026-11-27: retain the legacy table for pending upgrades.
Revision IDs/ancestry are unchanged. Already-applied databases must NOT rerun
this revision; see 20261127_0001 and docs/llm-workspace-repair.md.
"""
from alembic import context, op
import sqlalchemy as sa
revision = "20261120_0001"
down_revision = "20261112_0002"
branch_labels = depends_on = None
LEGACY = "workspace_llm_configurations_legacy_20261120"

def upgrade():
    if context.is_offline_mode():
        raise RuntimeError("This preservation migration requires online schema inspection.")
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table(LEGACY):
        raise RuntimeError("Legacy archive already exists; inspect schema drift before migrating.")
    expected = {"workspace_id", "provider", "model", "encrypted_api_key", "session_hash", "expires_at"}
    if ({column["name"] for column in inspector.get_columns("workspace_llm_configurations")} != expected
            or inspector.get_pk_constraint("workspace_llm_configurations")["constrained_columns"] != ["workspace_id"]):
        raise RuntimeError("Unexpected credential schema; inspect drift before migrating.")
    # Refuse unknown dependencies rather than silently retargeting them to an archive.
    for table in inspector.get_table_names():
        if any(fk["referred_table"] == "workspace_llm_configurations"
               for fk in inspector.get_foreign_keys(table)):
            raise RuntimeError("Unexpected incoming credential foreign key; review before migrating.")
    op.rename_table("workspace_llm_configurations", LEGACY)
    # Renaming a table does not rename its indexes. Free the live expiry index name.
    op.drop_index("ix_workspace_llm_configurations_expires_at", table_name=LEGACY)
    # An archive must survive workspace expiry/deletion, not cascade away with it.
    foreign_keys = sa.inspect(op.get_bind()).get_foreign_keys(LEGACY)
    if op.get_context().dialect.name == "sqlite":
        # SQLite cannot DROP CONSTRAINT; batch rebuild retains the archived data.
        with op.batch_alter_table(LEGACY, naming_convention={"fk": "fk_%(table_name)s_%(column_0_name)s"}) as batch:
            for fk in foreign_keys:
                batch.drop_constraint(fk["name"] or f"fk_{LEGACY}_{fk['constrained_columns'][0]}", type_="foreignkey")
    else:
        for fk in foreign_keys:
            op.drop_constraint(fk["name"], LEGACY, type_="foreignkey")
    op.create_index("ix_llm_legacy_20261120_expires_at", LEGACY, ["expires_at"])
    op.create_table("workspace_llm_configurations_new",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("workspace_id", sa.String(32), sa.ForeignKey("guest_workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("base_url", sa.String(2048)),
        sa.Column("provider", sa.String(16), nullable=False),
        sa.Column("model", sa.String(255), nullable=False),
        sa.Column("encrypted_api_key", sa.Text(), nullable=False),
        sa.Column("session_hash", sa.String(64)),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False))
    op.execute(f"INSERT INTO workspace_llm_configurations_new (id, workspace_id, active, provider, model, encrypted_api_key, session_hash, expires_at) SELECT workspace_id, workspace_id, true, provider, model, encrypted_api_key, session_hash, expires_at FROM {LEGACY}")
    op.rename_table("workspace_llm_configurations_new", "workspace_llm_configurations")
    op.create_index("ix_workspace_llm_configurations_workspace_id", "workspace_llm_configurations", ["workspace_id"])
    op.create_index("ix_workspace_llm_configurations_expires_at", "workspace_llm_configurations", ["expires_at"])
    op.create_index("uq_workspace_active_llm", "workspace_llm_configurations", ["workspace_id"], unique=True, postgresql_where=sa.text("active"), sqlite_where=sa.text("active = 1"))

def downgrade():
    raise RuntimeError("Multiple credentials cannot be downgraded losslessly. Restore a verified backup.")
