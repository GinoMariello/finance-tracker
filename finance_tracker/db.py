"""Database connection, table models, and the per-user transaction scope.

The app connects as finance_app, a role that row-level security applies to.
Tables are created by Alembic (migrations/), not by these models.
"""
import datetime as dt
import os
from collections.abc import Generator
from contextlib import contextmanager
from decimal import Decimal

from sqlalchemy import Engine, ForeignKey, Numeric, create_engine, text
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql+psycopg://finance_app@localhost/finance")


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str]
    password_hash: Mapped[str]


class StoredTransaction(Base):
    __tablename__ = "transactions"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    date: Mapped[dt.date]
    description: Mapped[str]
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))


def make_engine(url: str = DATABASE_URL) -> Engine:
    return create_engine(url)


@contextmanager
def session_scope(engine: Engine, user_id: int | None = None) -> Generator[Session]:
    """One database transaction: commits on success, rolls back on any exception.

    With user_id, row-level security limits this transaction to that user's transactions.
    set_config(..., true) is SET LOCAL: it ends with the transaction, so it can't leak to the next user
    of a pooled connection.
    """
    with Session(engine) as session, session.begin():
        if user_id is not None:
            session.execute(text("SELECT set_config('app.user_id', :uid, true)"), {"uid": str(user_id)})
        yield session
