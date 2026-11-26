"""Alembic entry point: connect as the database owner and run pending migrations."""
import os

from alembic import context
from sqlalchemy import create_engine

url = context.config.get_main_option("sqlalchemy.url") or os.environ.get(
    "OWNER_DATABASE_URL", "postgresql+psycopg://localhost/finance"
)

with create_engine(url).connect() as connection:
    context.configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()
