"""Start the API in ONE process: database login check, migrations, then the web server.

Render runs this when the free server wakes up:

    cd apps/api && python -m app.serve

The old start command ran three separate programs (provision-db-role, alembic, uvicorn).
Each one loaded Python and the app again, which takes many seconds on a small free server.
This does the same three steps, but loads everything once and skips work that is not
needed: the owner login is only used when the app login needs fixing, and migrations only
run when the database is behind.
"""

from __future__ import annotations

import logging
import os
import sys
import time
from pathlib import Path

log = logging.getLogger("app.serve")
API_DIR = Path(__file__).resolve().parent.parent


def _step(msg: str, started: float) -> None:
    print(f"start-up: {msg} ({time.monotonic() - started:.1f}s)", flush=True)


def migrate_if_needed() -> str:
    """Bring the database up to date. Returns a short note for the log."""
    from alembic import command
    from alembic.config import Config
    from alembic.runtime.migration import MigrationContext
    from alembic.script import ScriptDirectory
    from sqlalchemy import create_engine, pool

    from app.core.config import get_settings

    s = get_settings()
    cfg = Config(str(API_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_DIR / "migrations"))
    cfg.attributes["configure_logging"] = False
    cfg.attributes["skip_models"] = True
    heads = set(ScriptDirectory.from_config(cfg).get_heads())
    engine = create_engine(s.migration_database_url or s.database_url, poolclass=pool.NullPool)
    try:
        with engine.connect() as conn:
            current = set(MigrationContext.configure(conn).get_current_heads())
            if current == heads:
                return f"database up to date ({', '.join(sorted(heads))})"
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, "head")
            conn.commit()
        before = ", ".join(sorted(current)) or "empty"
        return f"database migrated {before} -> {', '.join(sorted(heads))}"
    finally:
        engine.dispose()


def main() -> int:
    started = time.monotonic()
    os.chdir(API_DIR)
    if str(API_DIR) not in sys.path:
        sys.path.insert(0, str(API_DIR))

    from app.cli import provision_db_role

    code = provision_db_role()
    if code != 0:
        return code
    _step("database login checked", started)

    print(f"start-up: {migrate_if_needed()}", flush=True)
    _step("migrations checked", started)

    import uvicorn

    from app.main import app

    _step("app loaded", started)
    uvicorn.run(
        app,
        # Render routes traffic to this port from outside the container.
        host=os.environ.get("HOST", "0.0.0.0"),  # noqa: S104
        port=int(os.environ.get("PORT", "8800")),
        # One timing line per request comes from the app itself (app.core.timing).
        access_log=False,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
