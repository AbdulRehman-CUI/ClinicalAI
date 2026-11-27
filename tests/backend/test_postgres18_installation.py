"""Pinned full-chain rehearsal with synthetic, separately owned auth objects.

Uses only the localhost-only disposable database fixture. Never copies Neon data.
"""
import os
import subprocess
import sys
from pathlib import Path
from secrets import token_urlsafe
from uuid import uuid4

from alembic import command
from alembic.config import Config
from cryptography.fernet import Fernet
import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError

from app.db.base import Base
from app.db import models  # noqa: F401
from tests.backend.test_predeployment_postgres import postgres_database  # noqa: F401

ROOT = Path(__file__).resolve().parents[2]
PIN = "20261127_0001"
AUTH_TABLES = ("user", "account", "invitation", "jwks", "member", "organization",
               "project_config", "session", "verification")


def auth_state(connection):
    """Compare synthetic rows AND object identities/definitions/permissions."""
    queries = {
        "schema": "SELECT oid, nspowner, nspacl::text FROM pg_namespace WHERE nspname='neon_auth'",
        "relations": "SELECT c.oid,c.relname,c.relkind,c.relowner,c.relacl::text,c.relrowsecurity FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='neon_auth' ORDER BY c.relname",
        "columns": "SELECT c.relname,a.attname,a.atttypid,a.atttypmod,a.attnotnull,pg_get_expr(d.adbin,d.adrelid) FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace LEFT JOIN pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum WHERE n.nspname='neon_auth' AND a.attnum>0 AND NOT a.attisdropped ORDER BY c.relname,a.attnum",
        "constraints": "SELECT conrelid,conname,pg_get_constraintdef(oid) FROM pg_constraint WHERE connamespace='neon_auth'::regnamespace ORDER BY conrelid,conname",
        "indexes": "SELECT indexname,indexdef FROM pg_indexes WHERE schemaname='neon_auth' ORDER BY indexname",
        "policies": "SELECT * FROM pg_policies WHERE schemaname='neon_auth' ORDER BY tablename,policyname",
        "functions": "SELECT p.oid,p.proowner,p.proacl::text,pg_get_functiondef(p.oid) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='neon_auth' ORDER BY p.oid",
        "triggers": "SELECT t.oid,pg_get_triggerdef(t.oid) FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='neon_auth' ORDER BY t.oid",
        "sequence": "SELECT last_value,is_called FROM neon_auth.protected_sequence",
    }
    result = {key: connection.execute(text(query)).fetchall() for key, query in queries.items()}
    result["rows"] = {table: connection.execute(text(f'SELECT * FROM neon_auth."{table}" ORDER BY id')).fetchall()
                      for table in AUTH_TABLES}
    return result


def test_pinned_pg18_installation_preserves_separate_auth(postgres_database, monkeypatch):
    admin = create_engine(postgres_database)
    role = "clinicalai_install_" + uuid4().hex
    role_created = False
    target = make_url(postgres_database).set(username=role).render_as_string(hide_password=False)
    runtime = None
    try:
        with admin.begin() as db:
            assert 180000 <= int(db.scalar(text("SHOW server_version_num"))) < 190000, "This rehearsal requires PostgreSQL 18"
            assert inspect(db).get_table_names(schema="public") == []
            db.execute(text("CREATE SCHEMA neon_auth"))
            for table in AUTH_TABLES:
                db.execute(text(f'CREATE TABLE neon_auth."{table}" (id integer PRIMARY KEY, label text NOT NULL UNIQUE CHECK (label <> \'\'), created_at timestamptz NOT NULL DEFAULT now())'))
                db.execute(text(f'INSERT INTO neon_auth."{table}" (id,label) VALUES (1,:label)'), {"label": "synthetic-" + table})
            for table in ("account", "session"):
                db.execute(text(f'ALTER TABLE neon_auth."{table}" ADD COLUMN user_id integer REFERENCES neon_auth."user"(id)'))
                db.execute(text(f'UPDATE neon_auth."{table}" SET user_id=1'))
                db.execute(text(f'CREATE INDEX ix_{table}_user ON neon_auth."{table}"(user_id)'))
            db.execute(text('ALTER TABLE neon_auth."user" ENABLE ROW LEVEL SECURITY'))
            db.execute(text('CREATE POLICY synthetic_read ON neon_auth."user" FOR SELECT USING (true)'))
            db.execute(text("CREATE FUNCTION neon_auth.keep_row() RETURNS trigger LANGUAGE plpgsql AS 'BEGIN RETURN NEW; END'"))
            db.execute(text('CREATE TRIGGER synthetic_trigger BEFORE UPDATE ON neon_auth."user" FOR EACH ROW EXECUTE FUNCTION neon_auth.keep_row()'))
            db.execute(text("CREATE SEQUENCE neon_auth.protected_sequence START 41"))
            db.execute(text("SELECT nextval('neon_auth.protected_sequence')"))
            db.execute(text(f'CREATE ROLE "{role}" LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE'))
            role_created = True
            db.execute(text(f'GRANT USAGE, CREATE ON SCHEMA public TO "{role}"'))
            db.execute(text("REVOKE ALL ON SCHEMA neon_auth FROM PUBLIC"))
            db.execute(text(f'GRANT USAGE ON SCHEMA neon_auth TO "{role}"'))
        with admin.connect() as db:
            before = auth_state(db)
            assert len(before["indexes"]) == 20

        # Same schema scope as the observed database, with no managed-schema rights.
        monkeypatch.setenv("PGOPTIONS", "-c search_path=public")
        runtime = create_engine(target)
        with runtime.connect() as db:
            assert not db.scalar(text("SELECT has_schema_privilege('neon_auth','CREATE')"))
            assert not db.scalar(text('SELECT has_table_privilege(\'neon_auth."user"\',\'SELECT\')'))
            assert db.scalar(text("SELECT current_schema()")) == "public"
        cfg = Config(str(ROOT / "backend/alembic.ini"))
        cfg.attributes.update(database_url=target, configure_logger=False)
        command.upgrade(cfg, PIN)  # Run every migration, never create_all or stamp.
        with admin.connect() as db:
            assert auth_state(db) == before

        with runtime.connect() as db:
            inspector = inspect(db)
            assert db.scalar(text("SELECT version_num FROM alembic_version")) == PIN
            archives = {"workspace_llm_configurations_legacy_20261120", "workspace_llm_configurations_snapshot_20261127"}
            assert set(inspector.get_table_names()) == set(Base.metadata.tables) | archives | {"alembic_version"}
            for table in Base.metadata.sorted_tables:
                actual = {col["name"]: col for col in inspector.get_columns(table.name)}
                assert set(actual) == set(table.columns.keys())
                for col in table.columns:
                    assert actual[col.name]["nullable"] == col.nullable
                    assert actual[col.name]["type"]._type_affinity == col.type._type_affinity
                    if hasattr(col.type, "length"):
                        assert actual[col.name]["type"].length == col.type.length
                assert inspector.get_pk_constraint(table.name)["constrained_columns"] == [col.name for col in table.primary_key]
                expected_fks = {(tuple(fk.parent.name for fk in constraint.elements), constraint.referred_table.name,
                                 tuple(fk.column.name for fk in constraint.elements)) for constraint in table.foreign_key_constraints}
                actual_fks = {(tuple(fk["constrained_columns"]), fk["referred_table"], tuple(fk["referred_columns"])) for fk in inspector.get_foreign_keys(table.name)}
                assert actual_fks == expected_fks
            for archive in archives:
                assert db.scalar(text(f"SELECT count(*) FROM {archive}")) == 0
                assert not inspector.get_foreign_keys(archive)
            indexes = {idx["name"]: idx for idx in inspector.get_indexes("workspace_llm_configurations")}
            assert indexes["uq_workspace_active_llm"]["unique"]
            assert "active" in str(indexes["uq_workspace_active_llm"]["dialect_options"]["postgresql_where"])
            assert {"ix_workspace_llm_configurations_workspace_id", "ix_workspace_llm_configurations_expires_at"} <= indexes.keys()
            checks = inspector.get_check_constraints("medical_reports")
            assert any("DOCX" in check["sqltext"] and "TXT" in check["sqltext"] for check in checks)

        env = os.environ | {
            "DATABASE_URL": target, "DIRECT_DATABASE_URL": "", "VERCEL": "1",
            "ENVIRONMENT": "production", "DEBUG": "false",
            "WORKSPACE_SIGNING_SECRET": token_urlsafe(32), "LLM_ENCRYPTION_KEY": Fernet.generate_key().decode(),
            "FRONTEND_URL": "https://clinicalai.example.test", "ALLOWED_CORS_ORIGINS": "https://clinicalai.example.test",
            "STORAGE_PROVIDER": "s3", "STORAGE_BUCKET": "synthetic-local-only", "STORAGE_REGION": "us-east-1",
            "STORAGE_ACCESS_KEY_ID": "synthetic-local-only", "STORAGE_SECRET_ACCESS_KEY": "synthetic-local-only",
        }
        code = '''
from fastapi.testclient import TestClient
from app.main import app
origin='https://clinicalai.example.test'
with TestClient(app,base_url=origin) as client:
    assert client.get('/api/v1/health').status_code == 200
    readiness=client.get('/api/v1/readiness')
    assert readiness.status_code == 200 and readiness.json()['database']['ready']
    assert client.get('/api/v1/llm/providers').status_code == 200
    headers={'Origin':origin,'x-clinicalai-request':'1'}
    response=client.post('/api/v1/workspace',headers=headers)
    assert response.status_code == 204
    cookie=response.headers['set-cookie']
    assert all(item in cookie for item in ('__Host-','HttpOnly','Secure','SameSite=lax','Path=/'))
    assert 'Domain=' not in cookie
    original=dict(client.cookies)
    assert client.post('/api/v1/workspace',headers=headers).status_code == 204
    assert dict(client.cookies) == original
    configs=client.get('/api/v1/llm/configs')
    assert configs.status_code == 200 and configs.json()['data'] == []
    status=client.get('/api/v1/llm/config')
    assert status.status_code == 200 and not status.json()['data']['configured']
'''
        result = subprocess.run([sys.executable, "-c", code], cwd=ROOT / "backend", env=env,
                                capture_output=True, text=True, timeout=60)
        assert result.returncode == 0, result.stdout + result.stderr
        with runtime.connect() as db:
            assert db.scalar(text("SELECT count(*) FROM guest_workspaces")) == 1
        # Prove the new unique active constraint and live workspace FK enforce writes.
        with runtime.begin() as db:
            workspace = db.scalar(text("SELECT id FROM guest_workspaces"))
            db.execute(text("INSERT INTO workspace_llm_configurations (id,workspace_id,active,provider,model,encrypted_api_key,expires_at) VALUES (:id,:owner,true,'openai','model','synthetic','2030-01-01')"), {"id": "a" * 32, "owner": workspace})
        with pytest.raises(IntegrityError):
            with runtime.begin() as db:
                db.execute(text("INSERT INTO workspace_llm_configurations (id,workspace_id,active,provider,model,encrypted_api_key,expires_at) VALUES (:id,:owner,true,'openai','model','synthetic','2030-01-01')"), {"id": "b" * 32, "owner": workspace})
        with pytest.raises(IntegrityError):
            with runtime.begin() as db:
                db.execute(text("INSERT INTO workspace_llm_configurations (id,workspace_id,active,provider,model,encrypted_api_key,expires_at) VALUES (:id,:owner,false,'openai','model','synthetic','2030-01-01')"), {"id": "c" * 32, "owner": "d" * 32})
        with admin.connect() as db:
            assert auth_state(db) == before
    finally:
        if runtime is not None:
            runtime.dispose()
        if role_created:
            # Local throwaway role only; preserve all objects until the DB fixture drops it.
            with admin.begin() as db:
                db.execute(text(f'REASSIGN OWNED BY "{role}" TO postgres'))
                db.execute(text(f'REVOKE USAGE, CREATE ON SCHEMA public FROM "{role}"'))
                db.execute(text(f'REVOKE USAGE ON SCHEMA neon_auth FROM "{role}"'))
                db.execute(text(f'DROP ROLE "{role}"'))
        admin.dispose()
