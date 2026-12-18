"""Server-side admin commands. Run on the server, never exposed on the web.

python -m app.cli grant-platform-admin --email you@example.com --role superadmin
"""

import argparse
import sys

from sqlalchemy.orm import Session

from app.core.database import get_engine
from app.core.tenancy import set_platform_admin_context


def grant_platform_admin(email: str, role: str) -> int:
    from app.modules.identity.service import find_user_by_email
    from app.modules.platform.service import PlatformError, add_admin

    with Session(get_engine()) as db:
        user = find_user_by_email(db, email)
        if user is None:
            print(f"No user with email {email}. Sign up on the website first.", file=sys.stderr)
            return 1
        set_platform_admin_context(db, user.id)
        try:
            add_admin(db, None, email=email, role=role)
        except PlatformError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        db.commit()
    print(f"{email} is now a platform {role}.")
    return 0


def grant_admins_from_settings(db: Session | None = None) -> list[str]:
    """Make each email in PLATFORM_ADMIN_EMAILS a superadmin if it is not an admin yet.
    Safe to run on every start: existing admins are left as they are."""
    from app.core.config import get_settings
    from app.modules.identity.service import find_user_by_email
    from app.modules.platform.models import PlatformAdmin
    from app.modules.platform.service import add_admin

    if db is None:
        with Session(get_engine()) as own:
            notes = grant_admins_from_settings(own)
            own.commit()
            return notes
    emails = [e.strip().lower() for e in get_settings().platform_admin_emails.split(",")]
    notes: list[str] = []
    for email in dict.fromkeys(e for e in emails if e):
        user = find_user_by_email(db, email)
        if user is None:
            notes.append(f"{email}: no account yet, sign up first")
            continue
        set_platform_admin_context(db, user.id)
        if db.get(PlatformAdmin, user.id) is None:
            add_admin(db, None, email=email, role="superadmin")
            notes.append(f"{email}: now a platform superadmin")
    return notes


def app_role_ready(database_url: str) -> bool:
    """True if the app login already works, cannot skip Row-Level Security, and may read and
    write every table. Then provisioning has nothing to do. Any doubt returns False, so the
    full provisioning runs as before."""
    from sqlalchemy import create_engine, pool, text

    from app.core.database import UnsafeDatabaseRole, check_role_is_restricted

    engine = create_engine(
        database_url, poolclass=pool.NullPool, connect_args={"connect_timeout": 10}
    )
    try:
        check_role_is_restricted(engine)
        with engine.connect() as conn:
            missing = conn.execute(
                text(
                    """
                    SELECT count(*) FROM pg_tables t
                    WHERE t.schemaname = 'public'
                      AND NOT has_table_privilege(
                          current_user,
                          format('%I.%I', t.schemaname, t.tablename),
                          'SELECT, INSERT, UPDATE, DELETE')
                    """
                )
            ).scalar_one()
        return missing == 0
    except UnsafeDatabaseRole:
        raise
    except Exception:
        return False
    finally:
        engine.dispose()


def provision_db_role() -> int:
    """Create the restricted app login using the owner login (or update its password).

    The app login cannot skip Row-Level Security: no superuser, no BYPASSRLS. It may only
    read and write table rows. Safe to run on every start. Stops with an error if the
    login exists but is not safe.
    """
    from psycopg import sql
    from sqlalchemy import create_engine, pool, text

    from app.core.config import get_settings
    from app.core.database import check_role_is_restricted

    s = get_settings()
    if not (s.migration_database_url and s.app_db_password):
        print("provision-db-role: skipped (MIGRATION_DATABASE_URL / APP_DB_PASSWORD not set)")
        return 0
    if app_role_ready(s.database_url):
        # Nothing to change: skip the owner login and its password update (faster start).
        print(f"provision-db-role: '{s.app_db_role}' is ready and restricted (no change needed)")
        return 0
    engine = create_engine(s.migration_database_url, poolclass=pool.NullPool)
    with engine.begin() as conn:
        raw = conn.connection.driver_connection
        role, pw = sql.Identifier(s.app_db_role), sql.Literal(s.app_db_password)
        exists = conn.execute(
            text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": s.app_db_role}
        ).scalar()
        if exists:
            raw.execute(sql.SQL("ALTER ROLE {} WITH LOGIN PASSWORD {}").format(role, pw))
        else:
            raw.execute(
                sql.SQL(
                    "CREATE ROLE {} WITH LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE "
                    "PASSWORD {}"
                ).format(role, pw)
            )
        dbname = sql.Identifier(conn.execute(text("SELECT current_database()")).scalar_one())
        for stmt in (
            "GRANT CONNECT ON DATABASE {db} TO {r}",
            "GRANT USAGE ON SCHEMA public TO {r}",
            "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {r}",
            "GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {r}",
            "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
            "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {r}",
            "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO {r}",
        ):
            raw.execute(sql.SQL(stmt).format(db=dbname, r=role))
    # Prove it: log in as the app login and confirm it cannot skip Row-Level Security.
    check_role_is_restricted(create_engine(s.database_url, poolclass=pool.NullPool))
    print(
        f"provision-db-role: '{s.app_db_role}' is ready and restricted "
        f"({'password updated' if exists else 'created'})"
    )
    return 0


def run_ai_worker() -> int:
    import logging
    import signal

    from app.ai import tasks as _tasks  # noqa: F401  (registers job handlers)
    from app.ai.jobs import Worker
    from app.core.database import session_factory

    logging.basicConfig(level=logging.INFO)
    worker = Worker(session_factory())
    signal.signal(signal.SIGTERM, lambda *_: worker._stop.set())
    worker._loop()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    g = sub.add_parser("grant-platform-admin", help="Make an existing user a platform admin")
    g.add_argument("--email", required=True)
    g.add_argument("--role", choices=["superadmin", "support"], default="superadmin")
    sub.add_parser("provision-db-role", help="Create/update the restricted app database login")
    sub.add_parser("ai-worker", help="Run the background AI worker (separate service)")
    args = parser.parse_args(argv)
    if args.command == "ai-worker":
        return run_ai_worker()
    if args.command == "provision-db-role":
        return provision_db_role()
    if args.command == "grant-platform-admin":
        return grant_platform_admin(args.email, args.role)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
