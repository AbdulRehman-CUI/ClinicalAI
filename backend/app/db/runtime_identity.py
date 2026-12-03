"""Temporary, once-per-process runtime identity diagnostic; no application data."""
from __future__ import annotations

import json
import logging
import os
import re
from threading import Lock

from sqlalchemy.engine import Engine

_lock = Lock()
_attempted = False
logger = logging.getLogger(__name__)


def _safe(value: object, pattern: str, secrets: set[str]) -> str | None:
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        return None
    return None if any(secret in value for secret in secrets if secret) else value


def log_runtime_identity_once(engine: Engine) -> None:
    """Read the runtime connection, never DIRECT_DATABASE_URL; fail without details.

    Only PostgreSQL is inspected. A failed attempt is not retried in this process.
    Serverless cold starts can each emit a line; no database marker is written.
    """
    global _attempted
    if engine.dialect.name != "postgresql":
        return
    with _lock:
        if _attempted:
            return
        _attempted = True
    try:
        # Do not stringify the engine, URL, connection, exception or driver info.
        secrets = {engine.url.username or "", engine.url.password or ""}
        for key, value in engine.url.query.items():
            if key not in {"host", "port", "dbname", "sslmode", "channel_binding", "connect_timeout"}:
                secrets.update(value if isinstance(value, tuple) else (value,))
        secrets.update(os.environ.get(key, "") for key in (
            "LLM_ENCRYPTION_KEY", "WORKSPACE_SIGNING_SECRET", "SECRET_KEY",
        ))
        with engine.connect() as connection:
            connection.exec_driver_sql("SET TRANSACTION READ ONLY")
            connection.exec_driver_sql("SET LOCAL statement_timeout = '3s'")
            connection.exec_driver_sql("SET LOCAL lock_timeout = '1s'")
            row = connection.exec_driver_sql(
                "SELECT current_database(), current_schema(), "
                "current_setting('search_path'), current_user, session_user, "
                "current_setting('transaction_read_only')"
            ).one()
            if row[5] != "on":
                raise RuntimeError("Read-only transaction required")
            info = connection.connection.driver_connection.info
            secrets.update((row[3], row[4], info.user))
            # libpq reports the selected host, including URL host overrides/poolers.
            # Do not report a DNS identity when hostaddr independently overrides it.
            alternate_target = {"hostaddr", "service"} & engine.url.query.keys()
            # psycopg also supplies hostaddr after ordinary DNS resolution, so
            # test explicit overrides rather than the driver's resolved address.
            alternate_target = alternate_target or os.environ.get("PGHOSTADDR") or os.environ.get("PGSERVICE")
            host = None if alternate_target else info.host
            payload = {
                "hostname": _safe(host, r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}", secrets),
                "database": _safe(row[0], r"[A-Za-z_][A-Za-z0-9_$-]{0,62}", secrets),
                "schema": _safe(row[1], r"[A-Za-z_][A-Za-z0-9_$-]{0,62}", secrets),
                "search_path": _safe(row[2], r'[A-Za-z0-9_$", -]{1,512}', secrets),
                "commit": _safe(os.environ.get("VERCEL_GIT_COMMIT_SHA"), r"[a-fA-F0-9]{40}", secrets),
            }
            connection.rollback()
        logger.info("Database runtime identity: %s", json.dumps(payload, sort_keys=True))
    except Exception:
        # Driver/SQL exceptions can include DSNs, usernames, passwords and params.
        logger.warning("Database runtime identity unavailable; details suppressed.")
