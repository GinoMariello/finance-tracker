"""The `finance` command: sign up, import bank CSVs, and look at your transactions."""
import datetime as dt
import os
from pathlib import Path
from typing import Annotated, NoReturn

import typer

from finance_tracker import auth, storage
from finance_tracker.db import User, make_engine, session_scope
from finance_tracker.importer import UnknownFormatError, import_csv

app = typer.Typer(help="Personal finance tracker.", no_args_is_help=True, add_completion=False)


# --- login token file ------------------------------------------------------------------

def _session_file() -> Path:
    default = Path.home() / ".config" / "finance-tracker" / "session"
    return Path(os.environ.get("FINANCE_SESSION_FILE", default))


def _save_token(token: str) -> None:
    path = _session_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.fchmod(fd, 0o600)  # also tightens a file that already existed with looser permissions
    with os.fdopen(fd, "w") as f:
        f.write(token)


def _read_token() -> str | None:
    try:
        return _session_file().read_text().strip() or None
    except FileNotFoundError:
        return None


def _fail(message: str) -> NoReturn:
    typer.echo(message, err=True)
    raise typer.Exit(1)


def _current_user(engine) -> int:
    token = _read_token()
    user_id = None
    if token:
        with session_scope(engine) as s:
            user_id = auth.user_for_token(s, token)
    if user_id is None:
        _fail("Not logged in. Run `finance login` (or `finance signup`).")
    return user_id


# --- account commands -----------------------------------------------------------------

@app.command()
def signup(username: Annotated[str, typer.Option(prompt=True)]) -> None:
    """Create an account and log in."""
    password = typer.prompt("Password", hide_input=True, confirmation_prompt=True)  # never a CLI flag: shell history
    try:
        with session_scope(make_engine()) as s:
            user = auth.create_user(s, username, password)
            name, token = user.username, auth.start_session(s, user.id)
    except auth.UsernameTakenError:
        _fail(f"Username {username.strip().lower()!r} is taken.")
    except ValueError as e:
        _fail(str(e))
    _save_token(token)
    typer.echo(f"Welcome, {name}! You're logged in.")


@app.command()
def login(username: Annotated[str, typer.Option(prompt=True)]) -> None:
    """Log in for 7 days."""
    password = typer.prompt("Password", hide_input=True)
    with session_scope(make_engine()) as s:
        user = auth.authenticate(s, username, password)
        token = auth.start_session(s, user.id) if user else None
    if token is None:
        _fail("Wrong username or password.")
    _save_token(token)
    typer.echo("Logged in.")


@app.command()
def logout() -> None:
    """End your session on this computer."""
    token = _read_token()
    if token:
        with session_scope(make_engine()) as s:
            auth.end_session(s, token)
    _session_file().unlink(missing_ok=True)
    typer.echo("Logged out.")


@app.command("delete-account")
def delete_account() -> None:
    """Permanently delete your account and all your transactions."""
    engine = make_engine()
    user_id = _current_user(engine)
    password = typer.prompt("Password", hide_input=True)
    with session_scope(engine) as s:
        username = s.get(User, user_id).username
        password_ok = auth.authenticate(s, username, password) is not None
    if not password_ok:
        _fail("Wrong password. Nothing was deleted.")
    typer.confirm("Permanently delete your account and all your transactions?", abort=True)
    with session_scope(engine) as s:
        auth.delete_user(s, user_id)  # transactions and sessions are deleted with it (ON DELETE CASCADE)
    _session_file().unlink(missing_ok=True)
    typer.echo("Account deleted.")


# --- transaction commands ---------------------------------------------------------------

@app.command("import")
def import_file(
    path: Annotated[Path, typer.Argument(exists=True, dir_okay=False, readable=True, help="Bank CSV export")],
    lenient: Annotated[bool, typer.Option("--lenient", help="Import the good rows even if some are bad")] = False,
) -> None:
    """Import a Chase or Capital One CSV. Re-importing never duplicates transactions."""
    engine = make_engine()
    user_id = _current_user(engine)
    try:
        result = import_csv(path, strict=not lenient)
    except UnknownFormatError as e:
        _fail(f"Can't read this file: {e}")
    except UnicodeDecodeError:
        _fail("Can't read this file: it isn't a text CSV.")
    for error in result.errors:
        typer.echo(f"line {error.line}: {error.reason}", err=True)
    if result.errors and not lenient:
        _fail(f"{len(result.errors)} bad row(s), so nothing was imported. "
              "Fix them, or use --lenient to import the good rows.")
    try:
        with session_scope(engine, user_id) as s:
            summary = storage.save_transactions(s, user_id, result.transactions)
    except ValueError as e:
        _fail(f"Nothing was imported: {e}")
    typer.echo(f"Added {summary.added}, skipped {summary.skipped} already stored.")


@app.command("list")
def list_transactions(
    month: Annotated[str | None, typer.Option(help="Only this month, e.g. 2026-11")] = None,
    search: Annotated[str | None, typer.Option(help="Only descriptions containing this text")] = None,
) -> None:
    """Show your transactions, oldest first."""
    month_date = None
    if month:
        try:
            month_date = dt.datetime.strptime(month, "%Y-%m").date()
        except ValueError:
            _fail("--month must look like 2026-11")
    engine = make_engine()
    user_id = _current_user(engine)
    with session_scope(engine, user_id) as s:
        rows = storage.list_transactions(s, user_id, month=month_date, search=search)
    if not rows:
        typer.echo("No transactions.")
        return
    for t in rows:
        typer.echo(f"{t.date}  {t.description[:40]:<40}  {t.amount:>12,.2f}")
    typer.echo(f"{len(rows)} transactions, total {sum(t.amount for t in rows):,.2f}")


@app.command()
def summary() -> None:
    """Money in, money out and net, per month."""
    engine = make_engine()
    user_id = _current_user(engine)
    with session_scope(engine, user_id) as s:
        months = storage.monthly_summary(storage.list_transactions(s, user_id))
    if not months:
        typer.echo("No transactions.")
        return
    typer.echo(f"{'Month':<8}  {'In':>12}  {'Out':>12}  {'Net':>12}")
    for m in months:
        typer.echo(f"{m.month:<8}  {m.money_in:>12,.2f}  {m.money_out:>12,.2f}  {m.net:>12,.2f}")
