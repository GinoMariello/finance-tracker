"""Turn a bank's CSV export into a list of Transactions.

Each bank gets its own parser behind one shared interface (BankParser), so
supporting a new bank means adding a class, not editing the existing ones.
"""
import csv
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class Transaction:
    date: date
    description: str
    amount: Decimal  # negative = money out, positive = money in


@dataclass(frozen=True)
class RowError:
    line: int  # line number in the file as a spreadsheet shows it (header = 1)
    reason: str


@dataclass
class ImportResult:
    transactions: list[Transaction] = field(default_factory=list)
    errors: list[RowError] = field(default_factory=list)


class UnknownFormatError(Exception):
    """The file's columns match zero, or more than one, supported bank."""


def parse_amount(raw: str) -> Decimal:
    """'$1,234.56' -> 1234.56, '(12.34)' -> -12.34. Raises ValueError if not a number."""
    s = raw.strip().replace(",", "").replace("$", "")
    if s.startswith("(") and s.endswith(")"):
        s = "-" + s[1:-1]
    try:
        amount = Decimal(s)
    except InvalidOperation:
        raise ValueError(f"amount {raw!r} is not a number") from None
    if not amount.is_finite():  # Decimal happily accepts "NaN" and "Infinity"
        raise ValueError(f"amount {raw!r} is not a number")
    return amount


class BankParser(Protocol):
    name: str

    def matches(self, headers: set[str]) -> bool: ...

    def parse_row(self, row: dict[str, str]) -> Transaction: ...


class ChaseParser:
    """Chase credit card: one signed Amount column, MM/DD/YYYY dates."""

    name = "Chase"

    def matches(self, headers: set[str]) -> bool:
        return {"Transaction Date", "Description", "Amount"} <= headers

    def parse_row(self, row: dict[str, str]) -> Transaction:
        return Transaction(
            date=datetime.strptime(row["Transaction Date"].strip(), "%m/%d/%Y").date(),
            description=row["Description"].strip(),
            amount=parse_amount(row["Amount"]),
        )


class CapitalOneParser:
    """Capital One credit card: unsigned Debit (out) / Credit (in), YYYY-MM-DD dates."""

    name = "Capital One"

    def matches(self, headers: set[str]) -> bool:
        return {"Transaction Date", "Description", "Debit", "Credit"} <= headers

    def parse_row(self, row: dict[str, str]) -> Transaction:
        debit, credit = row["Debit"].strip(), row["Credit"].strip()
        if bool(debit) == bool(credit):
            raise ValueError("expected exactly one of Debit or Credit")
        return Transaction(
            date=date.fromisoformat(row["Transaction Date"].strip()),
            description=row["Description"].strip(),
            amount=-parse_amount(debit) if debit else parse_amount(credit),
        )


PARSERS: tuple[BankParser, ...] = (ChaseParser(), CapitalOneParser())


def pick_parser(headers: set[str], parsers: tuple[BankParser, ...] = PARSERS) -> BankParser:
    hits = [p for p in parsers if p.matches(headers)]
    if len(hits) != 1:
        found = "no" if not hits else "more than one"
        supported = ", ".join(p.name for p in parsers)
        raise UnknownFormatError(f"{found} supported bank matches these columns. Supported: {supported}")
    return hits[0]


def import_csv(path: Path, parsers: tuple[BankParser, ...] = PARSERS, *, strict: bool = True) -> ImportResult:
    """Parse every row, collecting all errors.

    strict (default): any bad row means nothing is imported, so the data is never half-loaded.
    strict=False: good rows are kept. Re-uploading the fixed file will duplicate them
    until duplicate detection exists.
    """
    result = ImportResult()
    with open(path, newline="", encoding="utf-8-sig") as f:  # utf-8-sig drops Excel's BOM
        reader = csv.DictReader(f)
        parser = pick_parser(set(reader.fieldnames or ()), parsers)
        for row in reader:
            # DictReader fills missing cells with None and puts extra cells under key None.
            if None in row or None in row.values():
                result.errors.append(RowError(reader.line_num, "wrong number of columns"))
                continue
            try:
                result.transactions.append(parser.parse_row(row))
            except ValueError as e:
                result.errors.append(RowError(reader.line_num, str(e)))
    if strict and result.errors:
        result.transactions = []
    return result
