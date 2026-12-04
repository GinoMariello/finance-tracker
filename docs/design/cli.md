# Feature 3: Command-line tool

## Why
Use the app on real statements now, before the API and dashboard exist.

## Decisions (chosen by Gino)
| Topic | Choice | Rejected |
|---|---|---|
| Who am I? | Login session token | Password every command; user id saved in a file (bypasses RLS) |
| Library | Typer | argparse |
| Commands | signup, login, logout, import, list (+ `--month`, `--search`), summary, delete-account | |

## Design
**Command:** `finance <command>`, installed into `.venv/bin` by a minimal `pyproject.toml`
(`pip install -e .`, entry point `finance_tracker.cli:app`).

**Sessions** (migration 0002):
- `sessions(token_hash text PK, user_id FK users ON DELETE CASCADE, created_at, expires_at)`.
- `finance login` makes a random token (`secrets.token_urlsafe(32)`), stores only its SHA-256 hash, and writes the
  token to `~/.config/finance-tracker/session` with permissions 600 (only you can read it).
  A leaked database can't be used to log in, because it holds only hashes.
- Each command looks the token up; missing, unknown or expired → "Not logged in. Run `finance login`."
- Sessions last 7 days. `finance logout` deletes the row and the file.
- No RLS on `sessions` (the lookup happens before we know the user, same as `users`). finance_app gets
  SELECT/INSERT/DELETE on it, and DELETE on `users` for delete-account.

**Commands:**
- `signup`: username + password (typed twice, hidden), then logged in.
- `login` / `logout`.
- `import FILE [--lenient]`: prints every bad row as `line N: reason`. Default all-or-nothing: any bad row → nothing
  saved, exit code 1. Then `Added X, skipped Y already stored`.
- `list [--month 2026-11] [--search dunkin]`: date, description, amount columns. Search is case-insensitive and
  treats `%`/`_` literally.
- `summary`: per month, money in, money out, net.
- `delete-account`: asks for your password again and a yes/no, then deletes the user (transactions and sessions
  cascade) and the session file.

**Config:** `DATABASE_URL` is now read when the engine is created (not at import), so tests can point it at
`finance_test`. The session file path can be overridden with `FINANCE_SESSION_FILE` (tests use a temp folder).

## Tests
Typer's CliRunner against `finance_test`: signup → import a fake Chase file → list/filters → summary numbers →
re-import adds 0 → strict import with a bad row saves nothing and exits 1 → logout then list says not logged in →
expired session rejected → session file is mode 600 and the DB holds only the hash → delete-account removes the
user's transactions.

## New dependency
`typer` (brings click, rich, shellingham, typing-extensions).
