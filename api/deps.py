"""라우트 공용 의존성."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from api.auth import Identity, identify
from api.errors import ApiError
from api.service import AppState
from api.settings import Settings


def get_db(request: Request) -> Iterator[Session]:
    db: Session = request.app.state.session_factory()
    try:
        yield db
    finally:
        db.close()


def get_state(request: Request) -> AppState:
    return request.app.state.egt


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings


DB = Annotated[Session, Depends(get_db)]
State = Annotated[AppState, Depends(get_state)]
Conf = Annotated[Settings, Depends(get_settings_dep)]


def get_identity(request: Request, db: DB, settings: Conf) -> Identity:
    return identify(request, db, settings)


Who = Annotated[Identity, Depends(get_identity)]


def require_admin(who: Who) -> Identity:
    if who.user is None:
        raise ApiError(401, "unauthorized", "로그인이 필요합니다")
    if not who.is_admin:
        raise ApiError(403, "forbidden", "관리자만 볼 수 있습니다")
    return who


Admin = Annotated[Identity, Depends(require_admin)]
