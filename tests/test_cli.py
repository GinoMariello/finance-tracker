"""End-to-end tests of the `finance` command, against finance_test (fixtures in conftest.py)."""
import datetime as dt
import hashlib
import stat

import pytest
from sqlalchemy import text
from typer.testing import CliRunner

from finance_tracker.cli import app
from conftest import APP_URL

PASSWORD = "correct horse battery"

# Fake data only.
CHASE = """Transaction Date,Post Date,Description,Category,Type,Amount,Memo
10/31/2026,11/01/2026,DUNKIN #3342,Food & Drink,Sale,-3.00,
11/03/2026,11/04/2026,DUNKIN #3342,Food & Drink,Sale,-4.85,
11/04/2026,11/04/2026,CHIPOTLE 0921,Food & Drink,Sale,-12.40,
11/05/2026,11/05/2026,PAYROLL GMU,,Payment,"1,250.00",
"""


@pytest.fixture
def cli(engine, tmp_path, monkeypatch):
    """Run `finance ...` against the test DB, with the session file in a temp folder."""
    monkeypatch.setenv("DATABASE_URL", APP_URL)
    monkeypatch.setenv("FINANCE_SESSION_FILE", str(tmp_path / "session"))
    runner = CliRunner()

    def run(*args, input=None):
        return runner.invoke(app, list(args), input=input)
    run.session_file = tmp_path / "session"
    run.statement = tmp_path / "chase.csv"
    run.statement.write_text(CHASE)
    return run


def signup(cli, name="alice"):
    result = cli("signup", "--username", name, input=f"{PASSWORD}\n{PASSWORD}\n")
    assert result.exit_code == 0, result.output


def test_signup_import_list_and_summary(cli):
    signup(cli)
    result = cli("import", str(cli.statement))
    assert result.exit_code == 0, result.output
    assert "Added 4, skipped 0" in result.output

    listing = cli("list").output
    assert "PAYROLL GMU" in listing and "1,250.00" in listing
    assert "4 transactions, total 1,229.75" in listing

    november = cli("list", "--month", "2026-11", "--search", "dunkin").output
    assert "-4.85" in november and "-3.00" not in november

    summary = cli("summary").output
    assert "2026-10" in summary and "2026-11" in summary
    assert "1,232.75" in summary   # November net: 1250.00 - 4.85 - 12.40


def test_importing_the_same_file_again_adds_nothing(cli):
    signup(cli)
    cli("import", str(cli.statement))
    assert "Added 0, skipped 4" in cli("import", str(cli.statement)).output


def test_strict_import_with_a_bad_row_saves_nothing_and_fails(cli):
    signup(cli)
    cli.statement.write_text(CHASE + "13/45/2026,13/45/2026,BAD DATE,,Sale,-1.00,\n")
    result = cli("import", str(cli.statement))
    assert result.exit_code == 1
    assert "line 6:" in result.output and "nothing was imported" in result.output
    assert "No transactions." in cli("list").output

    lenient = cli("import", str(cli.statement), "--lenient")
    assert "Added 4" in lenient.output


def test_unknown_file_format_is_rejected(cli):
    signup(cli)
    cli.statement.write_text("Date,Memo,Value\n11/03/2026,x,1.00\n")
    result = cli("import", str(cli.statement))
    assert result.exit_code == 1 and "Can't read this file" in result.output


def test_commands_need_a_login(cli):
    for args in (["list"], ["summary"], ["import", str(cli.statement)]):
        result = cli(*args)
        assert result.exit_code == 1 and "Not logged in" in result.output


def test_logout_ends_the_session(cli):
    signup(cli)
    assert cli("logout").exit_code == 0
    assert not cli.session_file.exists()
    assert "Not logged in" in cli("list").output


def test_login_with_wrong_password_fails(cli):
    signup(cli)
    cli("logout")
    result = cli("login", "--username", "alice", input="wrong password!\n")
    assert result.exit_code == 1 and "Wrong username or password" in result.output
    assert cli("login", "--username", "alice", input=f"{PASSWORD}\n").exit_code == 0


def test_session_file_is_private_and_db_stores_only_its_hash(cli, engine):
    signup(cli)
    token = cli.session_file.read_text()
    assert stat.S_IMODE(cli.session_file.stat().st_mode) == 0o600
    with engine.connect() as conn:
        stored = conn.execute(text("SELECT token_hash FROM sessions")).scalar_one()
    assert stored == hashlib.sha256(token.encode()).hexdigest() and token not in stored


def test_expired_session_is_rejected(cli, owner_engine):
    signup(cli)
    with owner_engine.begin() as conn:
        conn.execute(text("UPDATE sessions SET expires_at = :past"), {"past": dt.datetime(2000, 1, 1, tzinfo=dt.UTC)})
    assert "Not logged in" in cli("list").output


def test_delete_account_removes_the_user_and_their_transactions(cli, owner_engine):
    signup(cli, "alice")
    cli("import", str(cli.statement))
    signup(cli, "bob")   # bob is now the logged-in user
    cli("import", str(cli.statement))

    wrong = cli("delete-account", input="wrong password!\n")
    assert wrong.exit_code == 1 and "Nothing was deleted" in wrong.output

    result = cli("delete-account", input=f"{PASSWORD}\ny\n")
    assert result.exit_code == 0, result.output
    with owner_engine.connect() as conn:   # the owner sees all rows, so this checks what's really left
        users = conn.execute(text("SELECT username FROM users")).scalars().all()
        rows = conn.execute(text("SELECT count(*) FROM transactions")).scalar()
    assert users == ["alice"] and rows == 4   # only alice's 4 transactions remain
    assert not cli.session_file.exists()
