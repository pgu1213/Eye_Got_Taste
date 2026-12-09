"""관리자 경로: 개요, 개념 검수, 참조 검수와 노출 제외, 주석 모드, 일치도, 변경 파일 내보내기.

주석 모드 응답에는 다른 주석자의 값과 모델(현재 속성) 값, 이미지의 출처 기록을 넣지 않는다.
"""

from __future__ import annotations

import json
import math
from typing import Annotated, Any

from fastapi import APIRouter, Query
from sqlalchemy import func, select

from api.auth import audit
from api.deps import DB, Admin, State
from api.errors import ApiError, not_found
from api.models import Annotation, ConceptReview, ReferenceFlag, TasteSession, User, VlmCall, now
from api.schemas import (
    AdminConceptList,
    AdminOverview,
    AdminReferenceList,
    AgreementOut,
    AnnotationIn,
    AnnotationNext,
    ExcludeIn,
    KbChangesOut,
    Ok,
    ReviewIn,
)
from api.service import AppState, tier_label
from pipeline import annotation as ann

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/overview", response_model=AdminOverview)
def overview(_: Admin, db: DB, state: State) -> dict[str, Any]:
    rel = state.release
    m = rel.manifest
    decided = set(db.execute(select(ConceptReview.concept_id)).scalars())
    vlm_n, vlm_cost = db.execute(
        select(func.count(), func.coalesce(func.sum(VlmCall.cost_usd), 0.0)).select_from(VlmCall)
    ).one()
    open_flags = db.execute(
        select(func.count()).select_from(ReferenceFlag).where(ReferenceFlag.resolved_at.is_(None))
    ).scalar_one()
    return {
        "release": {
            "kb_version": rel.version,
            "created_at": m.get("created_at"),
            "style_space": m.get("style_space", {}).get("model")
            if isinstance(m.get("style_space"), dict)
            else m.get("style_space"),
            "counts": m.get("metrics", {}).get("counts", {}),
        },
        "metrics": {k: v for k, v in m.get("metrics", {}).items() if k != "counts"},
        "pending_concepts": sum(
            1 for c in rel.concepts.values() if c.status != "reviewed" and c.id not in decided
        ),
        "open_flags": int(open_flags),
        "excluded_references": len(state.excluded(db)),
        "vlm_calls": int(vlm_n),
        "vlm_cost_usd": float(vlm_cost),
        "users": int(db.execute(select(func.count()).select_from(User)).scalar_one()),
        "sessions": int(db.execute(select(func.count()).select_from(TasteSession)).scalar_one()),
        "not_measured": list(m.get("not_measured", [])),
    }


def _last_decisions(db: Any) -> dict[str, str]:
    out: dict[str, str] = {}
    for r in db.execute(select(ConceptReview).order_by(ConceptReview.created_at, ConceptReview.id)).scalars():
        out[r.concept_id] = r.decision
    return out


@router.get("/concepts", response_model=AdminConceptList)
def concepts(
    _: Admin, db: DB, state: State, status: str | None = None, kind: str | None = None
) -> dict[str, Any]:
    rel = state.release
    last = _last_decisions(db)
    ref_count: dict[str, int] = {}
    for r in rel.references:
        for x in r.concepts:
            ref_count[x.get("id", "")] = ref_count.get(x.get("id", ""), 0) + 1
    items = []
    for c in sorted(rel.concepts.values(), key=lambda c: (c.kind, c.id)):
        if status and c.status != status:
            continue
        if kind and c.kind != kind:
            continue
        items.append(
            {
                "id": c.id,
                "kind": c.kind,
                "label": c.label.to_dict(),
                "status": c.status,
                "tier": c.tier,
                "sources": list(c.sources),
                "aat_id": c.aat_id,
                "reference_count": ref_count.get(c.id),
                "last_decision": last.get(c.id),
            }
        )
    return {"items": items}


@router.post("/concepts/{concept_id}/review", response_model=Ok)
def review_concept(concept_id: str, body: ReviewIn, who: Admin, db: DB, state: State) -> dict[str, Any]:
    if state.release.concept(concept_id) is None:
        raise not_found("개념")
    assert who.user is not None
    db.add(
        ConceptReview(
            concept_id=concept_id,
            reviewer_id=who.user.id,
            decision=body.decision,
            note=body.note,
            kb_version=state.release.version,
        )
    )
    audit(db, who.user.id, "concept_review", concept_id, {"decision": body.decision})
    db.commit()
    return {"ok": True}


def _flag_counts(db: Any) -> dict[str, int]:
    return dict(
        db.execute(
            select(ReferenceFlag.reference_id, func.count()).group_by(ReferenceFlag.reference_id)
        ).all()
    )


@router.get("/references", response_model=AdminReferenceList)
def references(
    _: Admin,
    db: DB,
    state: State,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    filter: str | None = None,
) -> dict[str, Any]:
    rel = state.release
    excluded = state.excluded(db)
    flags = _flag_counts(db)
    refs = rel.references
    if filter == "flagged":
        refs = [r for r in refs if flags.get(r.id)]
    elif filter == "excluded":
        refs = [r for r in refs if r.id in excluded]
    infos = rel.attribute_info
    out = []
    for r in refs[offset : offset + limit]:
        attrs = []
        for att, col in rel.attribute_column.items():
            v = float(rel.attributes[r.row, col])
            info = infos.get(att)
            attrs.append(
                {
                    "id": att,
                    "value": None if math.isnan(v) else round(v, 4),
                    "tier": info.tier if info else "M",
                    "tier_label": tier_label(info.tier if info else "M"),
                }
            )
        out.append(
            {
                "id": r.id,
                "image": state.image(r.id),
                "source": r.source,
                "source_url": r.source_url,
                "title": r.title,
                "creator": r.creator,
                "stratum": r.stratum,
                "license": r.rights.license,
                "displayable": r.rights.displayable,
                "excluded": r.id in excluded,
                "flags": int(flags.get(r.id, 0)),
                "attributes": attrs,
            }
        )
    return {"items": out, "total": len(refs)}


@router.post("/references/{reference_id}/exclude", response_model=Ok)
def exclude_reference(reference_id: str, body: ExcludeIn, who: Admin, db: DB, state: State) -> dict[str, Any]:
    if state.release.reference(reference_id) is None:
        raise not_found("이미지")
    assert who.user is not None
    t = now()
    open_flags = list(
        db.execute(
            select(ReferenceFlag).where(
                ReferenceFlag.reference_id == reference_id, ReferenceFlag.resolved_at.is_(None)
            )
        ).scalars()
    )
    for f in open_flags:
        f.resolved_at = t
        f.resolution = "exclude"
    db.add(
        ReferenceFlag(
            reference_id=reference_id,
            reason=body.reason,
            flagged_by=who.user.id,
            resolved_at=t,
            resolution="exclude",
        )
    )
    audit(db, who.user.id, "reference_excluded", reference_id, {"reason": body.reason[:200]})
    db.commit()
    return {"ok": True}


@router.post("/references/{reference_id}/restore", response_model=Ok)
def restore_reference(reference_id: str, who: Admin, db: DB, state: State) -> dict[str, Any]:
    """신고를 검토해 문제가 없으면 다시 노출한다."""
    if state.release.reference(reference_id) is None:
        raise not_found("이미지")
    assert who.user is not None
    t = now()
    for f in db.execute(select(ReferenceFlag).where(ReferenceFlag.reference_id == reference_id)).scalars():
        if f.resolved_at is None or f.resolution == "exclude":
            f.resolved_at = t
            f.resolution = "keep"
    audit(db, who.user.id, "reference_restored", reference_id)
    db.commit()
    return {"ok": True}


# ---- 주석 모드 -----------------------------------------------------------
def _guideline(att: str) -> tuple[str | None, int]:
    p = ann.ROOT / "kb" / "guidelines" / f"{att}.md"
    if not p.exists():
        return None, 1
    text = p.read_text(encoding="utf-8")
    version = 1
    if text.startswith("---"):
        head = text.split("---", 2)[1]
        for line in head.splitlines():
            if line.strip().startswith("version:"):
                try:
                    version = int(line.split(":", 1)[1].strip())
                except ValueError:
                    version = 1
    return text, version


def _sample_ids(state: AppState, round_: int) -> list[str]:
    ids = ann.load_sample(round_)
    if ids is None:
        ids = ann.sample(state.release, n=150, seed=round_)
    return ids


@router.get("/annotation/next", response_model=AnnotationNext)
def annotation_next(
    who: Admin, db: DB, state: State, round: Annotated[int, Query(ge=1)] = 1
) -> dict[str, Any]:
    assert who.user is not None
    rel = state.release
    atts = ann.annotation_attributes(rel)
    ids = ann.order_for(who.user.id, _sample_ids(state, round))
    mine = db.execute(
        select(Annotation.reference_id, Annotation.attribute_id).where(
            Annotation.annotator_id == who.user.id, Annotation.round == round
        )
    ).all()
    done_pairs = {(r, a) for r, a in mine}
    done_refs = {r for r in ids if all((r, a) in done_pairs for a in atts)}
    nxt = next((r for r in ids if r not in done_refs), None)
    attributes = []
    gv_max = 1
    for att in atts:
        c = rel.concept(att)
        if c is None:
            continue
        text, gv = _guideline(att)
        gv_max = max(gv_max, gv)
        attributes.append(
            {
                "id": att,
                "label": c.label.to_dict(),
                "definition": c.definition.to_dict(),
                "poles": {k: v.to_dict() for k, v in (c.poles or {}).items()},
                "guideline": text,
            }
        )
    return {
        "round": round,
        "guideline_version": gv_max,
        "done": len(done_refs),
        "total": len(ids),
        "reference": state.image(nxt) if nxt else None,
        "attributes": attributes,
    }


@router.post("/annotation", response_model=Ok, status_code=201)
def annotation_save(body: AnnotationIn, who: Admin, db: DB, state: State) -> dict[str, Any]:
    assert who.user is not None
    if state.release.reference(body.reference_id) is None:
        raise not_found("이미지")
    allowed = set(ann.annotation_attributes(state.release))
    bad = [v.attribute_id for v in body.values if v.attribute_id not in allowed]
    if bad:
        raise ApiError(422, "unknown_attribute", "주석 대상이 아닌 속성이 있습니다", {"attributes": bad})
    for v in body.values:
        _, gv = _guideline(v.attribute_id)
        db.add(
            Annotation(
                annotator_id=who.user.id,
                reference_id=body.reference_id,
                attribute_id=v.attribute_id,
                value=v.value,
                guideline_version=gv,
                round=body.round,
                seconds_spent=body.seconds_spent,
            )
        )
    db.commit()
    return {"ok": True}


@router.get("/agreement", response_model=AgreementOut)
def agreement(_: Admin, db: DB, state: State, round: Annotated[int, Query(ge=1)] = 1) -> dict[str, Any]:
    rs = db.execute(
        select(Annotation).where(Annotation.round == round).order_by(Annotation.created_at, Annotation.id)
    ).scalars()
    rows = [
        ann.AnnotationRow(
            r.annotator_id, r.reference_id, r.attribute_id, r.value, r.guideline_version, r.round
        )
        for r in rs
    ]
    rep = ann.agreement(
        rows,
        ann.annotation_attributes(state.release),
        round_=round,
        current=ann.current_values(state.release),
        n_boot=200,
    )
    for a in rep["attributes"]:
        c = state.release.concept(a["id"])
        a["label"] = c.label.to_dict() if c else {"ko": a["id"], "en": a["id"]}
        a["annotator_rho"] = {f"주석자 {i + 1}": v for i, v in enumerate(a["annotator_rho"].values())}
    return rep


@router.get("/export/kb-changes", response_model=KbChangesOut)
def export_kb_changes(_: Admin, db: DB, state: State) -> dict[str, Any]:
    last: dict[str, dict[str, Any]] = {}
    for r in db.execute(select(ConceptReview).order_by(ConceptReview.created_at, ConceptReview.id)).scalars():
        last[r.concept_id] = {
            "decision": r.decision,
            "note": r.note,
            "kb_version": r.kb_version,
            "at": r.created_at.isoformat(),
        }
    excluded = sorted(state.excluded(db))
    reasons: dict[str, list[str]] = {}
    for f in db.execute(select(ReferenceFlag).where(ReferenceFlag.reference_id.in_(excluded))).scalars():
        reasons.setdefault(f.reference_id, []).append(f.reason)
    status_map = {"approve": "reviewed", "hold": "held", "reject": "rejected"}
    content = {
        "kb_version": state.release.version,
        "generated_at": now().isoformat(timespec="seconds"),
        "concept_status": [
            {
                "concept": cid,
                "from": (c.status if (c := state.release.concept(cid)) else None),
                "to": status_map[d["decision"]],
                **d,
            }
            for cid, d in sorted(last.items())
        ],
        "exclusions": [{"reference_id": r, "reasons": reasons.get(r, [])} for r in excluded],
        "note": "kb/ 원본에 사람이 반영하고 커밋한 뒤 새 릴리스를 만듭니다. 릴리스 파일은 고치지 않습니다.",
    }
    return {
        "filename": f"kb-changes-{state.release.version}.json",
        "content": json.dumps(content, ensure_ascii=False, indent=1),
    }
