"""Database engine, session factory and the shared model base."""

from collections.abc import Iterator

from sqlalchemy import MetaData, create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings

# Stable constraint names so Alembic migrations stay predictable.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def get_engine() -> Engine:
    global _engine, _session_factory
    if _engine is None:
        settings = get_settings()
        connect_args: dict = {"connect_timeout": 5}
        if "-pooler." in settings.database_url:
            # Poolers in transaction mode (e.g. Neon's) cannot keep prepared statements.
            connect_args["prepare_threshold"] = None
        _engine = create_engine(
            settings.database_url,
            pool_size=settings.database_pool_size,
            pool_pre_ping=True,
            connect_args=connect_args,
        )
        _session_factory = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)
    return _engine


def session_factory() -> sessionmaker[Session]:
    get_engine()
    if _session_factory is None:
        raise RuntimeError("Database session factory was not initialised")
    return _session_factory


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one session per request, always closed."""
    get_engine()
    if _session_factory is None:
        raise RuntimeError("Database session factory was not initialised")
    session = _session_factory()
    try:
        yield session
    finally:
        session.close()


class UnsafeDatabaseRole(RuntimeError):
    pass


def check_role_is_restricted(engine: Engine) -> None:
    """The app's database login must not be able to skip Row-Level Security.

    Superusers and roles with BYPASSRLS (directly or through a role they belong to, such as
    Neon's neon_superuser) ignore every tenant policy.
    """
    sql = text(
        """
        SELECT bool_or(r.rolsuper) AS super, bool_or(r.rolbypassrls) AS bypass
        FROM pg_roles r
        WHERE pg_has_role(current_user, r.oid, 'USAGE')
        """
    )
    with engine.connect() as conn:
        row = conn.execute(sql).one()
        user = conn.execute(text("SELECT current_user")).scalar_one()
    if row.super or row.bypass:
        raise UnsafeDatabaseRole(
            f"Database login '{user}' can skip Row-Level Security (superuser or BYPASSRLS). "
            "Use the restricted app login in DATABASE_URL (see docs/deploy-staging.md)."
        )


def check_database(session: Session) -> bool:
    session.execute(text("SELECT 1"))
    return True


# Register the tenant-context listener on every Session.
import app.core.tenancy  # noqa: E402, F401
