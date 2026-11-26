"""Create users and check passwords. Passwords are only ever stored as argon2 hashes."""
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from finance_tracker.db import User

MIN_PASSWORD_LENGTH = 8  # NIST SP 800-63B minimum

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
