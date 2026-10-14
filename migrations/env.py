"""Alembic environment using the same validated runtime settings as the app."""

from __future__ import annotations

from logging.config import fileConfig
from typing import Any

import sqlalchemy as sa
from alembic import context
from alembic.ddl.impl import DefaultImpl
from sqlalchemy import engine_from_config, pool

from brain_research.config import load_settings
from brain_research.persistence.models import Base

# Allow Alembic version_num to hold revision IDs > 32 characters (PostgreSQL default is VARCHAR(32))
_orig_version_table_impl = DefaultImpl.version_table_impl


def _custom_version_table_impl(self: Any, *args: Any, **kwargs: Any) -> sa.Table:
    vt = _orig_version_table_impl(self, *args, **kwargs)
    vt.c.version_num.type = sa.String(128)
    return vt


DefaultImpl.version_table_impl = _custom_version_table_impl

config = context.config
settings = load_settings()
config.set_main_option("sqlalchemy.url", settings.database_url.replace("%", "%%"))

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(url=url, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        # If alembic_version was already created with VARCHAR(32), alter column to VARCHAR(128) on PostgreSQL
        try:
            if connection.dialect.name == "postgresql" and connection.dialect.has_table(connection, "alembic_version"):
                connection.execute(
                    sa.text("ALTER TABLE alembic_version ALTER COLUMN version_num TYPE VARCHAR(128)")
                )
                connection.commit()
        except Exception:
            try:
                connection.rollback()
            except Exception:
                pass
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
