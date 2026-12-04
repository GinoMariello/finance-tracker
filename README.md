# finance-tracker

Import your bank's CSV exports, store them privately per user, and see where your money goes.
A personal finance app built feature by feature, with security and correctness designed in from the start.

> **Status: work in progress.** The importer, multi-user storage and command-line app work today.
> LLM categorization, a web API, deployment and a dashboard are next ([roadmap](#roadmap)).

```
$ finance import chase_nov.csv
Added 41, skipped 0 already stored.
$ finance import chase_oct15-nov15.csv        # overlapping export
Added 12, skipped 29 already stored.
$ finance summary
Month               In           Out           Net
2026-10       1,250.00       -612.40        637.60
2026-11       1,250.00       -488.15        761.85
```
<sub>Example output from fake data.</sub>

## What it does

- **Imports Chase and Capital One CSV exports.** The bank is detected from the file's columns; unknown or ambiguous
  files are rejected. Every bad row is reported with its line number, and by default one bad row means nothing is
  imported, so your data is never half-loaded (`--lenient` keeps the good rows).
- **Never double-counts.** Re-importing a file, or an overlapping date range, adds only new transactions, while
  real repeat purchases (two identical coffees on one day) are kept.
- **Multi-user and private.** Accounts with hashed passwords; each user only ever sees their own transactions.
- **Command line:** `signup`, `login`, `logout`, `import`, `list --month --search`, `summary`, `delete-account`.

## Design highlights

| Decision | Why |
|---|---|
| Money is `Decimal`, stored as `NUMERIC(14,2)` | Floats can't represent cents exactly (`0.1 + 0.2 != 0.3`) |
| One parser class per bank behind a `Protocol` (trait-style interface) | Adding a bank is a new class; the import pipeline never changes |
| Count-based duplicate detection | A unique constraint would drop real repeat purchases |
| Postgres **row-level security** + a non-superuser app role | Isolation is enforced by the database, so a query that forgets `WHERE user_id = …` still can't leak another user's rows |
| **argon2id** password hashes; dummy verify for unknown users | Slow, memory-hard hashing; login timing doesn't reveal which usernames exist |
| Session tokens stored only as SHA-256 hashes; token file is mode `600` | A leaked database can't be used to log in |
| Alembic migrations | Every schema change is versioned and reversible |

Full reasoning: [storage design](docs/design/storage.md), [CLI design](docs/design/cli.md).

## Architecture

```
bank CSV ──► importer (per-bank parser) ──► dedup ──► Postgres (RLS) ──► finance CLI
                                                          ▲
                                              next: LLM categorizer, FastAPI, dashboard
```

## Run it locally

Requires Python 3.12+ and macOS with Homebrew (Postgres 17).

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt && .venv/bin/pip install -e .
brew install postgresql@17 && brew services start postgresql@17
scripts/setup_db.sh && .venv/bin/alembic upgrade head
.venv/bin/finance signup
```

## Tests

```bash
.venv/bin/python -m pytest -q
```

47 tests, run against a real Postgres test database (rebuilt every run), including tests that try to read
and write another user's data and must be blocked by the database. All test data is fake.

## Roadmap

- [x] CSV import (Chase, Capital One)
- [x] Multi-user Postgres storage with row-level security
- [x] Command-line app
- [ ] Transaction categorization: rules baseline vs. LLM, with measured accuracy
- [ ] Web API (FastAPI)
- [ ] Docker + AWS deployment, CI
- [ ] Spending dashboard (Power BI / Tableau)
- [ ] Rewrite the CSV parser in Rust (PyO3) and benchmark it against Python

## License

[MIT](LICENSE)
