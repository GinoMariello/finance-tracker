"""Shared fixtures for tests that need Postgres (finance_test). Needs: brew services start postgresql@17."""
import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

OWNER_URL = os.environ.get("TEST_OWNER_DATABASE_URL", "postgresql+psycopg://localhost/finance_test")
APP_URL = os.environ.get("TEST_DATABASE_URL", "postgresql+psycopg://finance_app@localhost/finance_test")


@pytest.fixture(scope="session")
def owner_engine():
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", OWNER_URL)
    command.downgrade(config, "base")   # rebuild the schema every run, so no leftover change can hide a bug
    command.upgrade(config, "head")
    engine = create_engine(OWNER_URL)
    yield engine
    engine.dispose()


@pytest.fixture
def engine(owner_engine):
    """The app's connection (finance_app role), on empty tables."""
    with owner_engine.begin() as conn:
        conn.execute(text("TRUNCATE users, transactions, sessions RESTART IDENTITY CASCADE"))
    engine = create_engine(APP_URL)
    yield engine
    engine.dispose()
