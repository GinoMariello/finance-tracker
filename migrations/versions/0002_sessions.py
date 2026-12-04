"""Login sessions for the CLI, and let the app delete a user (delete-account).

Revision ID: 0002
Revises: 0001
"""
from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade() -> None:
    # Only a SHA-256 hash of each token is stored, so reading this table doesn't let anyone log in.
    # No RLS here: a session is looked up before we know who the user is (same as users).
    op.execute("""
        CREATE TABLE sessions (
            token_hash text PRIMARY KEY,
            user_id    bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            created_at timestamptz NOT NULL DEFAULT now(),
            expires_at timestamptz NOT NULL
        )
    """)
    op.execute("GRANT SELECT, INSERT, DELETE ON sessions TO finance_app")
    op.execute("GRANT DELETE ON users TO finance_app")


def downgrade() -> None:
    op.execute("REVOKE DELETE ON users FROM finance_app")
    op.execute("DROP TABLE sessions")
