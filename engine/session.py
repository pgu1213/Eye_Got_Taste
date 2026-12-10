"""엔진의 바깥 입구: (릴리스, 응답 목록, 설정) → (다음 항목, 중간 결과, 안내, 프로필 스냅숏).

API와 시뮬레이터가 같은 함수를 부른다. 상태를 쌓지 않고 매번 응답 목록에서 다시 계산한다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from engine import preference
from engine.cluster import Group, cluster_rows, stability
from engine.config import EngineConfig
from engine.describe import TIER_LABEL, describe_attributes, direct_evidence, related_styles, title_of
from engine.release import Release
from engine.select import counts, next_item
from engine.types import GPResult, Guidance, NextItem, Response, SessionContext, Snapshot

STRENGTH_ORDER = {"weak": 0, "medium": 1, "strong": 2}


def effective_ratings(release: Release, responses: list[Response]) -> dict[int, tuple[int, str]]:
    """행 번호 → (평가, 응답 식별자). 같은 참조가 여러 번이면 마지막."""
    out: dict[int, tuple[int, str]] = {}
    for r in responses:
        if r.kind == "rating" and r.reference_id is not None and r.rating is not None:
            row = release.ref_index.get(r.reference_id)
            if row is not None:
                out[row] = (int(r.rating), r.id)
    return out


@dataclass
class Analysis:
    gp: GPResult
    ratings: dict[int, tuple[int, str]]
    liked: list[int]
    liked_w: list[float]
    disliked: list[int]
    disliked_w: list[float]
    like_groups: list[Group]
    avoid_groups: list[Group]


def like_thresholds(ratings: dict[int, tuple[int, str]], config: EngineConfig) -> tuple[int, int]:
    """(좋아요로 볼 최소 평가, 싫어요로 볼 최대 평가).

    relative 규칙에서는 평가 중앙값이 +1 이상인 후한 사람의 +1을 보통으로, 중앙값이 −1 이하인
    박한 사람의 −1을 보통으로 본다. 평가가 like_rule_min_ratings개보다 적으면 늘 +1, −1.
    """
    if config.like_rule != "relative" or len(ratings) < config.like_rule_min_ratings:
        return 1, -1
    med = float(np.median([v for v, _ in ratings.values()]))
    return (2 if med >= 1 else 1), (-2 if med <= -1 else -1)


def analyze(release: Release, responses: list[Response], config: EngineConfig) -> Analysis:
    gp = preference.fit(release, responses, config)
    ratings = effective_ratings(release, responses)
    like_at, dislike_at = like_thresholds(ratings, config)
    liked = sorted(r for r, (v, _) in ratings.items() if v >= like_at)
    liked_w = [2.0 if ratings[r][0] >= 2 else 1.0 for r in liked]
    disliked = sorted(r for r, (v, _) in ratings.items() if v <= dislike_at)
    disliked_w = [2.0 if ratings[r][0] <= -2 else 1.0 for r in disliked]
    like_groups = cluster_rows(release, liked, liked_w, config)
    avoid_groups = cluster_rows(release, disliked, disliked_w, config)
    return Analysis(gp, ratings, liked, liked_w, disliked, disliked_w, like_groups, avoid_groups)


def compute_next(
    release: Release,
    responses: list[Response],
    config: EngineConfig,
    ctx: SessionContext,
    a: Analysis | None = None,
) -> NextItem:
    a = a or analyze(release, responses, config)
    return next_item(release, responses, config, ctx, a.gp, a.like_groups, a.liked)


def _strength(size: int, stab: float, mean_rating: float, config: EngineConfig) -> str:
    if (
        size >= config.strong_min_size
        and stab >= config.strong_min_stability
        and mean_rating >= config.strong_min_mean_rating
    ):
        return "strong"
    if size >= config.medium_min_size and stab >= config.medium_min_stability:
        return "medium"
    return "weak"


def _lower(strength: str) -> str:
    return {"strong": "medium", "medium": "weak", "weak": "weak"}[strength]


def _representatives(
    release: Release, rows: list[int], ratings: dict[int, tuple[int, str]], k: int = 4
) -> list[str]:
    sim = release.sim64()
    centrality = {r: float(sim[r, rows].mean()) for r in rows}
    order = sorted(rows, key=lambda r: (-abs(ratings[r][0]), -centrality[r], release.references[r].id))
    return [release.references[r].id for r in order[:k]]


def _cluster_block(
    release: Release,
    group: Group,
    key: str,
    kind: str,
    stab: float,
    a: Analysis,
    responses: list[Response],
    config: EngineConfig,
) -> dict[str, Any]:
    rows = list(group.rows)
    weights = list(group.weights)
    ratings = [a.ratings[r][0] for r in rows]
    mean_rating = float(np.mean(ratings))
    attrs = describe_attributes(release, rows, weights, config)
    if kind == "avoid":
        size_ok = len(rows)
        strength = _strength(size_ok, stab, abs(mean_rating), config)
    else:
        strength = _strength(len(rows), stab, mean_rating, config)
    only_ai = bool(attrs) and all(x["tier"] == "A" for x in attrs)
    display = _lower(strength) if only_ai else strength
    reasons, pair_ev = direct_evidence(release, set(rows), responses, attrs)
    styles = related_styles(release, rows, config) if kind == "like" else []
    members = [
        {
            "reference_id": release.references[r].id,
            "rating": a.ratings[r][0],
            "response_id": a.ratings[r][1],
            "weight": w,
        }
        for r, w in zip(rows, weights, strict=True)
    ]
    evidence = [
        {
            "reference_id": m["reference_id"],
            "response_id": m["response_id"],
            "weight": m["weight"],
            "role": "liked" if kind == "like" else "disliked",
        }
        for m in members
    ]
    for rr in reasons:
        for rid in rr["response_ids"]:
            evidence.append(
                {
                    "reference_id": None,
                    "response_id": rid,
                    "weight": 1.0,
                    "role": "reason",
                    "attribute": rr["attribute"],
                    "pole": rr["pole"],
                }
            )
    for pr in pair_ev:
        for rid in pr["response_ids"]:
            evidence.append(
                {
                    "reference_id": None,
                    "response_id": rid,
                    "weight": 1.0,
                    "role": "pair",
                    "attribute": pr["attribute"],
                    "pole": pr["pole"],
                }
            )
    for x in attrs:
        x["tier_label"] = TIER_LABEL[x["tier"]]
    return {
        "key": key,
        "kind": kind,
        "title": title_of(attrs),
        "size": len(rows),
        "weight": float(sum(weights)),
        "mean_rating": round(mean_rating, 6),
        "stability": round(stab, 6),
        "strength": strength,
        "display_tier": display,
        "ai_only": only_ai,
        "attributes": attrs,
        "reasons": reasons,
        "pairs": pair_ev,
        "style_concepts": styles,
        "members": members,
        "representatives": _representatives(release, rows, a.ratings),
        "evidence": evidence,
    }


def _ordered(groups: list[Group], min_size: int) -> list[Group]:
    big = [g for g in groups if len(g.rows) >= min_size]
    return sorted(big, key=lambda g: (-sum(g.weights), -len(g.rows), g.rows[0]))


def build_snapshot(
    release: Release,
    responses: list[Response],
    config: EngineConfig,
    ctx: SessionContext,
    previous: Snapshot | None = None,
    a: Analysis | None = None,
) -> Snapshot:
    from engine.version import match_clusters

    a = a or analyze(release, responses, config)
    like = _ordered(a.like_groups, config.cluster_min_size)
    avoid = _ordered(a.avoid_groups, config.cluster_min_size)
    like_stab = stability(release, a.liked, a.liked_w, like, config, f"{ctx.session_id}:like")
    avoid_stab = stability(release, a.disliked, a.disliked_w, avoid, config, f"{ctx.session_id}:avoid")
    clusters = [
        _cluster_block(release, g, f"c{i + 1}", "like", s, a, responses, config)
        for i, (g, s) in enumerate(zip(like, like_stab, strict=True))
    ]
    avoids = [
        _cluster_block(release, g, f"a{i + 1}", "avoid", s, a, responses, config)
        for i, (g, s) in enumerate(zip(avoid, avoid_stab, strict=True))
    ]
    matches = match_clusters(release, previous, clusters, config) if previous else {}
    for c in clusters:
        if c["strength"] == "weak" or c["size"] < config.medium_min_size:
            c["status"] = "candidate"
        elif previous is not None and c["key"] not in matches or previous is None:
            c["status"] = "new"
        else:
            c["status"] = "confirmed"
        c["previous_key"] = matches.get(c["key"])
    for c in avoids:
        c["status"] = "candidate" if c["strength"] == "weak" else "confirmed"
        c["previous_key"] = None
    clustered = {r for g in like for r in g.rows}
    loose = [r for r in a.liked if r not in clustered]
    ratings_n, skips_n, pairs_n, _ = counts(responses)
    return {
        "schema": 1,
        "kb_version": release.version,
        "engine_config_version": config.version,
        "engine_config_fingerprint": config.fingerprint(),
        "entry_path": ctx.entry_path,
        "threshold": round(release.cluster_threshold(config.cluster_percentile), 6),
        "counts": {
            "ratings": ratings_n,
            "likes": len(a.liked),
            "dislikes": len(a.disliked),
            "skips": skips_n,
            "pairs": pairs_n,
        },
        "clusters": clusters,
        "avoid": avoids,
        "unclustered": [
            {
                "reference_id": release.references[r].id,
                "rating": a.ratings[r][0],
                "response_id": a.ratings[r][1],
            }
            for r in loose
        ],
    }


def interim(
    release: Release, responses: list[Response], config: EngineConfig, a: Analysis | None = None
) -> dict[str, Any]:
    """중간 결과: 묶음별 대표 이미지와 쉬운 말 속성만. 양식 이름과 제목은 넣지 않는다."""
    a = a or analyze(release, responses, config)
    groups = []
    for i, g in enumerate(_ordered(a.like_groups, config.cluster_min_size)):
        attrs = describe_attributes(release, list(g.rows), list(g.weights), config)
        groups.append(
            {
                "key": f"g{i + 1}",
                "size": len(g.rows),
                "representatives": _representatives(release, list(g.rows), a.ratings),
                "attributes": [
                    {"id": x["id"], "pole": x["pole"], "pole_label": x["pole_label"], "tier": x["tier"]}
                    for x in attrs
                ],
            }
        )
    clustered = {r for g in a.like_groups if len(g.rows) >= config.cluster_min_size for r in g.rows}
    loose = [release.references[r].id for r in a.liked if r not in clustered]
    return {"groups": groups, "unclustered": loose, "likes": len(a.liked)}


def guidance(
    release: Release,
    responses: list[Response],
    config: EngineConfig,
    ctx: SessionContext,
    a: Analysis | None = None,
    nxt: NextItem | None = None,
    with_stability: bool = True,
) -> Guidance:
    a = a or analyze(release, responses, config)
    nxt = nxt or compute_next(release, responses, config, ctx, a)
    ratings_n, skips_n, pairs_n, _ = counts(responses)
    likes = len(a.liked)
    # 중간 결과: 처음 조건을 채운 평가 수 r0에서 권하고 이후 10개마다
    r0 = None
    run_r, run_l = 0, 0
    for r in responses:
        if r.kind == "rating" and r.rating is not None:
            run_r += 1
            run_l += 1 if r.rating >= 1 else 0
            if r0 is None and run_r >= config.interim_min_ratings and run_l >= config.interim_min_likes:
                r0 = run_r
    interim_available = r0 is not None
    interim_recommended = r0 is not None and (ratings_n - r0) % config.interim_every == 0
    share: float | None = None
    finish_rec = False
    if ratings_n >= config.finish_min_ratings:
        seen_rows = set(a.ratings)
        mask = np.ones(len(release.references), dtype=bool)
        if seen_rows:
            mask[list(seen_rows)] = False
        mask &= release.displayable
        if mask.any() and a.gp.total_var > 0:
            share = float(a.gp.info_gain[mask].max() / a.gp.total_var)
        if share is not None and share < config.finish_info_share:
            finish_rec = True
        elif with_stability:
            like = _ordered(a.like_groups, config.cluster_min_size)
            stabs = stability(release, a.liked, a.liked_w, like, config, f"{ctx.session_id}:like")
            strong = []
            for g, s in zip(like, stabs, strict=True):
                mean_rating = float(np.mean([a.ratings[r][0] for r in g.rows]))
                if _strength(len(g.rows), s, mean_rating, config) == "strong":
                    strong.append(s)
            if strong and all(s >= config.finish_stability for s in strong):
                finish_rec = True
    limit = ratings_n >= config.rating_limit
    return Guidance(
        ratings=ratings_n,
        likes=likes,
        skips=skips_n,
        pairs=pairs_n,
        interim_available=interim_available,
        interim_recommended=bool(interim_recommended),
        finish_available=ratings_n > 0,
        finish_recommended=finish_rec or limit or (nxt.kind == "done"),
        compare_next=nxt.kind == "pair",
        limit_reached=limit,
        exhausted=nxt.kind == "done" and nxt.reason == "exhausted",
        max_info_gain_share=None if share is None else round(share, 6),
    )
