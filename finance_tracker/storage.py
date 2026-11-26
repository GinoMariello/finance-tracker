"""Save and read a user's transactions. Call these inside session_scope(engine, user_id)."""
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from finance_tracker.db import StoredTransaction
from finance_tracker.dedup import rows_to_add
from finance_tracker.importer import Transaction

CENT = Decimal("0.01")


@dataclass(frozen=True)
class SaveSummary:
    added: int
    skipped: int  # already stored (duplicates from a re-import or overlapping statement)


def list_transactions(session: Session, user_id: int) -> list[Transaction]:
    rows = session.scalars(
        select(StoredTransaction)
        .where(StoredTransaction.user_id == user_id)  # RLS enforces this too; filtering here is defense in depth
        .order_by(StoredTransaction.date, StoredTransaction.id)
    )
    return [Transaction(r.date, r.description, r.amount) for r in rows]


def save_transactions(session: Session, user_id: int, transactions: list[Transaction]) -> SaveSummary:
    for t in transactions:
        if t.amount != t.amount.quantize(CENT):  # NUMERIC(14,2) would silently round it
            raise ValueError(f"amount {t.amount} has more than 2 decimal places")
    if not transactions:
        return SaveSummary(added=0, skipped=0)

    # Two imports for the same user at once would both see the same "missing" rows and both insert them.
    # This lock makes the second wait until the first commits.
    session.execute(text("SELECT pg_advisory_xact_lock(:uid)"), {"uid": user_id})

    # Only stored rows inside the file's date range can match, so don't load the rest.
    dates = [t.date for t in transactions]
    stored = session.scalars(
        select(StoredTransaction).where(
            StoredTransaction.user_id == user_id,
            StoredTransaction.date.between(min(dates), max(dates)),
        )
    )
    new = rows_to_add(transactions, [Transaction(r.date, r.description, r.amount) for r in stored])

    session.add_all(
        StoredTransaction(user_id=user_id, date=t.date, description=t.description, amount=t.amount) for t in new
    )
    session.flush()
    return SaveSummary(added=len(new), skipped=len(transactions) - len(new))
