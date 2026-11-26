"""Decide which imported transactions are new, so re-importing a file never double-counts.

A transaction is identified by (date, description, amount). Identical rows can be real
(two $4.85 coffees on the same day), so we count instead of using a set: if a transaction
appears n times in the file and m times already stored, it is added max(0, n - m) times.
"""
from collections import Counter
from collections.abc import Iterable

from finance_tracker.importer import Transaction


def rows_to_add(incoming: list[Transaction], already_stored: Iterable[Transaction]) -> list[Transaction]:
    remaining = Counter(already_stored)  # how many stored copies each transaction can still "absorb"
    added = []
    for t in incoming:  # walk the file in order, so the result keeps the file's order
        if remaining[t] > 0:
            remaining[t] -= 1
        else:
            added.append(t)
    return added
