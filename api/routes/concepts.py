"""개념 상세와 표시용 이미지."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Query
from fastapi.responses import FileResponse

from api.deps import DB, State
from api.errors import ApiError, not_found
from api.schemas import ConceptOut
from api.service import tier_label

router = APIRouter(tags=["concepts"])

AAT_URL = "http://vocab.getty.edu/page/aat/{}"


def aat_url(aat_id: str | None) -> str | None:
    if not aat_id:
        return None
    return AAT_URL.format(str(aat_id).removeprefix("aat:"))


@router.get("/concepts/{concept_id}", response_model=ConceptOut)
def get_concept(concept_id: str, db: DB, state: State) -> dict[str, Any]:
    rel = state.release
    c = rel.concept(concept_id)
    if c is None or c.status != "reviewed":
        raise not_found("개념")
    relations = []
    for r in rel.relations:
        if r.source == concept_id or r.target == concept_id:
            other = r.target if r.source == concept_id else r.source
            oc = rel.concept(other)
            if oc is not None and oc.status != "reviewed":
                continue
            relations.append(
                {
                    "id": r.id,
                    "type": r.type,
                    "direction": "out" if r.source == concept_id else "in",
                    "other_id": other,
                    "other_label": oc.label.to_dict() if oc else None,
                    "other_kind": oc.kind if oc else None,
                    "tier": r.tier,
                    "params": r.params,
                }
            )
    excluded = state.excluded(db)
    examples: list[dict[str, Any]] = []
    examples_low: list[dict[str, Any]] = []
    if c.kind == "attribute" and concept_id in rel.attribute_column:
        col = rel.attribute_column[concept_id]
        vals = rel.attributes[:, col]
        order = [int(i) for i in vals.argsort()]
        disp = rel.displayable
        ok = [i for i in order if disp[i] and rel.references[i].id not in excluded and vals[i] == vals[i]]
        examples = [state.image(rel.references[i].id) for i in reversed(ok[-6:])]
        examples_low = [state.image(rel.references[i].id) for i in ok[:6]]
    else:
        for ref in rel.references:
            if not ref.rights.displayable or ref.id in excluded:
                continue
            if any(x.get("id") == concept_id for x in ref.concepts):
                examples.append(state.image(ref.id))
            if len(examples) >= 8:
                break
    return {
        "id": c.id,
        "kind": c.kind,
        "label": c.label.to_dict(),
        "definition": c.definition.to_dict(),
        "tier": c.tier,
        "tier_label": tier_label(c.tier),
        "ai_estimate": c.tier == "A",
        "sources": list(c.sources),
        "aat_id": c.aat_id,
        "aat_url": aat_url(c.aat_id),
        "wikidata_id": c.wikidata_id,
        "poles": {k: v.to_dict() for k, v in c.poles.items()} if c.poles else None,
        "relations": relations,
        "examples": examples,
        "examples_low": examples_low,
    }


@router.get(
    "/media/{reference_id}",
    response_class=FileResponse,
    responses={200: {"content": {"image/webp": {}}, "description": "WebP 이미지"}},
)
def get_media(
    reference_id: str, db: DB, state: State, w: Annotated[int, Query(description="480 또는 960")] = 960
) -> FileResponse:
    if w not in (480, 960):
        raise ApiError(422, "bad_width", "w는 480 또는 960입니다")
    ref = state.release.reference(reference_id)
    if ref is None or not ref.rights.displayable or reference_id in state.excluded(db):
        raise not_found("이미지")
    path = state.media_path(reference_id, int(w))
    if not path.exists():
        raise not_found("이미지")
    return FileResponse(path, media_type="image/webp", headers={"Cache-Control": "public, max-age=604800"})
