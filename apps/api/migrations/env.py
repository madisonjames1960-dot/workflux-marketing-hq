"""Alembic environment. Reads DATABASE_URL from the app settings."""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

from app.core.config import get_settings
from app.core.database import Base

config = context.config
# app.serve runs migrations inside the web server's own process: it keeps its own logging.
if config.config_file_name is not None and config.attributes.get("configure_logging", True):
    fileConfig(config.config_file_name)

# Commands that only apply or list migrations never compare the database with the models,
# so they skip importing every model (that import is slow on a small server).
_NO_MODELS_NEEDED = {"upgrade", "downgrade", "current", "stamp", "history", "heads", "show"}


def _needs_models() -> bool:
    if config.attributes.get("skip_models"):
        return False
    cmd = getattr(config.cmd_opts, "cmd", None)
    name = getattr(cmd[0], "__name__", "") if cmd else ""
    return name not in _NO_MODELS_NEEDED


if _needs_models():
    import app.models  # noqa: F401  (registers every table)

target_metadata = Base.metadata


def _url() -> str:
    return get_settings().migration_database_url or get_settings().database_url


def run_migrations_offline() -> None:
    context.configure(
        url=_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connection = config.attributes.get("connection")
    if connection is not None:
        _run(connection)
        return
    engine = create_engine(_url(), poolclass=pool.NullPool)
    with engine.connect() as connection:
        _run(connection)


def _run(connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
