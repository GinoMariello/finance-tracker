#!/bin/sh
# One-time local setup: databases + the limited role the app connects as. Safe to re-run.
# Assumes Homebrew Postgres 17 is running: brew services start postgresql@17
set -e
PG=/opt/homebrew/opt/postgresql@17/bin

# finance_app: can log in, but is NOT a superuser and can NOT bypass row-level security.
$PG/psql -d postgres -tAc "SELECT 1 FROM pg_roles WHERE rolname = 'finance_app'" | grep -q 1 ||
  $PG/psql -d postgres -c "CREATE ROLE finance_app LOGIN NOSUPERUSER NOBYPASSRLS"

for db in finance finance_test; do
  $PG/psql -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname = '$db'" | grep -q 1 ||
    $PG/createdb "$db"
done
echo "Databases ready. Next: .venv/bin/alembic upgrade head"
