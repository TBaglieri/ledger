"""Alembic environment. URL priority: config.attributes['database_url'] (used by
ledger.db.testing), then DATABASE_URL, then the dev default."""

from alembic import context
from sqlalchemy import create_engine, pool

from ledger.db import database_url, sqlalchemy_url

config = context.config
url = sqlalchemy_url(config.attributes.get("database_url") or database_url())


def run_migrations_offline() -> None:
    context.configure(url=url, literal_binds=True, dialect_opts={"paramstyle": "named"})
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=None)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
