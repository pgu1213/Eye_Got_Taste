"""인증: 비밀번호 argon2id, 임시 세션 토큰(egt_anon), 서명 쿠키(egt_auth)."""

from __future__ import annotations

import datetime as dt
import hashlib
import secrets
from dataclasses import dataclass

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import Request, Response
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from api.models import AuditLog, User, now
from api.settings import Settings

ANON_COOKIE = "egt_anon"
AUTH_COOKIE = "egt_auth"
AUTH_MAX_AGE = 60 * 60 * 24 * 30
ANON_MAX_AGE = 60 * 60 * 24 * 180
LOGIN_WINDOW = dt.timedelta(minutes=10)
LOGIN_LIMIT = 10

_hasher = PasswordHasher()  # argon2id 기본값


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(hashed: str, password: str) -> bool:
    try:
        return _hasher.verify(hashed, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_anon_token() -> str:
    return secrets.token_urlsafe(32)


def _serializer(settings: Settings) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.secret, salt="egt-auth")


def set_auth_cookie(resp: Response, settings: Settings, user_id: str) -> None:
    value = _serializer(settings).dumps({"uid": user_id})
    resp.set_cookie(
        AUTH_COOKIE,
        value,
        max_age=AUTH_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )


def clear_auth_cookie(resp: Response, settings: Settings) -> None:
    resp.delete_cookie(AUTH_COOKIE, path="/", httponly=True, samesite="lax", secure=settings.cookie_secure)


def set_anon_cookie(resp: Response, settings: Settings, token: str) -> None:
    resp.set_cookie(
        ANON_COOKIE,
        token,
        max_age=ANON_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )


@dataclass
class Identity:
    user: User | None
    anon_token: str | None

    @property
    def anon_hash(self) -> str | None:
        return token_hash(self.anon_token) if self.anon_token else None

    @property
    def is_admin(self) -> bool:
        return self.user is not None and self.user.role == "admin"


def identify(request: Request, db: Session, settings: Settings) -> Identity:
    user = None
    raw = request.cookies.get(AUTH_COOKIE)
    if raw:
        try:
            data = _serializer(settings).loads(raw, max_age=AUTH_MAX_AGE)
            u = db.get(User, data.get("uid"))
            if u is not None and u.deleted_at is None:
                user = u
        except (BadSignature, SignatureExpired):
            user = None
    anon = request.cookies.get(ANON_COOKIE) or None
    return Identity(user=user, anon_token=anon)


def login_attempts(db: Session, email: str) -> int:
    since = now() - LOGIN_WINDOW
    q = (
        select(func.count())
        .select_from(AuditLog)
        .where(
            AuditLog.action.in_(["login_failed", "login_success"]),
            AuditLog.target == email,
            AuditLog.created_at >= since,
        )
    )
    return int(db.execute(q).scalar_one())


def audit(
    db: Session, actor: str | None, action: str, target: str | None, detail: dict[str, object] | None = None
) -> None:
    db.add(AuditLog(actor_id=actor, action=action, target=target, detail=dict(detail or {})))
