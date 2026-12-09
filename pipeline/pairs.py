"""비교 쌍, 이유 선택지, 첫 12장 (구현 명세 W4의 4~6단계)."""

from __future__ import annotations

from typing import Any

import numpy as np
from numpy.typing import NDArray

PAIRS_PER_ATTRIBUTE = 40
PAIR_MIN_DELTA = 0.5
PAIR_MIN_COUNT = 10
# 다른 계측 속성 조건의 완화 단계.
# 명세의 기본값은 "각각 0.15 이하", 부족하면 "각각 0.2 이하"다.
# 계측 속성 11개를 모두 묶는 조건은 실제로 쌍이 거의 남지 않아서(견본 0쌍),
# 평균 차이와 최대 차이로 거는 단계를 뒤에 더했다. eval/preregistered.yaml의 changes에 기록.
PAIR_LADDER: tuple[dict[str, Any], ...] = (
    {"level": "each_0.15", "each": 0.15},
    {"level": "each_0.2", "each": 0.2},
    {"level": "mean_0.15_max_0.4", "mean": 0.15, "max": 0.4},
    {"level": "mean_0.2_max_0.5", "mean": 0.2, "max": 0.5},
)


def make_pairs(
    ids: list[str],
    attrs: NDArray[np.float64],
    attr_ids: list[str],
    attr_tiers: dict[str, str],
    measured_cols: list[int],
    style: NDArray[np.float64],
    directions: NDArray[np.float64],
    eligible_attrs: list[str],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    pairs: list[dict[str, Any]] = []
    report: dict[str, Any] = {}
    n = len(ids)
    iu, ju = np.triu_indices(n, k=1)
    for attr in eligible_attrs:
        k = attr_ids.index(attr)
        col = attrs[:, k]
        delta = np.abs(col[iu] - col[ju])
        base = ~np.isnan(delta) & (delta >= PAIR_MIN_DELTA)
        others = [c for c in measured_cols if c != k]
        diffs = np.abs(attrs[iu][:, others] - attrs[ju][:, others])
        diffs = np.nan_to_num(diffs, nan=1.0)
        # 대상 속성 방향을 지운 스타일 거리
        d = directions[k]
        nd = np.linalg.norm(d)
        s = style.copy()
        if nd > 0:
            u = d / nd
            s = s - np.outer(s @ u, u)
        sn = np.linalg.norm(s, axis=1, keepdims=True)
        sn[sn == 0] = 1
        s = s / sn
        dist = 1.0 - np.sum(s[iu] * s[ju], axis=1)
        chosen_level = None
        picked: NDArray[np.int64] = np.array([], dtype=np.int64)
        for step in PAIR_LADDER:
            if "each" in step:
                ok = base & np.all(diffs <= step["each"], axis=1)
            else:
                ok = base & (diffs.mean(axis=1) <= step["mean"]) & (diffs.max(axis=1) <= step["max"])
            cand = np.nonzero(ok)[0]
            if len(cand) >= PAIR_MIN_COUNT:
                order = cand[np.lexsort((cand, dist[cand]))]
                picked = order[:PAIRS_PER_ATTRIBUTE]
                chosen_level = step["level"]
                break
        report[attr] = {"level": chosen_level, "count": int(len(picked))}
        if chosen_level is None:
            continue
        for rank, idx in enumerate(picked):
            a, b = int(iu[idx]), int(ju[idx])
            pairs.append(
                {
                    "id": f"pair:{attr.split('.', 1)[1]}:{rank:02d}",
                    "a": ids[a],
                    "b": ids[b],
                    "attribute": attr,
                    "delta": round(float(delta[idx]), 6),
                    "style_distance": round(float(dist[idx]), 6),
                    "tier": attr_tiers[attr],
                    "level": chosen_level,
                }
            )
    return pairs, report


def make_chips(
    ids: list[str],
    attrs: NDArray[np.float64],
    attr_ids: list[str],
    chip_texts: dict[str, dict[str, dict[str, str]]],
) -> dict[str, list[dict[str, Any]]]:
    """이미지마다 극단적인 속성 순으로 4~8개. 문구는 개념 YAML의 chips에서만 가져온다."""
    usable = [j for j, a in enumerate(attr_ids) if a in chip_texts]
    out: dict[str, list[dict[str, Any]]] = {}
    for i, rid in enumerate(ids):
        cands = []
        for j in usable:
            v = attrs[i, j]
            if np.isnan(v):
                continue
            cands.append((abs(v - 0.5), attr_ids[j], "high" if v >= 0.5 else "low", v))
        cands.sort(key=lambda t: (-t[0], t[1]))
        strong = [c for c in cands if c[3] >= 0.8 or c[3] <= 0.2][:8]
        chosen = list(strong)
        for c in cands:
            if len(chosen) >= 4:
                break
            if c not in chosen:
                chosen.append(c)
        out[rid] = [
            {"attribute": a, "pole": pole, "text": chip_texts[a][pole]} for (_, a, pole, _) in chosen[:8]
        ]
    return out


def make_seeds(
    ids: list[str],
    strata: list[str],
    sim: NDArray[np.float64],
    *,
    sets: int = 5,
    size: int = 12,
    per_stratum: int = 3,
) -> list[list[str]]:
    """보정 유사도로 가장 먼 것을 차례로 고르는 k-center. 한 갈래에서 3장 이하. 시작점을 바꿔 5묶음."""
    n = len(ids)
    out: list[list[str]] = []
    # 시작점: 풀 평균 유사도가 낮은(가장 외곽) 순서로 서로 다른 이미지
    mean_sim = sim.mean(axis=1)
    starts = list(np.lexsort((np.arange(n), mean_sim)))
    for s in range(sets):
        start = int(starts[(s * max(1, n // sets)) % n])
        chosen = [start]
        counts: dict[str, int] = {strata[start]: 1}
        min_sim = sim[start].copy()
        while len(chosen) < size:
            mask = np.ones(n, dtype=bool)
            mask[chosen] = False
            for st, c in counts.items():
                if c >= per_stratum:
                    mask &= np.array([x != st for x in strata])
            if not mask.any():
                break
            score = np.where(mask, min_sim, np.inf)
            nxt = int(np.lexsort((np.arange(n), score))[0])
            chosen.append(nxt)
            counts[strata[nxt]] = counts.get(strata[nxt], 0) + 1
            min_sim = np.maximum(min_sim, sim[nxt])
        out.append([ids[i] for i in chosen])
    return out
