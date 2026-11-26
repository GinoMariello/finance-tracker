"""Create users and transactions, with row-level security on transactions.

Revision ID: 0001
Revises:
"""
from alembic import op

revision = "0001"
down_revision = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE users (
            id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            username      text NOT NULL UNIQUE CHECK (username = lower(username)),
            password_hash text NOT NULL,
            created_at    timestamptz NOT NULL DEFAULT now()
        )
    """)
    op.execute("""
        CREATE TABLE transactions (
            id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            user_id     bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            date        date NOT NULL,
            description text NOT NULL,
            amount      numeric(14, 2) NOT NULL,
            imported_at timestamptz NOT NULL DEFAULT now()
        )
    """)
    # Duplicate detection looks rows up by exactly these columns.
    op.execute("CREATE INDEX transactions_dedup_idx ON transactions (user_id, date, description, amount)")

    # Row-level security: a session only sees/writes rows whose user_id matches app.user_id.
    # FORCE makes it apply to the table owner too; superusers still bypass, so the app uses finance_app.
    # NULLIF: once set in a session, an "unset" setting reads as '' (not NULL), and ''::bigint would error.
    op.execute("ALTER TABLE transactions ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE transactions FORCE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY own_rows ON transactions
            USING      (user_id = NULLIF(current_setting('app.user_id', true), '')::bigint)
            WITH CHECK (user_id = NULLIF(current_setting('app.user_id', true), '')::bigint)
    """)

    # finance_app gets only what the code needs (least privilege).
    op.execute("GRANT SELECT, INSERT ON users TO finance_app")
    op.execute("GRANT UPDATE (password_hash) ON users TO finance_app")  # argon2 rehash on login
    op.execute("GRANT SELECT, INSERT, DELETE ON transactions TO finance_app")


def downgrade() -> None:
    op.execute("DROP TABLE transactions")
    op.execute("DROP TABLE users")
