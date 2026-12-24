"""Alembic environment for an explicitly supplied SQLAlchemy connection."""

from alembic import context

from titan3d.db.schema import metadata
from titan3d.db.migration import VERSION_TABLE


def run() -> None:
    connection = context.config.attributes["connection"]
    context.configure(
        connection=connection, target_metadata=metadata, version_table=VERSION_TABLE
    )
    with context.begin_transaction():
        context.run_migrations()


# Alembic loads this file as a script, outside the package's normal import path.
if hasattr(context, "config"):
    run()
