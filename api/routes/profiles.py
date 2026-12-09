"""프로필 경로: 현재 프로필, 버전(컬렉션), 취향 상세, 차이 목록, 승인과 거절."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from sqlalchemy import select

from api.deps import DB, State, Who
from api.errors import not_found
from api.models import Profile, ProfileVersion, TasteCluster, TasteSession
from api.schemas import ClusterDetail, DecisionIn, DiffOut, ProfileSummary, VersionOut
from api.service import AppState, tier_label

router = APIRouter(tags=["profiles"])


def owns_profile(db: Any, who: Any, profile: Profile) -> bool:
    if profile.user_id is not None:
        return who.user is not None and who.user.id == profile.user_id
    if profile.session_id and who.anon_hash:
        sess = db.get(TasteSession, profile.session_id)
        return sess is not None and sess.user_id is None and sess.anon_token_hash == who.anon_hash
    return False


def owned_version(db: Any, who: Any, version_id: str) -> ProfileVersion:
    v = db.get(ProfileVersion, version_id)
    if v is None:
        raise not_found("버전")
    p = db.get(Profile, v.profile_id)
    if p is None or not owns_profile(db, who, p):
        raise not_found("버전")
    return v


def version_summary(v: ProfileVersion) -> dict[str, Any]:
    return {
        "id": v.id,
        "number": v.number,
        "status": v.status,
        "created_at": v.created_at,
        "decided_at": v.decided_at,
        "cluster_count": len(v.snapshot.get("clusters", [])),
        "source_session_id": v.source_session_id,
        "parent_version_id": v.parent_version_id,
    }


def profile_summary(db: Any, profile: Profile | None) -> dict[str, Any]:
    if profile is None:
        return {"profile_id": None, "approved": None, "drafts": [], "history": []}
    versions = list(
        db.execute(
            select(ProfileVersion)
            .where(ProfileVersion.profile_id == profile.id)
            .order_by(ProfileVersion.number.desc())
        ).scalars()
    )
    approved = next((v for v in versions if v.id == profile.approved_version_id), None)
    return {
        "profile_id": profile.id,
        "approved": version_summary(approved) if approved else None,
        "drafts": [version_summary(v) for v in versions if v.status == "draft"],
        "history": [version_summary(v) for v in versions],
    }


def _attr_out(x: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": x["id"],
        "label": x["label"],
        "pole": x["pole"],
        "pole_label": x["pole_label"],
        "effect": x["effect"],
        "agree_share": x["agree_share"],
        "n": x["n"],
        "tier": x["tier"],
        "tier_label": tier_label(x["tier"]),
        "ai_estimate": x["tier"] == "A",
        "kind": x.get("kind", "attribute"),
    }


def cluster_summary(state: AppState, row: TasteCluster, block: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row.id,
        "key": row.key,
        "kind": row.kind,
        "title": row.title,
        "strength": row.strength,
        "display_tier": row.display_tier,
        "status": row.status,
        "stability": row.stability,
        "size": block.get("size", 0),
        "mean_rating": block.get("mean_rating", 0.0),
        "ai_only": bool(block.get("ai_only", False)),
        "carried_over": bool(block.get("carried_over", False)),
        "images": [state.image(r) for r in block.get("representatives", [])],
        "attributes": [_attr_out(x) for x in block.get("attributes", [])],
    }


def _blocks(v: ProfileVersion) -> dict[tuple[str, str], dict[str, Any]]:
    out = {}
    for b in v.snapshot.get("clusters", []):
        out[("like", b["key"])] = b
    for b in v.snapshot.get("avoid", []):
        out[("avoid", b["key"])] = b
    return out


@router.get("/profiles/current", response_model=ProfileSummary)
def current(db: DB, state: State, who: Who) -> dict[str, Any]:
    p = state.profile_for(db, who.user.id if who.user else None, who.anon_hash)
    return profile_summary(db, p)


@router.get("/profile-versions/{version_id}", response_model=VersionOut)
def get_version(version_id: str, db: DB, state: State, who: Who) -> dict[str, Any]:
    v = owned_version(db, who, version_id)
    rows = list(db.execute(select(TasteCluster).where(TasteCluster.profile_version_id == v.id)).scalars())
    blocks = _blocks(v)
    like = sorted((r for r in rows if r.kind == "like"), key=lambda r: int(r.key[1:]))
    avoid = sorted((r for r in rows if r.kind == "avoid"), key=lambda r: int(r.key[1:]))
    sess = db.get(TasteSession, v.source_session_id) if v.source_session_id else None
    return {
        "version": version_summary(v),
        "kb_version": v.snapshot.get("kb_version", ""),
        "entry_path": sess.entry_path if sess else v.snapshot.get("entry_path", "new"),
        "counts": v.snapshot.get("counts", {}),
        "clusters": [cluster_summary(state, r, blocks.get(("like", r.key), {})) for r in like],
        "avoid": [cluster_summary(state, r, blocks.get(("avoid", r.key), {})) for r in avoid],
        "unclustered": [state.image(u["reference_id"]) for u in v.snapshot.get("unclustered", [])],
    }


@router.get("/profile-versions/{version_id}/clusters/{cluster_id}", response_model=ClusterDetail)
def get_cluster(version_id: str, cluster_id: str, db: DB, state: State, who: Who) -> dict[str, Any]:
    v = owned_version(db, who, version_id)
    row = db.get(TasteCluster, cluster_id)
    if row is None or row.profile_version_id != v.id:
        raise not_found("취향 묶음")
    block = _blocks(v).get((row.kind, row.key), {})
    styles = []
    for s in block.get("style_concepts", []):
        aat = s.get("aat_id")
        styles.append(
            {
                "id": s["id"],
                "label": s["label"],
                "members_with_term": s["members_with_term"],
                "members": s["members"],
                "aat_id": aat,
                "aat_url": f"http://vocab.getty.edu/page/aat/{aat}" if aat and str(aat).isdigit() else None,
                "evidence": s["evidence"],
            }
        )

    def counts(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [
            {
                "attribute": x["attribute"],
                "pole": x["pole"],
                "count": x["count"],
                "pole_label": x["pole_label"],
            }
            for x in items
        ]

    return {
        "cluster": cluster_summary(state, row, block),
        "version_id": v.id,
        "members": [
            {
                "image": state.image(m["reference_id"]),
                "rating": m["rating"],
                "response_id": m.get("response_id"),
                "weight": m["weight"],
            }
            for m in block.get("members", [])
        ],
        "reasons": counts(block.get("reasons", [])),
        "pairs": counts(block.get("pairs", [])),
        "style_concepts": styles,
    }


@router.get("/profile-versions/{version_id}/diff", response_model=DiffOut)
def get_diff(version_id: str, db: DB, who: Who) -> dict[str, Any]:
    v = owned_version(db, who, version_id)
    items = []
    for it in v.diff.get("items", []):
        default = "reject" if it["kind"] == "not_observed" else "accept"
        items.append(
            {
                **{
                    k: it.get(k)
                    for k in (
                        "id",
                        "kind",
                        "cluster_key",
                        "previous_key",
                        "title",
                        "strength_before",
                        "strength_after",
                    )
                },
                "decision": it.get("decision"),
                "default_decision": default,
            }
        )
    return {"version_id": v.id, "parent_version_id": v.parent_version_id, "status": v.status, "items": items}


@router.post("/profile-versions/{version_id}/decision", response_model=DiffOut)
def decide(version_id: str, body: DecisionIn, db: DB, state: State, who: Who) -> dict[str, Any]:
    from api.auth import audit

    v = owned_version(db, who, version_id)
    state.decide(db, v, body.decision, {i.id: i.decision for i in body.items})
    audit(
        db,
        who.user.id if who.user else "anon",
        f"version_{body.decision}",
        v.id,
        {"items": [i.model_dump() for i in body.items]},
    )
    db.commit()
    return get_diff(version_id, db, who)
