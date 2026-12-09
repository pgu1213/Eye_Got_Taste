"""세션 경로: 만들기, 상태, 다음 항목, 응답 저장과 수정, 기록, 중간 결과, 마무리."""

from __future__ import annotations

import hashlib
from typing import Any

from fastapi import APIRouter, Response
from sqlalchemy import func, select

from api.auth import new_anon_token, set_anon_cookie, token_hash
from api.deps import DB, Conf, State, Who
from api.errors import ApiError, not_found
from api.models import Profile, ProfileVersion, ResponseRow, TasteCluster, TasteSession, new_id, now
from api.schemas import (
    FinishOut,
    HistoryOut,
    InterimOut,
    NextOut,
    ResponseCreate,
    ResponseOut,
    ResponseUpdate,
    SessionCreate,
    SessionOut,
)
from api.service import AppState

router = APIRouter(tags=["sessions"])


def owned_session(db: Any, who: Any, session_id: str) -> TasteSession:
    sess = db.get(TasteSession, session_id)
    if sess is None:
        raise not_found("세션")
    if who.user is not None and sess.user_id == who.user.id:
        return sess
    if sess.user_id is None and who.anon_hash and sess.anon_token_hash == who.anon_hash:
        return sess
    raise not_found("세션")


def session_out(state: AppState, db: Any, sess: TasteSession) -> dict[str, Any]:
    view, _rows, _ctx = state.view(db, sess)
    g = view.guidance
    return {
        "id": sess.id,
        "entry_path": sess.entry_path,
        "domain": sess.domain,
        "state": sess.state,
        "kb_version": sess.kb_version,
        "created_at": sess.created_at,
        "updated_at": sess.updated_at,
        "counts": {"ratings": g.ratings, "likes": g.likes, "skips": g.skips, "pairs": g.pairs},
        "guidance": state.guidance_out(g, sess),
        "finished_version_id": sess.finished_version_id,
        "base_profile_version_id": sess.base_profile_version_id,
        "rating_limit": state.config.rating_limit,
        "finish_min_ratings": state.config.finish_min_ratings,
    }


def _approved_version(db: Any, state: AppState, who: Any) -> ProfileVersion | None:
    p = state.profile_for(db, who.user.id if who.user else None, who.anon_hash)
    if p is None or not p.approved_version_id:
        return None
    return db.get(ProfileVersion, p.approved_version_id)


def _check_release(state: AppState, sess: TasteSession) -> None:
    if sess.kb_version != state.release.version:
        raise ApiError(
            409,
            "release_changed",
            "이 세션을 시작한 뒤 지식 베이스가 바뀌어 이어서 진행할 수 없습니다. 새로 시작해 주세요",
        )


@router.post("/sessions", response_model=SessionOut, status_code=201)
def create_session(
    body: SessionCreate, db: DB, state: State, who: Who, settings: Conf, response: Response
) -> dict[str, Any]:
    if body.domain != "domain.web":
        raise ApiError(400, "domain_not_open", "지금은 웹·앱 분야만 열려 있습니다")
    token = who.anon_token
    if token is None:
        token = new_anon_token()
        set_anon_cookie(response, settings, token)
    sess = TasteSession(
        id=new_id(),
        user_id=who.user.id if who.user else None,
        anon_token_hash=token_hash(token),
        entry_path=body.entry_path,
        domain=body.domain,
        kb_version=state.release.version,
        engine_config_version=state.config.version,
        seed_set=0,
        state="active",
    )
    db.add(sess)
    db.flush()
    sess.seed_set = int(hashlib.sha256(sess.id.encode()).hexdigest(), 16) % max(1, len(state.release.seeds))
    who.anon_token = token
    if body.entry_path in ("transfer", "deepen"):
        approved = _approved_version(db, state, who)
        if approved is None:
            db.rollback()
            raise ApiError(409, "no_approved_profile", "승인된 취향 프로필이 있어야 이 경로를 쓸 수 있습니다")
        sess.base_profile_version_id = approved.id
        if body.entry_path == "transfer":
            sess.state = "finished"
            sess.finished_version_id = approved.id
        else:
            if not body.focus_cluster_id:
                db.rollback()
                raise ApiError(400, "focus_required", "심화할 취향 묶음을 골라 주세요")
            tc = db.get(TasteCluster, body.focus_cluster_id)
            if tc is None or tc.profile_version_id != approved.id or tc.kind != "like":
                db.rollback()
                raise not_found("취향 묶음")
            sess.focus_cluster_key = tc.key
    db.commit()
    return session_out(state, db, sess)


@router.get("/sessions/{session_id}", response_model=SessionOut)
def get_session(session_id: str, db: DB, state: State, who: Who) -> dict[str, Any]:
    sess = owned_session(db, who, session_id)
    return session_out(state, db, sess)


@router.get("/sessions/{session_id}/next", response_model=NextOut)
def get_next(session_id: str, db: DB, state: State, who: Who) -> dict[str, Any]:
    sess = owned_session(db, who, session_id)
    if sess.state == "finished":
        return {"kind": "done", "reason": "finished", "position": 0, "chips": []}
    _check_release(state, sess)
    view, _rows, _ctx = state.view(db, sess)
    return state.next_out(view.next, view.guidance.ratings)


def _validate_reasons(state: AppState, reasons: list[Any]) -> list[dict[str, str]]:
    out = []
    for r in reasons:
        c = state.release.concept(r.attribute)
        if c is None or c.kind != "attribute" or c.status != "reviewed":
            raise ApiError(400, "unknown_reason", f"알 수 없는 이유 선택지입니다: {r.attribute}")
        out.append({"attribute": r.attribute, "pole": r.pole})
    return out


def _next_seq(db: Any, session_id: str) -> int:
    cur = db.execute(
        select(func.max(ResponseRow.seq)).where(ResponseRow.session_id == session_id)
    ).scalar_one()
    return int(cur or 0) + 1


def response_out(state: AppState, r: ResponseRow) -> dict[str, Any]:
    return {
        "id": r.id,
        "seq": r.seq,
        "kind": r.kind,
        "reference_id": r.reference_id,
        "rating": r.rating,
        "pair_id": r.pair_id,
        "choice": r.choice,
        "reasons": r.reasons or [],
        "free_text": r.free_text,
        "slot": r.slot,
        "answered_at": r.answered_at,
        "image": state.image(r.reference_id) if r.reference_id else None,
        "chips": state.chips_out(r.reference_id) if r.reference_id else [],
    }


@router.post("/sessions/{session_id}/responses", response_model=ResponseOut, status_code=201)
def post_response(session_id: str, body: ResponseCreate, db: DB, state: State, who: Who) -> dict[str, Any]:
    sess = owned_session(db, who, session_id)
    if sess.state != "active":
        raise ApiError(409, "session_finished", "이미 끝난 세션입니다")
    _check_release(state, sess)
    view, _rows, _ctx = state.view(db, sess)
    nxt = view.next
    if body.kind in ("rating", "skip"):
        if nxt.kind != "reference" or body.reference_id != nxt.reference_id:
            raise ApiError(
                409,
                "stale_item",
                "지금 보여 줄 항목과 다른 응답입니다. 화면을 새로 불러 주세요",
                state.next_out(nxt, view.guidance.ratings),
            )
        if body.kind == "rating" and body.rating is None:
            raise ApiError(400, "rating_required", "평가 값이 필요합니다")
    else:
        if nxt.kind != "pair" or nxt.pair is None or body.pair_id != nxt.pair.id:
            raise ApiError(
                409,
                "stale_item",
                "지금 보여 줄 비교와 다른 응답입니다",
                state.next_out(nxt, view.guidance.ratings),
            )
        if body.choice is None:
            raise ApiError(400, "choice_required", "비교 선택이 필요합니다")
    reasons = _validate_reasons(state, body.reasons) if body.kind == "rating" else []
    row = ResponseRow(
        session_id=sess.id,
        seq=_next_seq(db, sess.id),
        kind=body.kind,
        reference_id=body.reference_id if body.kind != "pair" else None,
        rating=body.rating if body.kind == "rating" else None,
        pair_id=body.pair_id if body.kind == "pair" else None,
        choice=body.choice if body.kind == "pair" else None,
        reasons=reasons,
        free_text=body.free_text if body.kind == "rating" else None,
        slot=nxt.slot,
        answered_at=now(),
    )
    db.add(row)
    sess.updated_at = now()
    db.commit()
    return response_out(state, row)


@router.put("/sessions/{session_id}/responses/{response_id}", response_model=ResponseOut)
def edit_response(
    session_id: str, response_id: str, body: ResponseUpdate, db: DB, state: State, who: Who
) -> dict[str, Any]:
    sess = owned_session(db, who, session_id)
    if sess.state != "active":
        raise ApiError(409, "session_finished", "이미 끝난 세션의 답은 고칠 수 없습니다")
    old = db.get(ResponseRow, response_id)
    if old is None or old.session_id != sess.id:
        raise not_found("응답")
    if old.superseded_by:
        raise ApiError(409, "superseded", "이미 고친 답입니다. 가장 최근 답을 고쳐 주세요")
    if old.kind == "skip":
        if body.rating is None:
            raise ApiError(400, "rating_required", "건너뛴 이미지는 평가 값으로만 고칠 수 있습니다")
        kind = "rating"
    else:
        kind = old.kind
    new = ResponseRow(
        session_id=sess.id,
        seq=_next_seq(db, sess.id),
        kind=kind,
        reference_id=old.reference_id,
        rating=(body.rating if body.rating is not None else old.rating) if kind == "rating" else None,
        pair_id=old.pair_id,
        choice=(body.choice or old.choice) if kind == "pair" else None,
        reasons=_validate_reasons(state, body.reasons)
        if (body.reasons is not None and kind == "rating")
        else (old.reasons or []),
        free_text=body.free_text if body.free_text is not None else old.free_text,
        slot=old.slot,
        shown_at=old.shown_at,
        answered_at=now(),
    )
    db.add(new)
    db.flush()
    old.superseded_by = new.id
    sess.updated_at = now()
    db.commit()
    return response_out(state, new)


@router.get("/sessions/{session_id}/history", response_model=HistoryOut)
def history(session_id: str, db: DB, state: State, who: Who, limit: int = 20) -> dict[str, Any]:
    sess = owned_session(db, who, session_id)
    rows = state.effective_rows(db, sess.id)
    limit = max(1, min(limit, 200))
    return {"items": [response_out(state, r) for r in reversed(rows[-limit:])]}


@router.get("/sessions/{session_id}/interim", response_model=InterimOut)
def get_interim(session_id: str, db: DB, state: State, who: Who) -> dict[str, Any]:
    sess = owned_session(db, who, session_id)
    view, rows, _ctx = state.view(db, sess)
    return state.interim_out(state.to_engine(rows), view.analysis)


@router.post("/sessions/{session_id}/finish", response_model=FinishOut)
def finish(session_id: str, db: DB, state: State, who: Who) -> dict[str, Any]:
    sess = owned_session(db, who, session_id)
    if sess.entry_path == "transfer":
        return {"session_id": sess.id, "profile_version_id": sess.finished_version_id, "status": "finished"}
    v = state.finish(db, sess, who.user.id if who.user else None)
    db.commit()
    return {"session_id": sess.id, "profile_version_id": v.id if v else None, "status": sess.state}


__all__ = ["Profile", "router"]
