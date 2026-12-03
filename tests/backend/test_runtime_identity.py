"""Focused identity/redaction tests. Unit tests never open a socket."""
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock, MagicMock

import pytest
from sqlalchemy.engine import make_url

from app.db import runtime_identity as diagnostic

ROOT = Path(__file__).resolve().parents[2]
SHA = "a1" * 20
SYNTHETIC_URL = (
    "postgresql+psycopg://synthetic_user:password%40with%3Aescapes@configured.example.test/neondb"
    "?sslmode=require&token=synthetic-query-secret"
)


@pytest.fixture
def runtime(monkeypatch, caplog):
    monkeypatch.setattr(diagnostic, "_attempted", False)
    monkeypatch.setenv("VERCEL_GIT_COMMIT_SHA", SHA)
    monkeypatch.setenv("LLM_ENCRYPTION_KEY", "synthetic-encryption-secret")
    monkeypatch.setenv("WORKSPACE_SIGNING_SECRET", "synthetic-signing-secret")
    engine = Mock(url=make_url(SYNTHETIC_URL), dialect=SimpleNamespace(name="postgresql"))
    connection = MagicMock()
    engine.connect.return_value = connection
    connection.__enter__.return_value = connection
    connection.connection.driver_connection.info = SimpleNamespace(
        host="selected-pooler.example.test", user="synthetic_user", get_parameters=lambda: {},
    )
    connection.exec_driver_sql.return_value.one.return_value = (
        "neondb", "public", '"$user", public', "synthetic_user", "synthetic_user", "on",
    )
    caplog.set_level(logging.INFO, logger=diagnostic.__name__)
    return engine, connection


def payload(caplog):
    records = [r for r in caplog.records if r.name == diagnostic.__name__]
    assert len(records) == 1
    assert records[0].exc_info is None
    return json.loads(records[0].message.split(": ", 1)[1])


def test_selected_runtime_host_read_only_and_once(runtime, caplog):
    engine, connection = runtime
    diagnostic.log_runtime_identity_once(engine)
    diagnostic.log_runtime_identity_once(engine)
    assert payload(caplog) == {
        "hostname": "selected-pooler.example.test", "database": "neondb",
        "schema": "public", "search_path": '"$user", public', "commit": SHA,
    }
    engine.connect.assert_called_once()
    statements = [call.args[0] for call in connection.exec_driver_sql.call_args_list]
    assert statements[0] == "SET TRANSACTION READ ONLY"
    assert "statement_timeout" in statements[1] and "lock_timeout" in statements[2]
    assert len(statements) == 4 and statements[-1].startswith("SELECT current_database()")
    connection.rollback.assert_called_once()
    connection.commit.assert_not_called()
    assert "configured.example.test" not in caplog.text
    for forbidden in (SYNTHETIC_URL, "synthetic_user", "password", "synthetic-query-secret",
                      "synthetic-encryption-secret", "synthetic-signing-secret", "sslmode"):
        assert forbidden not in caplog.text


@pytest.mark.parametrize("sensitive", [
    "synthetic_user", "password@with:escapes", "synthetic-query-secret",
    "synthetic-encryption-secret", "synthetic-signing-secret", "postgresql://u:p@host/db",
    "public\nFORGED LOG", "public?password=secret",
])
def test_suppresses_sensitive_or_malformed_metadata(runtime, caplog, monkeypatch, sensitive):
    engine, connection = runtime
    monkeypatch.setenv("VERCEL_GIT_COMMIT_SHA", sensitive)
    connection.connection.driver_connection.info.host = sensitive
    connection.exec_driver_sql.return_value.one.return_value = (
        sensitive, sensitive, sensitive, "synthetic_user", "synthetic_user", "on",
    )
    diagnostic.log_runtime_identity_once(engine)
    assert set(payload(caplog).values()) == {None}
    assert sensitive not in caplog.text


@pytest.mark.parametrize("stage", ["connect", "query", "rollback", "read_only"])
def test_failure_is_nonfatal_sanitized_and_not_retried(runtime, caplog, stage):
    engine, connection = runtime
    error = RuntimeError(SYNTHETIC_URL + " synthetic-encryption-secret synthetic-signing-secret")
    if stage == "connect": engine.connect.side_effect = error
    elif stage == "query": connection.exec_driver_sql.side_effect = error
    elif stage == "rollback": connection.rollback.side_effect = error
    else:
        connection.exec_driver_sql.return_value.one.return_value = ("db", "public", "public", "u", "u", "off")
    diagnostic.log_runtime_identity_once(engine)
    diagnostic.log_runtime_identity_once(engine)
    records = [r for r in caplog.records if r.name == diagnostic.__name__]
    assert len(records) == 1
    assert records[0].message == "Database runtime identity unavailable; details suppressed."
    assert records[0].exc_info is None
    engine.connect.assert_called_once()


def test_missing_commit_and_hostaddr_override_are_not_guessed(runtime, caplog, monkeypatch):
    engine, connection = runtime
    monkeypatch.delenv("VERCEL_GIT_COMMIT_SHA")
    engine.url = engine.url.update_query_dict({"hostaddr": "192.0.2.1"})
    diagnostic.log_runtime_identity_once(engine)
    result = payload(caplog)
    assert result["hostname"] is None and result["commit"] is None
    assert "192.0.2.1" not in caplog.text


def test_sqlite_is_untouched(runtime, caplog):
    engine, _ = runtime
    engine.dialect.name = "sqlite"
    diagnostic.log_runtime_identity_once(engine)
    engine.connect.assert_not_called()
    assert not caplog.records


def test_empty_local_postgres_startup_identity():
    """Only run on the explicitly supplied loopback disposable server."""
    target = os.environ.get("TEST_IDENTITY_POSTGRES_URL")
    if not target:
        pytest.skip("requires an isolated local PostgreSQL target")
    url = make_url(target)
    assert url.host in {"127.0.0.1", "localhost"}
    assert set(url.query) <= {"sslmode"}
    from cryptography.fernet import Fernet
    env = os.environ | {
        "DATABASE_URL": target, "DIRECT_DATABASE_URL": "", "VERCEL": "1",
        "ENVIRONMENT": "production", "DEBUG": "false", "VERCEL_GIT_COMMIT_SHA": SHA,
        "LLM_ENCRYPTION_KEY": Fernet.generate_key().decode(),
        "WORKSPACE_SIGNING_SECRET": "synthetic-local-signing-secret-123456789",
        "FRONTEND_URL": "https://web.example.test", "ALLOWED_CORS_ORIGINS": "https://web.example.test",
        "STORAGE_PROVIDER": "s3", "STORAGE_BUCKET": "", "STORAGE_ACCESS_KEY_ID": "",
        "STORAGE_SECRET_ACCESS_KEY": "", "LOG_LEVEL": "INFO", "LOG_FORMAT": "%(message)s",
    }
    code = '''
from fastapi.testclient import TestClient
from sqlalchemy import event, inspect
from app.main import app
from app.db.session import engine
assert inspect(engine).get_table_names() == []
statements = []
event.listen(engine, 'before_cursor_execute', lambda c, cur, statement, p, ctx, many: statements.append(statement))
with TestClient(app) as client:
    assert client.get('/api/v1/health').status_code == 200
    assert client.get('/api/v1/llm/providers').status_code == 200
    assert client.get('/api/v1/readiness').json()['database']['ready'] is False
    assert not any('identity' in path for path in app.openapi()['paths'])
with TestClient(app) as client:
    assert client.get('/api/v1/health').status_code == 200
assert sum(s.startswith('SELECT current_database()') for s in statements) == 1
assert all(s.startswith(('SELECT', 'SET ', 'SHOW')) for s in statements)
assert inspect(engine).get_table_names() == []
'''
    result = subprocess.run([sys.executable, "-c", code], cwd=ROOT / "backend", env=env,
                            capture_output=True, text=True, timeout=40)
    assert result.returncode == 0, result.stdout + result.stderr
    lines = [s for s in result.stderr.splitlines() if s.startswith("Database runtime identity: ")]
    assert len(lines) == 1
    data = json.loads(lines[0].split(": ", 1)[1])
    assert data == {"hostname": url.host, "database": url.database, "schema": "public",
                    "search_path": '"$user", public', "commit": SHA}
    for forbidden in (env["LLM_ENCRYPTION_KEY"], env["WORKSPACE_SIGNING_SECRET"], url.username, url.password):
        if forbidden: assert forbidden not in result.stdout + result.stderr
