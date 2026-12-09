"""군집 설명: 속성, 직접 말한 근거, 제목, 관련 양식 (구현 명세 9장)."""

from __future__ import annotations

from typing import Any

import numpy as np

from engine.config import EngineConfig
from engine.release import Release
from engine.types import Response

TIER_LABEL = {"M": "계측", "C": "기관 기록", "A": "AI 추정", "H": "전문가 합의"}


def describe_attributes(
    release: Release, rows: list[int], weights: list[float], config: EngineConfig
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    w = np.array(weights, dtype=np.float64)
    for info in release.attribute_infos:
        concept = release.concept(info.id)
        if concept is None or concept.status != "reviewed" or concept.poles is None:
            continue
        vals = release.attributes[rows, info.column].astype(np.float64)
        ok = ~np.isnan(vals)
        if ok.sum() < config.describe_min_values:
            continue
        mean = float(np.sum(vals[ok] * w[ok]) / np.sum(w[ok]))
        effect = mean - 0.5
        if abs(effect) < config.describe_min_effect:
            continue
        same_side = vals[ok] > 0.5 if effect > 0 else vals[ok] < 0.5
        agree = float(np.mean(same_side))
        if agree < config.describe_min_agree:
            continue
        pole = "high" if effect > 0 else "low"
        out.append(
            {
                "id": info.id,
                "label": concept.label.to_dict(),
                "pole": pole,
                "pole_label": concept.poles[pole].to_dict(),
                "effect": round(effect, 6),
                "mean_percentile": round(mean, 6),
                "agree_share": round(agree, 6),
                "n": int(ok.sum()),
                "tier": info.tier,
                "kind": concept.kind,
            }
        )
    out.sort(key=lambda a: (-abs(a["effect"]), a["id"]))
    return out[: config.describe_max_attributes]


def title_of(attributes: list[dict[str, Any]]) -> dict[str, str]:
    if not attributes:
        return {
            "ko": "뚜렷한 공통 속성이 아직 없는 묶음",
            "en": "A group without a clear shared attribute yet",
        }
    top = attributes[:2]
    return {
        "ko": " · ".join(a["pole_label"]["ko"] for a in top),
        "en": " · ".join(a["pole_label"]["en"] for a in top),
    }


def direct_evidence(
    release: Release,
    rows: set[int],
    responses: list[Response],
    attributes: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(그 군집 이미지에서 고른 이유 횟수, 비교 쌍에서 고른 방향과 횟수)."""
    reasons: dict[tuple[str, str], list[str]] = {}
    for r in responses:
        if r.kind != "rating" or r.reference_id is None:
            continue
        row = release.ref_index.get(r.reference_id)
        if row is None or row not in rows:
            continue
        for attr, pole in r.reasons:
            reasons.setdefault((attr, pole), []).append(r.id)
    described = {a["id"] for a in attributes}
    pairs: dict[tuple[str, str], list[str]] = {}
    for r in responses:
        if r.kind != "pair" or r.choice not in ("a", "b") or r.pair_id is None:
            continue
        p = release.pair_index.get(r.pair_id)
        if p is None or p.attribute not in described:
            continue
        j = release.attribute_column[p.attribute]
        va = float(release.attributes[release.ref_index[p.a], j])
        vb = float(release.attributes[release.ref_index[p.b], j])
        chosen, other = (va, vb) if r.choice == "a" else (vb, va)
        pole = "high" if chosen >= other else "low"
        pairs.setdefault((p.attribute, pole), []).append(r.id)

    def rows_out(d: dict[tuple[str, str], list[str]]) -> list[dict[str, Any]]:
        out = []
        for (attr, pole), ids in sorted(d.items()):
            c = release.concept(attr)
            out.append(
                {
                    "attribute": attr,
                    "pole": pole,
                    "count": len(ids),
                    "response_ids": sorted(ids),
                    "pole_label": c.poles[pole].to_dict() if c and c.poles else {"ko": pole, "en": pole},
                }
            )
        out.sort(key=lambda x: (-x["count"], x["attribute"], x["pole"]))
        return out

    return rows_out(reasons), rows_out(pairs)


def related_styles(release: Release, rows: list[int], config: EngineConfig) -> list[dict[str, Any]]:
    counts: dict[str, int] = {}
    for row in rows:
        ref = release.references[row]
        for cc in ref.concepts:
            if cc.get("relation") == "EXEMPLIFIES":
                counts[cc["id"]] = counts.get(cc["id"], 0) + 1
    out = []
    n = len(rows)
    for cid, k in sorted(counts.items()):
        c = release.concept(cid)
        if c is None or c.kind != "style" or c.status != "reviewed":
            continue
        if k >= config.style_min_count and k / n >= config.style_min_share:
            out.append(
                {
                    "id": cid,
                    "label": c.label.to_dict(),
                    "members_with_term": k,
                    "members": n,
                    "aat_id": c.aat_id,
                    "tier": c.tier,
                    "evidence": {"ko": f"기관 기록 {n}장 중 {k}장", "en": f"{k} of {n} institution records"},
                }
            )
    out.sort(key=lambda s: (-s["members_with_term"], s["id"]))
    return out
