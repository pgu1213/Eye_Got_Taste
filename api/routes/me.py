"""계정: 가입, 로그인, 로그아웃, 내 정보, 이어하기 목록, 계정 삭제, 이미지 신고."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Response
from sqlalchemy import delete, func, select

from api.auth import (
    ANON_COOKIE,
    LOGIN_LIMIT,
    audit,
    clear_auth_cookie,
    hash_password,
    login_attempts,
    set_auth_cookie,
    verify_password,
)
from api.deps import DB, Conf, State, Who
from api.errors import ApiError, not_found
from api.models import (
    Annotation,
    AuditLog,
    ClusterEvidence,
    ConceptReview,
    DesignGuide,
    Profile,
    ProfileVersion,
    ReferenceFlag,
    ResponseRow,
    TasteCluster,
    TasteSession,
    User,
)
from api.routes.profiles import profile_summary
from api.schemas import AuthIn, FlagIn, MeOut, MeSessionsOut, Ok
from api.service import AppState

router = APIRouter(tags=["account"])


def _norm(email: str) -> str:
    e = email.strip().lower()
    if "@" not in e or e.startswith("@") or e.endswith("@"):
        raise ApiError(422, "invalid_email", "이메일 형식이 아닙니다")
    return e


def session_briefs(db: Any, who: Any) -> list[dict[str, Any]]:
    if who.user is not None:
        q = select(TasteSession).where(TasteSession.user_id == who.user.id)
    elif who.anon_hash:
        q = select(TasteSession).where(
            TasteSession.anon_token_hash == who.anon_hash, TasteSession.user_id.is_(None)
        )
    else:
        return []
    sessions = list(db.execute(q.order_by(TasteSession.updated_at.desc())).scalars())
    if not sessions:
        return []
    counts = dict(
        db.execute(
            select(ResponseRow.session_id, func.count())
            .where(
                ResponseRow.session_id.in_([s.id for s in sessions]),
                ResponseRow.kind == "rating",
                ResponseRow.superseded_by.is_(None),
            )
            .group_by(ResponseRow.session_id)
        ).all()
    )
    return [
        {
            "id": s.id,
            "entry_path": s.entry_path,
            "state": s.state,
            "created_at": s.created_at,
            "updated_at": s.updated_at,
            "ratings": int(counts.get(s.id, 0)),
            "finished_version_id": s.finished_version_id,
        }
        for s in sessions
    ]


def _user_out(u: User) -> dict[str, Any]:
    return {"id": u.id, "email": u.email, "role": u.role, "created_at": u.created_at}


def me_out(db: Any, state: AppState, who: Any) -> dict[str, Any]:
    profile = state.profile_for(db, who.user.id if who.user else None, who.anon_hash)
    return {
        "user": _user_out(who.user) if who.user else None,
        "sessions": session_briefs(db, who),
        "profile": profile_summary(db, profile),
    }


@router.post("/auth/signup", response_model=MeOut, status_code=201)
def signup(
    body: AuthIn, response: Response, db: DB, state: State, settings: Conf, who: Who
) -> dict[str, Any]:
    email = _norm(body.email)
    exists = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
    if exists is not None:
        raise ApiError(409, "email_taken", "이미 가입된 이메일입니다")
    user = User(
        email=email,
        password_hash=hash_password(body.password),
        role="admin" if email in settings.admin_emails else "user",
    )
    db.add(user)
    db.flush()
    moved = state.adopt_anonymous(db, user.id, who.anon_hash)
    audit(db, user.id, "signup", email, {"moved": moved})
    db.commit()
    set_auth_cookie(response, settings, user.id)
    who.user = user
    return me_out(db, state, who)


@router.post("/auth/login", response_model=MeOut)
def login(body: AuthIn, response: Response, db: DB, state: State, settings: Conf, who: Who) -> dict[str, Any]:
    email = _norm(body.email)
    if login_attempts(db, email) >= LOGIN_LIMIT:
        audit(db, None, "login_blocked", email)
        db.commit()
        raise ApiError(429, "too_many_attempts", "로그인 시도가 너무 많습니다. 10분 뒤에 다시 시도해 주세요")
    user = db.execute(select(User).where(User.email == email, User.deleted_at.is_(None))).scalar_one_or_none()
    if user is None or not verify_password(user.password_hash, body.password):
        audit(db, None, "login_failed", email)
        db.commit()
        raise ApiError(401, "bad_credentials", "이메일이나 비밀번호가 맞지 않습니다")
    if email in settings.admin_emails and user.role != "admin":
        user.role = "admin"
    moved = state.adopt_anonymous(db, user.id, who.anon_hash)
    audit(db, user.id, "login_success", email, {"moved": moved})
    db.commit()
    set_auth_cookie(response, settings, user.id)
    who.user = user
    return me_out(db, state, who)


@router.post("/auth/logout", response_model=Ok)
def logout(response: Response, settings: Conf) -> dict[str, Any]:
    clear_auth_cookie(response, settings)
    response.delete_cookie(
        ANON_COOKIE, path="/", httponly=True, samesite="lax", secure=settings.cookie_secure
    )
    return {"ok": True}


@router.get("/me", response_model=MeOut)
def get_me(db: DB, state: State, who: Who) -> dict[str, Any]:
    return me_out(db, state, who)


@router.get("/me/sessions", response_model=MeSessionsOut)
def my_sessions(db: DB, who: Who) -> dict[str, Any]:
    return {"sessions": session_briefs(db, who)}


@router.delete("/me", response_model=Ok)
def delete_me(response: Response, db: DB, settings: Conf, who: Who) -> dict[str, Any]:
    """계정과 그 계정의 모든 행을 지운다. 로그인하지 않았다면 쿠키의 임시 세션과 결과를 지운다."""
    if who.user is not None:
        uid = who.user.id
        sids = list(db.execute(select(TasteSession.id).where(TasteSession.user_id == uid)).scalars())
        _delete_owned(db, sids, uid)
        db.execute(delete(Annotation).where(Annotation.annotator_id == uid))
        db.execute(delete(ConceptReview).where(ConceptReview.reviewer_id == uid))
        db.execute(delete(ReferenceFlag).where(ReferenceFlag.flagged_by == uid))
        db.execute(delete(AuditLog).where((AuditLog.actor_id == uid) | (AuditLog.target == who.user.email)))
        db.delete(who.user)
        db.flush()
        audit(db, None, "account_deleted", None, {"sessions": len(sids)})
        clear_auth_cookie(response, settings)
    elif who.anon_hash:
        sids = list(
            db.execute(
                select(TasteSession.id).where(
                    TasteSession.anon_token_hash == who.anon_hash, TasteSession.user_id.is_(None)
                )
            ).scalars()
        )
        _delete_owned(db, sids, None)
        audit(db, None, "anonymous_deleted", None, {"sessions": len(sids)})
    else:
        raise ApiError(401, "unauthorized", "지울 계정이나 임시 세션이 없습니다")
    response.delete_cookie(
        ANON_COOKIE, path="/", httponly=True, samesite="lax", secure=settings.cookie_secure
    )
    db.commit()
    return {"ok": True}


def _delete_owned(db: Any, sids: list[str], user_id: str | None) -> None:
    """세션과 프로필, 그 아래 행을 순서대로 지운다. 외래 키 연쇄 삭제에 기대지 않는다."""
    cond = Profile.session_id.in_(sids)
    if user_id is not None:
        cond = cond | (Profile.user_id == user_id)
    pids = list(db.execute(select(Profile.id).where(cond)).scalars())
    vids = (
        list(db.execute(select(ProfileVersion.id).where(ProfileVersion.profile_id.in_(pids))).scalars())
        if pids
        else []
    )
    if vids:
        cids = list(
            db.execute(select(TasteCluster.id).where(TasteCluster.profile_version_id.in_(vids))).scalars()
        )
        if cids:
            db.execute(delete(ClusterEvidence).where(ClusterEvidence.cluster_id.in_(cids)))
        db.execute(delete(TasteCluster).where(TasteCluster.profile_version_id.in_(vids)))
        db.execute(delete(DesignGuide).where(DesignGuide.profile_version_id.in_(vids)))
        db.execute(delete(ProfileVersion).where(ProfileVersion.id.in_(vids)))
    if pids:
        db.execute(delete(Profile).where(Profile.id.in_(pids)))
    if sids:
        db.execute(delete(ResponseRow).where(ResponseRow.session_id.in_(sids)))
        db.execute(delete(TasteSession).where(TasteSession.id.in_(sids)))


@router.post("/references/{reference_id}/flag", response_model=Ok, status_code=201)
def flag_reference(reference_id: str, body: FlagIn, db: DB, state: State, who: Who) -> dict[str, Any]:
    if state.release.reference(reference_id) is None:
        raise not_found("이미지")
    by = who.user.id if who.user else (f"anon:{who.anon_hash[:16]}" if who.anon_hash else None)
    db.add(ReferenceFlag(reference_id=reference_id, reason=body.reason, flagged_by=by))
    audit(
        db,
        who.user.id if who.user else None,
        "reference_flagged",
        reference_id,
        {"reason": body.reason[:200]},
    )
    db.commit()
    return {"ok": True}
