"""Storage tests against a real Postgres database (fixtures in conftest.py)."""
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

from finance_tracker.auth import UsernameTakenError, authenticate, create_user
from finance_tracker.db import User, session_scope
from finance_tracker.importer import Transaction
from finance_tracker.storage import list_transactions, monthly_summary, save_transactions


def make_user(engine, name="alice", password="correct horse battery") -> int:
    with session_scope(engine) as s:
        return create_user(s, name, password).id


def t(day, description, amount):
    return Transaction(date(2026, 11, day), description, Decimal(amount))


COFFEE = t(3, "DUNKIN", "-4.85")
LUNCH = t(4, "CHIPOTLE", "-12.40")
PAYCHECK = t(5, "PAYROLL GMU", "1250.00")


def save(engine, user_id, rows):
    with session_scope(engine, user_id) as s:
        return save_transactions(s, user_id, rows)


def stored(engine, user_id):
    with session_scope(engine, user_id) as s:
        return list_transactions(s, user_id)


# --- users and passwords --------------------------------------------------------

def test_password_is_stored_only_as_an_argon2_hash(engine):
    make_user(engine, "alice", "correct horse battery")
    with session_scope(engine) as s:
        stored_hash = s.query(User).one().password_hash
    assert "correct horse battery" not in stored_hash
    assert stored_hash.startswith("$argon2id$")


def test_right_password_authenticates_and_wrong_ones_do_not(engine):
    user_id = make_user(engine, "alice", "correct horse battery")
    with session_scope(engine) as s:
        assert authenticate(s, "alice", "correct horse battery").id == user_id
        assert authenticate(s, "ALICE ", "correct horse battery").id == user_id   # username is case-insensitive
        assert authenticate(s, "alice", "wrong password!") is None
        assert authenticate(s, "nobody", "correct horse battery") is None


def test_duplicate_username_is_rejected_regardless_of_case(engine):
    make_user(engine, "alice")
    with pytest.raises(UsernameTakenError):
        make_user(engine, "Alice")


def test_short_password_is_rejected(engine):
    with pytest.raises(ValueError, match="at least 8"):
        make_user(engine, "alice", "short")


# --- saving without duplicates ----------------------------------------------------

def test_saved_transactions_come_back_exactly(engine):
    alice = make_user(engine)
    summary = save(engine, alice, [COFFEE, LUNCH, PAYCHECK])
    assert (summary.added, summary.skipped) == (3, 0)
    assert stored(engine, alice) == [COFFEE, LUNCH, PAYCHECK]   # Decimal amounts round-trip exactly


def test_importing_the_same_statement_twice_adds_nothing(engine):
    alice = make_user(engine)
    statement = [COFFEE, COFFEE, LUNCH]
    save(engine, alice, statement)
    summary = save(engine, alice, statement)
    assert (summary.added, summary.skipped) == (0, 3)
    assert len(stored(engine, alice)) == 3


def test_overlapping_statement_adds_only_the_new_rows(engine):
    alice = make_user(engine)
    save(engine, alice, [COFFEE, LUNCH])
    summary = save(engine, alice, [LUNCH, PAYCHECK])
    assert (summary.added, summary.skipped) == (1, 1)
    assert stored(engine, alice) == [COFFEE, LUNCH, PAYCHECK]


def test_amount_with_more_than_two_decimals_is_rejected_not_rounded(engine):
    alice = make_user(engine)
    with pytest.raises(ValueError, match="2 decimal places"):
        save(engine, alice, [t(3, "ODD", "-4.855")])
    assert stored(engine, alice) == []


# --- isolation between users ---------------------------------------------------------

def test_users_only_see_their_own_transactions(engine):
    alice, bob = make_user(engine, "alice"), make_user(engine, "bob")
    save(engine, alice, [COFFEE])
    save(engine, bob, [LUNCH])
    assert stored(engine, alice) == [COFFEE]
    assert stored(engine, bob) == [LUNCH]


def test_database_hides_other_users_rows_even_without_a_where_clause(engine):
    alice, bob = make_user(engine, "alice"), make_user(engine, "bob")
    save(engine, alice, [COFFEE])
    with session_scope(engine, bob) as s:   # a buggy query that forgot "WHERE user_id = ..."
        assert s.execute(text("SELECT count(*) FROM transactions")).scalar() == 0


def test_without_a_user_set_the_table_looks_empty(engine):
    alice = make_user(engine)
    save(engine, alice, [COFFEE])
    with session_scope(engine) as s:
        assert s.execute(text("SELECT count(*) FROM transactions")).scalar() == 0


def test_cannot_insert_a_row_for_another_user(engine):
    alice, bob = make_user(engine, "alice"), make_user(engine, "bob")
    with pytest.raises(ProgrammingError, match="row-level security"):
        with session_scope(engine, bob) as s:
            s.execute(
                text("INSERT INTO transactions (user_id, date, description, amount) VALUES (:u, '2026-11-03', 'X', 1)"),
                {"u": alice},
            )


def test_app_role_cannot_turn_off_row_level_security(engine):
    with pytest.raises(ProgrammingError, match="must be owner"):
        with session_scope(engine) as s:
            s.execute(text("ALTER TABLE transactions DISABLE ROW LEVEL SECURITY"))


# --- filters and summary ----------------------------------------------------------------

def test_list_filters_by_month_and_case_insensitive_search(engine):
    alice = make_user(engine)
    october = Transaction(date(2026, 10, 31), "DUNKIN", Decimal("-3.00"))
    save(engine, alice, [october, COFFEE, LUNCH])
    with session_scope(engine, alice) as s:
        assert list_transactions(s, alice, month=date(2026, 11, 1)) == [COFFEE, LUNCH]
        assert list_transactions(s, alice, search="dunk") == [october, COFFEE]
        assert list_transactions(s, alice, search="%") == []   # % is literal text, not "match anything"


def test_monthly_summary_splits_money_in_and_out():
    october = Transaction(date(2026, 10, 31), "DUNKIN", Decimal("-3.00"))
    [oct_, nov] = monthly_summary([october, COFFEE, LUNCH, PAYCHECK])
    assert (oct_.month, oct_.money_in, oct_.money_out, oct_.net) == ("2026-10", 0, Decimal("-3.00"), Decimal("-3.00"))
    assert (nov.month, nov.money_in, nov.money_out, nov.net) == (
        "2026-11", Decimal("1250.00"), Decimal("-17.25"), Decimal("1232.75"))
