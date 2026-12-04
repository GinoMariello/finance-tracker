"""Users, passwords and login sessions. Passwords are only ever stored as argon2 hashes."""
import datetime as dt
import hashlib
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from finance_tracker.db import LoginSession, User

MIN_PASSWORD_LENGTH = 8  # NIST SP 800-63B minimum
SESSION_LIFETIME = dt.timedelta(days=7)

_hasher = PasswordHasher()  # argon2id with the library's current recommended parameters
# Verified against when the username doesn't exist, so "no such user" takes as long as "wrong password"
# and response time can't reveal which usernames exist.
_DUMMY_HASH = _hasher.hash("not-a-real-password")


class UsernameTakenError(Exception):
    pass


def _normalize(username: str) -> str:
    return username.strip().lower()


def create_user(session: Session, username: str, password: str) -> User:
    username = _normalize(username)
    if not username:
        raise ValueError("username is required")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"password must be at least {MIN_PASSWORD_LENGTH} characters")
    user = User(username=username, password_hash=_hasher.hash(password))
    session.add(user)
    try:
        session.flush()  # sends the INSERT now, so a duplicate username fails here
    except IntegrityError:
        raise UsernameTakenError(username) from None
    return user


def authenticate(session: Session, username: str, password: str) -> User | None:
    """The User if the password is right, else None (same answer for unknown user and wrong password)."""
    user = session.scalar(select(User).where(User.username == _normalize(username)))
    try:
        _hasher.verify(user.password_hash if user else _DUMMY_HASH, password)
    except VerifyMismatchError:
        return None
    if user is None:
        return None
    if _hasher.check_needs_rehash(user.password_hash):  # parameters got stronger since this hash was made
        user.password_hash = _hasher.hash(password)
    return user


def delete_user(session: Session, user_id: int) -> None:
    """Deletes the user; their transactions and sessions go with them (ON DELETE CASCADE)."""
    session.execute(delete(User).where(User.id == user_id))


# --- login sessions -------------------------------------------------------------------
# The token is 256 random bits, so unlike a password it can't be guessed; a fast SHA-256 hash is enough.
# Storing only the hash means a leaked sessions table can't be used to log in.

def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def start_session(session: Session, user_id: int) -> str:
    """Create a session and return its token (shown once, never stored in the database)."""
    token = secrets.token_urlsafe(32)
    expires = dt.datetime.now(dt.UTC) + SESSION_LIFETIME
    session.add(LoginSession(token_hash=_hash_token(token), user_id=user_id, expires_at=expires))
    session.flush()
    return token


def user_for_token(session: Session, token: str) -> int | None:
    """The logged-in user's id, or None if the token is unknown or expired."""
    row = session.get(LoginSession, _hash_token(token))
    if row is None or row.expires_at <= dt.datetime.now(dt.UTC):
        return None  # known limit: expired rows stay until logout; add a cleanup job if the table grows
    return row.user_id


def end_session(session: Session, token: str) -> None:
    session.execute(delete(LoginSession).where(LoginSession.token_hash == _hash_token(token)))
