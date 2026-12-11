import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy import select

from .config import settings
from .db import get_db
from .models import AuthSession, User


SESSION_COOKIE = "psa_session"
SESSION_DAYS = 7
PASSWORD_ITERATIONS = 390_000


@dataclass(frozen=True)
class AuthIdentity:
    role: str
    user_id: int | None = None
    username: str | None = None
    display_name: str = ""


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        PASSWORD_ITERATIONS,
    )
    return f"pbkdf2_sha256${PASSWORD_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, iterations, salt_hex, digest_hex = encoded.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        candidate = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            bytes.fromhex(salt_hex),
            int(iterations),
        )
        return hmac.compare_digest(candidate.hex(), digest_hex)
    except (TypeError, ValueError):
        return False


def create_auth_session(db, user: User | None = None) -> tuple[str, AuthSession]:
    token = secrets.token_urlsafe(32)
    session = AuthSession(
        user_id=user.id if user else None,
        role=user.role if user else "admin",
        token_hash=hashlib.sha256(token.encode("utf-8")).hexdigest(),
        expires_at=datetime.now() + timedelta(days=SESSION_DAYS),
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return token, session


def _session_identity(request: Request, db) -> AuthIdentity | None:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    session = db.scalar(select(AuthSession).where(AuthSession.token_hash == token_hash))
    if session is None or session.expires_at <= datetime.now():
        return None
    if session.role == "admin":
        return AuthIdentity(role="admin", username=settings.admin_username)
    user = db.get(User, session.user_id)
    if user is None or not user.active or user.role != "user":
        return None
    return AuthIdentity(
        role="user",
        user_id=user.id,
        username=user.username,
        display_name=user.display_name,
    )


def require_admin(
    request: Request,
    x_api_key: str = Header(""),
    db=Depends(get_db),
) -> AuthIdentity:
    if x_api_key and hmac.compare_digest(
        x_api_key.encode("utf-8"),
        settings.admin_api_key.encode("utf-8"),
    ):
        return AuthIdentity(role="admin", username=settings.admin_username)
    identity = _session_identity(request, db)
    if identity is None:
        raise HTTPException(401, "Authentication required")
    if identity.role != "admin":
        raise HTTPException(403, "Admin access required")
    return identity


def require_user(request: Request, db=Depends(get_db)) -> AuthIdentity:
    identity = _session_identity(request, db)
    if identity is None:
        raise HTTPException(401, "Authentication required")
    if identity.role != "user":
        raise HTTPException(403, "User access required")
    return identity


def optional_identity(request: Request, db=Depends(get_db)) -> AuthIdentity | None:
    return _session_identity(request, db)
