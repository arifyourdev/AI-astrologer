"""Passwords, login sessions and rate limits."""
import hashlib
import hmac
import os
import secrets
import threading
import time
from collections import defaultdict, deque
from datetime import timedelta

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session
from starlette.requests import HTTPConnection

from . import config
from .db import get_db
from .models import PasswordReset, SessionToken, User, utcnow

COOKIE = "celeste_session"
ADMIN_COOKIE = "celeste_admin"  # the admin app has its own login; this cookie is only sent to /admin


def _scrypt(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    return f"{salt.hex()}${_scrypt(password, salt).hex()}"


_DUMMY_HASH = hash_password("no such account")


def verify_password(password: str, stored: str | None) -> bool:
    """Takes the same time whether or not the account exists."""
    salt, digest = (stored or _DUMMY_HASH).split("$")
    ok = hmac.compare_digest(_scrypt(password, bytes.fromhex(salt)), bytes.fromhex(digest))
    return ok and stored is not None


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def start_session(db: Session, user: User, for_admin: bool = False) -> str:
    """Only the hash is stored, so a leaked database can't be used to log in."""
    token = secrets.token_urlsafe(32)
    db.query(SessionToken).filter(SessionToken.expires_at < utcnow()).delete()
    db.add(SessionToken(token_hash=_token_hash(token), user_id=user.id, for_admin=for_admin,
                        expires_at=utcnow() + timedelta(days=config.SESSION_DAYS)))
    db.commit()
    return token


def end_session(db: Session, token: str) -> None:
    db.query(SessionToken).filter_by(token_hash=_token_hash(token)).delete()
    db.commit()


def end_all_sessions(db: Session, user: User) -> None:
    db.query(SessionToken).filter_by(user_id=user.id).delete()


def reset_token(db: Session, user: User) -> str:
    """A link token that lets this person choose a new password once, within 24 hours."""
    db.query(PasswordReset).filter_by(user_id=user.id).delete()
    token = secrets.token_urlsafe(32)
    db.add(PasswordReset(token_hash=_token_hash(token), user_id=user.id, expires_at=utcnow() + timedelta(hours=24)))
    return token


def find_reset(db: Session, token: str) -> PasswordReset | None:
    row = db.get(PasswordReset, _token_hash(token))
    return row if row and row.expires_at > utcnow() else None


def user_from_cookie(conn: HTTPConnection, db: Session, admin: bool = False) -> User | None:
    """Who is logged in to the website, or with admin=True to the admin app. The owner exists only in the admin app."""
    token = conn.cookies.get(ADMIN_COOKIE if admin else COOKIE)
    if not token:
        return None
    row = db.get(SessionToken, _token_hash(token))
    if not row or row.expires_at < utcnow() or row.for_admin != admin:
        return None
    user = db.get(User, row.user_id)
    allowed = user.is_admin if admin else not user.is_owner
    return user if allowed and not user.is_suspended else None


def current_user(conn: HTTPConnection, db: Session = Depends(get_db)) -> User | None:
    return user_from_cookie(conn, db)


class LoginRequired(Exception):
    """Handled in main.py: sends the visitor to the login page."""


def page_user(user: User | None = Depends(current_user)) -> User:
    if not user:
        raise LoginRequired
    return user


def api_user(user: User | None = Depends(current_user)) -> User:
    if not user:
        raise HTTPException(401, "Please log in.")
    return user


def current_admin(conn: HTTPConnection, db: Session = Depends(get_db)) -> User | None:
    return user_from_cookie(conn, db, admin=True)


def admin_user(user: User | None = Depends(current_admin)) -> User:
    if not user:
        raise LoginRequired
    return user


def safe_next(path: str | None) -> str:
    """Only allow redirects to our own pages after login."""
    if path and path.startswith("/") and not path.startswith("//") and "\\" not in path and path.isprintable():
        return path
    return "/"


class RateLimiter:
    """Sliding one-minute window per key, in memory (fine for a single container)."""

    def __init__(self, per_minute: int):
        self.limit = per_minute
        self.hits: dict[str, deque] = defaultdict(deque)
        self.lock = threading.Lock()

    def blocked(self, key: str) -> bool:
        now = time.monotonic()
        with self.lock:
            q = self.hits[key]
            while q and now - q[0] > 60:
                q.popleft()
            if len(q) >= self.limit:
                return True
            q.append(now)
            if len(self.hits) > 10_000:
                self.hits = defaultdict(deque, {k: v for k, v in self.hits.items() if v and now - v[-1] <= 60})
            return False


chat_limiter = RateLimiter(config.RATE_LIMIT_PER_MIN)
login_limiter = RateLimiter(10)
tools_limiter = RateLimiter(60)


def client_ip(conn: HTTPConnection) -> str:
    return conn.client.host if conn.client else "unknown"
