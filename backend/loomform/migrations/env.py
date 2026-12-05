"""Alembic environment. The database URL comes from Loomform settings (environment
variables), never from a file in the repo."""
from alembic import context
from sqlalchemy import create_engine, pool

from loomform.config import get_settings
from loomform.models import Base

target_metadata = Base.metadata


def _url() -> str:
    # An engine or URL passed in by loomform.migrate wins (used by tests and the CLI).
    return context.config.attributes.get("url") or get_settings().database_url


def run_migrations_offline() -> None:
    context.configure(url=_url(), target_metadata=target_metadata, literal_binds=True,
                      render_as_batch=True, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = context.config.attributes.get("engine")
    if engine is None:
        url = _url()
        kwargs = {"connect_args": {"timeout": 30}} if url.startswith("sqlite") else {}
        engine = create_engine(url, poolclass=pool.NullPool, **kwargs)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata,
                          render_as_batch=True, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
