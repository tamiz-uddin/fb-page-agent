"""Alembic environment. db.init() passes an open connection in config.attributes.

For the command line (e.g. `alembic revision --autogenerate`), alembic.ini plus
DATABASE_URL (or DATABASE_PATH) in the environment are used instead.
"""
import sys
from pathlib import Path

from alembic import context

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db  # noqa: E402

target_metadata = db.metadata
config = context.config


def run() -> None:
    connection = config.attributes.get("connection")
    if connection is not None:
        _run(connection)
        return
    import sqlalchemy as sa

    engine = sa.create_engine(db._url(None))
    with engine.begin() as conn:
        _run(conn)


def _run(connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        render_as_batch=connection.dialect.name == "sqlite",  # SQLite cannot ALTER most things
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    raise SystemExit("Offline migrations are not supported; run against a database.")
run()
