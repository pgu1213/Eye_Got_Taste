"""가이드 경로: 만들기, 조회, 요청서, 토큰 파일."""

from __future__ import annotations

import json
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query
from fastapi.responses import Response as RawResponse
from sqlalchemy import select

from api.auth import audit
from api.deps import DB, State, Who
from api.errors import ApiError, not_found
from api.models import DesignGuide, Profile, ProfileVersion, TasteCluster
from api.routes.profiles import owned_version, owns_profile
from api.schemas import BriefOut, GuideCreate, GuideOut
from engine.guide.compile import GuideInputError, compile_guide

router = APIRouter(tags=["guides"])


def guide_out(g: DesignGuide) -> dict[str, Any]:
    return {
        "id": g.id,
        "profile_version_id": g.profile_version_id,
        "domain": g.domain,
        "primary_cluster_id": g.primary_cluster_id,
        "secondary_cluster_id": g.secondary_cluster_id,
        "tokens": g.tokens,
        "css": g.briefs.get("_css", ""),
        "guide_md": g.guide_md,
        "evidence": g.briefs.get("_evidence", []),
        "validation": g.validation.get("results", []),
        "kb_version": g.kb_version,
        "content_hash": g.content_hash,
        "created_at": g.created_at,
    }


def owned_guide(db: Any, who: Any, guide_id: str) -> DesignGuide:
    g = db.get(DesignGuide, guide_id)
    if g is None:
        raise not_found("가이드")
    v = db.get(ProfileVersion, g.profile_version_id)
    p = db.get(Profile, v.profile_id) if v else None
    if p is None or not owns_profile(db, who, p):
        raise not_found("가이드")
    return g


def _cluster_row(db: Any, version_id: str, cluster_id: str) -> TasteCluster:
    c = db.get(TasteCluster, cluster_id)
    if c is None or c.profile_version_id != version_id or c.kind != "like":
        raise ApiError(422, "bad_cluster", "이 버전의 취향 묶음이 아닙니다")
    return c


@router.post(
    "/guides", response_model=GuideOut, status_code=201, responses={422: {"description": "검증기가 막음"}}
)
def create_guide(body: GuideCreate, db: DB, state: State, who: Who) -> dict[str, Any]:
    v = owned_version(db, who, body.profile_version_id)
    if v.status != "approved":
        raise ApiError(409, "not_approved", "승인된 버전에서만 가이드를 만들 수 있습니다")
    if body.domain != "domain.web":
        raise ApiError(422, "domain_closed", "1차에서는 웹·앱 분야만 열려 있습니다")
    prim = _cluster_row(db, v.id, body.primary_cluster_id)
    sec = _cluster_row(db, v.id, body.secondary_cluster_id) if body.secondary_cluster_id else None
    if sec is not None and sec.id == prim.id:
        sec = None
    # 같은 입력이면 이미 만든 가이드를 돌려준다
    existing = db.execute(
        select(DesignGuide).where(
            DesignGuide.profile_version_id == v.id,
            DesignGuide.primary_cluster_id == prim.id,
            DesignGuide.secondary_cluster_id.is_(None)
            if sec is None
            else DesignGuide.secondary_cluster_id == sec.id,
            DesignGuide.domain == body.domain,
            DesignGuide.kb_version == state.release.version,
        )
    ).scalar_one_or_none()
    if existing is not None:
        return guide_out(existing)
    try:
        res = compile_guide(
            state.release,
            v.snapshot,
            prim.key,
            sec.key if sec else None,
            state.config,
            domain=body.domain,
            version_label=f"버전 {v.number}",
        )
    except GuideInputError as e:
        raise ApiError(422, "bad_input", str(e)) from e
    if not res.passed:
        failed = [x for x in res.validation if not x["passed"]]
        audit(
            db,
            who.user.id if who.user else None,
            "guide_blocked",
            v.id,
            {"failed": [x["id"] for x in failed]},
        )
        db.commit()
        raise ApiError(
            422,
            "validation_failed",
            "검증기를 통과하지 못해 가이드를 저장하지 않았습니다",
            {"validation": res.validation},
        )
    g = DesignGuide(
        profile_version_id=v.id,
        domain=body.domain,
        primary_cluster_id=prim.id,
        secondary_cluster_id=sec.id if sec else None,
        tokens=res.tokens,
        guide_md=res.guide_md,
        briefs={**res.briefs, "_css": res.css, "_evidence": res.evidence},
        validation={"results": res.validation},
        kb_version=state.release.version,
        content_hash=res.content_hash,
    )
    db.add(g)
    audit(db, who.user.id if who.user else None, "guide_created", g.id, {"version": v.id})
    db.commit()
    return guide_out(g)


@router.get("/guides/{guide_id}", response_model=GuideOut)
def get_guide(guide_id: str, db: DB, who: Who) -> dict[str, Any]:
    return guide_out(owned_guide(db, who, guide_id))


@router.get("/guides/{guide_id}/brief", response_model=BriefOut)
def get_brief(
    guide_id: str,
    db: DB,
    who: Who,
    target: Annotated[Literal["ai", "designer"], Query()] = "ai",
    lang: Annotated[Literal["ko", "en"], Query()] = "ko",
) -> dict[str, Any]:
    g = owned_guide(db, who, guide_id)
    return {"target": target, "lang": lang, "text": g.briefs[target][lang]}


@router.get(
    "/guides/{guide_id}/tokens",
    response_class=RawResponse,
    responses={200: {"content": {"application/json": {}, "text/css": {}}, "description": "토큰 파일"}},
)
def get_tokens(
    guide_id: str, db: DB, who: Who, format: Annotated[Literal["dtcg", "css"], Query()] = "dtcg"
) -> RawResponse:
    g = owned_guide(db, who, guide_id)
    if format == "css":
        return RawResponse(
            g.briefs.get("_css", ""),
            media_type="text/css; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="taste.tokens.css"'},
        )
    return RawResponse(
        json.dumps(g.tokens, ensure_ascii=False, indent=2, sort_keys=True),
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="taste.tokens.json"'},
    )


@router.get("/profile-versions/{version_id}/guides", response_model=list[GuideOut])
def list_guides(version_id: str, db: DB, who: Who) -> list[dict[str, Any]]:
    v = owned_version(db, who, version_id)
    gs = db.execute(
        select(DesignGuide)
        .where(DesignGuide.profile_version_id == v.id)
        .order_by(DesignGuide.created_at.desc())
    ).scalars()
    return [guide_out(g) for g in gs]
