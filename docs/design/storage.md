# Feature 2: Multi-user storage

## Why
Feature 1 parses a bank CSV into `Transaction`s in memory; they vanish when the program exits.
Feature 2 persists them per user in Postgres so the categorizer, API and dashboard have data to work on.
It is also the project's security showcase: hashed passwords and database-enforced data isolation.

## Goals
- Users with a username and an argon2-hashed password; create and authenticate.
- Save an `ImportResult`'s transactions for one user; list a user's transactions.
- Re-importing the same or an overlapping statement never duplicates rows, but real repeat
  purchases (two identical coffees on one day) are kept.
- A user can never read or write another user's transactions, enforced in code AND in Postgres.

## Non-goals (later features)
- HTTP API, login sessions/tokens (Feature: API). Here "authenticate" just returns the User.
- Categories. Docker. Cloud.

## Anti-goals
- Plaintext or reversibly encrypted passwords anywhere, including logs and test output.
- Floats for money (`NUMERIC` in the DB, `Decimal` in Python).
- Real bank data in tests.

## Decisions (chosen by Gino)
| Topic | Choice | Rejected |
|---|---|---|
| Users | Full multi-user now | Single user; users table without auth |
| Database | Postgres via Homebrew | SQLite first; Docker now |
| DB library | SQLAlchemy 2.x (+ psycopg 3 driver) | Raw SQL with psycopg |
| Passwords | argon2 (`argon2-cffi`) | `hashlib.scrypt`; bcrypt |
| Duplicates | Count-based match | Unique constraint; file fingerprint |
| Isolation | App filter + Postgres Row-Level Security | App filter only |
| Schema changes | Alembic from the start | `create_all` |
| Tests | Separate local `finance_test` Postgres DB | SQLite in memory |

## Design

**New dependencies:** `sqlalchemy`, `psycopg[binary]` (Postgres driver), `argon2-cffi`, `alembic`.
All pinned in `requirements.txt` (runtime); pytest stays in `requirements-dev.txt`.

**Tables** (first Alembic migration):
- `users`: `id` bigint identity PK, `username` text unique (stored lowercased), `password_hash` text,
  `created_at` timestamptz.
- `transactions`: `id` bigint identity PK, `user_id` FK → users ON DELETE CASCADE, `date` date,
  `description` text, `amount` NUMERIC(14,2), `imported_at` timestamptz.
  Index on `(user_id, date, description, amount)` for duplicate lookups.

**Two database roles:**
- Owner (your Mac user) runs Alembic migrations.
- `finance_app`: what the code connects as. No superuser, no BYPASSRLS, only SELECT/INSERT/DELETE
  on the two tables. Superusers skip RLS, which is why the app must not be one.

**Row-Level Security on `transactions`:** `ENABLE` + `FORCE ROW LEVEL SECURITY`, policy
`user_id = current_setting('app.user_id')::bigint` for both reading and writing.
Code opens a per-user transaction with `SET LOCAL app.user_id = <id>`; with it unset, the table looks empty.
Code also filters by `user_id` itself (defense in depth).

**Modules:**
- `finance_tracker/db.py`: engine from the `DATABASE_URL` env var; `user_session(engine, user_id)`
  context manager that begins a transaction and sets `app.user_id`; SQLAlchemy models.
- `finance_tracker/auth.py`: `create_user(session, username, password) -> User`
  (rejects duplicate usernames and passwords under 8 characters), `authenticate(session, username, password) -> User | None`
  (constant behavior for unknown user vs wrong password; rehashes if argon2 parameters changed).
- `finance_tracker/storage.py`: `save_transactions(session, user_id, transactions) -> SaveSummary(added, skipped)`;
  `list_transactions(session, user_id) -> list[Transaction]`.

**Count-based duplicates:** group the incoming rows by `(date, description, amount)`; for each key insert
`max(0, count_in_file - count_already_stored)` rows. A per-user advisory lock (`pg_advisory_xact_lock(user_id)`)
inside the transaction stops two simultaneous imports from both inserting the "missing" rows.

**Amounts:** `save_transactions` rejects an amount with more than 2 decimal places instead of letting
NUMERIC(14,2) round it silently.

**Config/secrets:** `DATABASE_URL` comes from the environment (`.env` is already gitignored);
commit a `.env.example` with placeholder values only.

## Tests (against `finance_test`)
- Session fixture runs `alembic upgrade head`; each test starts with empty tables.
- Password is stored hashed (not equal to, not containing, the plaintext); right password authenticates,
  wrong one and unknown user return None; duplicate username rejected (case-insensitive); short password rejected.
- Saving the same transactions twice: second save adds 0. Two identical coffees in one file: both kept.
  Overlapping second file: only the new rows added.
- Decimal round-trips exactly; a 3-decimal amount is rejected.
- Isolation: user B's `list_transactions` never includes user A's rows; a raw `SELECT *` as `finance_app`
  with `app.user_id` set to B returns only B's rows; with it unset, returns nothing;
  inserting a row for A while set to B fails.

## Setup the builder will document in CLAUDE.md
`brew install postgresql@17`, `brew services start postgresql@17`, create `finance` and `finance_test`
databases and the `finance_app` role, `alembic upgrade head`.

## Left to the builder
File layout inside the modules, fixture details, exact migration naming.
