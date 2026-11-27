"""Disposable migration tests. No production URLs or keys are read here."""
from pathlib import Path
import os
import shutil
import subprocess
import sys

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from alembic.util import CommandError
from cryptography.fernet import Fernet
import pytest
from sqlalchemy import create_engine, event, inspect, text

from app.db import migration_config
from tests.backend.test_predeployment_postgres import postgres_database  # noqa: F401

ROOT = Path(__file__).resolve().parents[2]
LEGACY = "workspace_llm_configurations_legacy_20261120"
SNAPSHOT = "workspace_llm_configurations_snapshot_20261127"


def config(url):
    cfg = Config(str(ROOT / "backend/alembic.ini"))
    cfg.attributes.update(database_url=url, configure_logger=False)
    return cfg


@pytest.fixture(params=["sqlite", "postgres"])
def database(request, tmp_path):
    if request.param == "postgres":
        return request.getfixturevalue("postgres_database")
    return "sqlite:///" + (tmp_path / "isolated.db").as_posix()


def seed(engine):
    cipher = Fernet(Fernet.generate_key())
    ciphertext = cipher.encrypt(b"synthetic-credential").decode()
    with engine.begin() as db:
        for owner, session, expiry in (("a" * 32, "b" * 64, "2030-01-01"), ("c" * 32, None, "2020-01-01")):
            db.execute(text("INSERT INTO guest_workspaces (id,credential_hash,expires_at) VALUES (:id,:hash,'2031-01-01')"), {"id": owner, "hash": owner * 2})
            db.execute(text("INSERT INTO workspace_llm_configurations (workspace_id,provider,model,encrypted_api_key,session_hash,expires_at) VALUES (:id,'openai','gpt-4.1-mini',:key,:session,:expiry)"), {"id": owner, "key": ciphertext, "session": session, "expiry": expiry})
    return ciphertext


def rows(engine, table, columns="*"):
    order = "workspace_id, id" if "id" in {c["name"] for c in inspect(engine).get_columns(table)} else "workspace_id"
    with engine.connect() as db:
        return db.execute(text(f"SELECT {columns} FROM {table} ORDER BY {order}")).mappings().all()


def test_pending_upgrade_retains_archive_and_ciphertext(database):
    cfg = config(database)
    command.upgrade(cfg, "20261112_0002")
    engine = create_engine(database)
    try:
        ciphertext = seed(engine)
        before = rows(engine, "workspace_llm_configurations")
        if engine.dialect.name == "postgresql":
            with engine.connect() as db:
                original_oid = db.scalar(text("SELECT 'workspace_llm_configurations'::regclass::oid"))
        command.upgrade(cfg, "head")
        assert rows(engine, LEGACY) == before
        live = rows(engine, "workspace_llm_configurations")
        assert rows(engine, SNAPSHOT) == live
        for old, new in zip(before, live):
            assert all(new[key] == value for key, value in old.items())
            assert new["id"] == new["workspace_id"] and new["active"]
            assert new["base_url"] is None
            assert new["encrypted_api_key"].encode() == ciphertext.encode()
        inspector = inspect(engine)
        assert not inspector.get_foreign_keys(LEGACY)
        assert not inspector.get_foreign_keys(SNAPSHOT)
        assert inspector.get_pk_constraint("workspace_llm_configurations")["constrained_columns"] == ["id"]
        assert inspector.get_pk_constraint(LEGACY)["constrained_columns"] == ["workspace_id"]
        assert inspector.get_foreign_keys("workspace_llm_configurations")[0]["options"]["ondelete"] == "CASCADE"
        assert "uq_workspace_active_llm" in {i["name"] for i in inspector.get_indexes("workspace_llm_configurations")}
        if engine.dialect.name == "postgresql":
            with engine.connect() as db:
                assert db.scalar(text(f"SELECT '{LEGACY}'::regclass::oid")) == original_oid
        # Real cleanup must delete the live entries without touching either archive.
        with engine.connect() as db:
            if engine.dialect.name == "sqlite":
                db.exec_driver_sql("PRAGMA foreign_keys=ON")
            db.execute(text("DELETE FROM guest_workspaces"))
            db.commit()
        assert rows(engine, "workspace_llm_configurations") == []
        assert rows(engine, LEGACY) == before
        assert rows(engine, SNAPSHOT) == live
    finally:
        engine.dispose()


def test_already_applied_historical_head_is_not_replayed(database, tmp_path):
    # Execute the actual original migration fixture, never fake the revision with stamp.
    history = tmp_path / "history"
    shutil.copytree(ROOT / "backend/alembic", history)
    shutil.copyfile(ROOT / "tests/fixtures/migrations/20261120_0001_original.py",
                    history / "versions/20261120_0001_multiple_llm.py")
    old = config(database)
    old.set_main_option("script_location", str(history))
    command.upgrade(old, "20261112_0002")
    engine = create_engine(database)
    try:
        seed(engine)
        command.upgrade(old, "20261120_0001")
        # Simulate state added after the historical upgrade, including an inactive entry.
        with engine.begin() as db:
            db.execute(text("INSERT INTO workspace_llm_configurations (id,workspace_id,active,base_url,provider,model,encrypted_api_key,expires_at) VALUES (:id,:owner,false,'https://example.test/v1','custom','model','synthetic-bytes','2030-01-01')"), {"id": "d" * 32, "owner": "a" * 32})
        before = rows(engine, "workspace_llm_configurations")
        command.upgrade(config(database), "head")
        assert rows(engine, "workspace_llm_configurations") == before
        assert rows(engine, SNAPSHOT) == before
        assert not inspect(engine).has_table(LEGACY)  # Cannot invent the lost original.
        command.upgrade(config(database), "head")
        assert rows(engine, SNAPSHOT) == before
    finally:
        engine.dispose()


def test_failure_after_copy_rolls_back_entire_upgrade(database):
    cfg = config(database)
    command.upgrade(cfg, "20261112_0002")
    engine = create_engine(database)
    seed(engine)
    before = rows(engine, "workspace_llm_configurations")

    def fail_after_copy(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith("CREATE UNIQUE INDEX uq_workspace_active_llm"):
            raise RuntimeError("injected migration failure")

    from sqlalchemy.engine import Engine
    event.listen(Engine, "before_cursor_execute", fail_after_copy)
    try:
        with pytest.raises(RuntimeError, match="injected"):
            command.upgrade(cfg, "head")
    finally:
        event.remove(Engine, "before_cursor_execute", fail_after_copy)
    try:
        assert rows(engine, "workspace_llm_configurations") == before
        assert not inspect(engine).has_table(LEGACY)
        assert not inspect(engine).has_table("workspace_llm_configurations_new")
        assert not inspect(engine).has_table(SNAPSHOT)
        with engine.connect() as db:
            assert db.scalar(text("SELECT version_num FROM alembic_version")) == "20261112_0002"
        command.upgrade(cfg, "head")
        assert rows(engine, LEGACY) == before
    finally:
        engine.dispose()


def test_target_loading_is_explicit_and_cwd_independent(tmp_path, monkeypatch):
    monkeypatch.setattr(migration_config, "ROOT", tmp_path)
    monkeypatch.delenv("DIRECT_DATABASE_URL", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    (tmp_path / ".env").write_text("DIRECT_DATABASE_URL=postgresql://user:synthetic@db.example.test/db?sslmode=require\nDATABASE_URL=sqlite:///local.db\n")
    cfg = Config()
    with pytest.raises(CommandError, match="Remote"):
        migration_config.migration_url(cfg)
    assert migration_config.migration_url(cfg, {"database": "runtime"}).database == (tmp_path / "local.db").as_posix()
    monkeypatch.setenv("DIRECT_DATABASE_URL", "")
    with pytest.raises(CommandError, match="Set DIRECT"):
        migration_config.migration_url(cfg)
    monkeypatch.setenv("DIRECT_DATABASE_URL", "literal-placeholder")
    with pytest.raises(CommandError) as error:
        migration_config.migration_url(cfg)
    assert "literal-placeholder" not in str(error.value)


@pytest.mark.parametrize("url,options", [
    ("postgresql://user:synthetic@db.example.test/db?sslmode=disable", {"allow_remote": "true"}),
    ("postgresql://user:synthetic@ep-test-pooler.example.test/db?sslmode=require", {"allow_remote": "true"}),
    ("postgresql://user@localhost/db?host=remote.example.test", {}),
    ("postgresql://user@localhost/db?service=remote", {}),
    ("sqlite://", {}),
])
def test_unsafe_targets_rejected_without_connecting(url, options):
    with pytest.raises(CommandError):
        migration_config.migration_url(config(url), options)


@pytest.mark.parametrize("cwd", [ROOT, ROOT / "backend"])
def test_cli_migrations_need_no_runtime_secrets(database, cwd):
    postgres = database.startswith("postgres")
    env = os.environ | {"DATABASE_URL": "" if postgres else database,
                        "DIRECT_DATABASE_URL": database if postgres else "", "ENVIRONMENT": "production", "VERCEL": "1",
                        "LLM_ENCRYPTION_KEY": "", "WORKSPACE_SIGNING_SECRET": "",
                        "STORAGE_ACCESS_KEY_ID": "", "STORAGE_SECRET_ACCESS_KEY": ""}
    result = subprocess.run([sys.executable, "-m", "alembic", "-c", str(ROOT / "backend/alembic.ini"),
                             "-x", "database=direct" if postgres else "database=runtime", "upgrade", "head"],
                            cwd=cwd, env=env, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr


def test_graph_has_one_head():
    script = ScriptDirectory.from_config(Config(str(ROOT / "backend/alembic.ini")))
    assert script.get_heads() == ["20261127_0001"]
    assert len(list(script.walk_revisions())) == 6
