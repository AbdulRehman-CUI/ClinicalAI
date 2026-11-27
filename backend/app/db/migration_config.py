"""Migration-only targeting. Never instantiate runtime Settings here."""
from pathlib import Path
import os

from alembic.util import CommandError
from dotenv import dotenv_values
from sqlalchemy.engine import URL, make_url

ROOT = Path(__file__).resolve().parents[3]


def migration_url(config, options=None) -> URL:
    options = options or {}
    # Programmatic callers explicitly supply their target (local startup/tests).
    value = config.attributes.get("database_url")
    if value is None:
        target = options.get("database", "direct")
        if target not in {"direct", "runtime"}:
            raise CommandError("Use -x database=direct or -x database=runtime.")
        key = "DIRECT_DATABASE_URL" if target == "direct" else "DATABASE_URL"
        # An explicit empty process variable masks the file; no cross-key fallback.
        values = dotenv_values(ROOT / ".env", interpolate=False)
        value = os.environ.get(key, values.get(key))
        if not value:
            raise CommandError(f"Set {key} for the explicitly selected migration target.")
    try:
        url = make_url(value)
        if url.drivername in {"postgres", "postgresql", "postgresql+psycopg"}:
            url = url.set(drivername="postgresql+psycopg")
            if not url.host or not url.database or not url.username:
                raise ValueError()
            # Disallow libpq alternate targets that can override the visible host.
            if set(url.query) - {"sslmode", "channel_binding", "connect_timeout", "application_name"}:
                raise CommandError("Unsupported PostgreSQL URL options; use a direct, explicit target.")
            local = url.host in {"localhost", "127.0.0.1", "::1"}
            if not local:
                if options.get("allow_remote") != "true":
                    raise CommandError("Remote migration access requires explicit -x allow_remote=true.")
                if url.query.get("sslmode") not in {"require", "verify-ca", "verify-full"}:
                    raise CommandError("Remote PostgreSQL migrations require explicit TLS.")
            if "-pooler." in url.host:
                raise CommandError("Use the direct PostgreSQL endpoint for migrations.")
            return url
        if url.drivername == "sqlite" and url.database and not url.query:
            if url.database != ":memory:" and not Path(url.database).is_absolute():
                url = url.set(database=(ROOT / url.database).resolve().as_posix())
            return url
    except (ValueError, TypeError):
        pass
    except CommandError:
        raise
    except Exception:
        # SQLAlchemy parser errors can contain the input; never echo it.
        pass
    raise CommandError("Invalid migration target; use an explicit SQLite or PostgreSQL URL.")
