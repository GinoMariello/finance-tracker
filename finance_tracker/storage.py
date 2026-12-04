"""Save and read a user's transactions. Call these inside session_scope(engine, user_id)."""
import datetime as dt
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


@dataclass(frozen=True)
class MonthSummary:
    month: str  # "2026-11"
    money_in: Decimal
    money_out: Decimal  # negative, like the transactions it adds up

    @property
    def net(self) -> Decimal:
        return self.money_in + self.money_out


def list_transactions(
    session: Session, user_id: int, *, month: dt.date | None = None, search: str | None = None
) -> list[Transaction]:
    """All of a user's transactions, oldest first. month: any date in the month wanted."""
    query = select(StoredTransaction).where(
        StoredTransaction.user_id == user_id  # RLS enforces this too; filtering here is defense in depth
    )
    if month:
        start = month.replace(day=1)
        end = (start + dt.timedelta(days=32)).replace(day=1)
        query = query.where(StoredTransaction.date >= start, StoredTransaction.date < end)
    if search:
        # autoescape: a "%" or "_" the user types is matched literally, not as a SQL wildcard
        query = query.where(StoredTransaction.description.icontains(search, autoescape=True))
    rows = session.scalars(query.order_by(StoredTransaction.date, StoredTransaction.id))
    return [Transaction(r.date, r.description, r.amount) for r in rows]


def monthly_summary(transactions: list[Transaction]) -> list[MonthSummary]:
    totals: dict[str, list[Decimal]] = {}
    for t in transactions:
        money = totals.setdefault(t.date.strftime("%Y-%m"), [Decimal(0), Decimal(0)])
        money[0 if t.amount > 0 else 1] += t.amount
    return [MonthSummary(month, money_in, money_out) for month, (money_in, money_out) in sorted(totals.items())]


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
