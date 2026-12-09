"""속성 백분위, 모델 합의, 속성 방향 (구현 명세 W4의 1~3단계)."""

from __future__ import annotations

from typing import Any

import numpy as np
from numpy.typing import NDArray
from scipy.stats import rankdata
from sklearn.linear_model import Ridge
from sklearn.model_selection import KFold, cross_val_score

AGREE_HIGH = 0.7
AGREE_LOW = 0.3
AGREE_MIN_SPEARMAN = 0.5


def percentile_column(x: NDArray[np.float64]) -> NDArray[np.float64]:
    """풀 안 백분위 (순위 − 0.5) / n. NaN은 그대로 둔다."""
    out = np.full(x.shape, np.nan)
    ok = ~np.isnan(x)
    n = int(ok.sum())
    if n == 0:
        return out
    out[ok] = (rankdata(x[ok], method="average") - 0.5) / n
    return out


def percentiles(raw: NDArray[np.float64]) -> NDArray[np.float64]:
    return np.stack([percentile_column(raw[:, j]) for j in range(raw.shape[1])], axis=1)


def spearman(a: NDArray[np.float64], b: NDArray[np.float64]) -> float:
    """순위 상관. 동순위는 평균 순위."""
    ra, rb = rankdata(a), rankdata(b)
    if np.std(ra) == 0 or np.std(rb) == 0:
        return 0.0
    return float(np.corrcoef(ra, rb)[0, 1])


def agreement(p1: NDArray[np.float64], p2: NDArray[np.float64]) -> tuple[NDArray[np.float64], float]:
    """두 모델이 모두 상위 30%이거나 모두 하위 30%인 이미지에만 값을 준다. (값, 순위 상관)."""
    ok = ~np.isnan(p1) & ~np.isnan(p2)
    rho = spearman(p1[ok], p2[ok]) if ok.sum() >= 3 else 0.0
    both_hi = ok & (p1 >= AGREE_HIGH) & (p2 >= AGREE_HIGH)
    both_lo = ok & (p1 <= AGREE_LOW) & (p2 <= AGREE_LOW)
    out = np.full(p1.shape, np.nan)
    keep = both_hi | both_lo
    out[keep] = (p1[keep] + p2[keep]) / 2.0
    return out, rho


def attribute_directions(
    style: NDArray[np.float64], attrs: NDArray[np.float64], seed: int = 0
) -> tuple[NDArray[np.float64], list[float | None]]:
    """스타일 48차원에서 속성 백분위를 맞히는 릿지 회귀의 가중치(단위 길이)와 5겹 교차검증 R²."""
    k = attrs.shape[1]
    dirs = np.zeros((k, style.shape[1]))
    r2s: list[float | None] = []
    for j in range(k):
        ok = ~np.isnan(attrs[:, j])
        if ok.sum() < 10:
            r2s.append(None)
            continue
        x, y = style[ok], attrs[ok, j]
        model = Ridge(alpha=1.0).fit(x, y)
        w = model.coef_
        nrm = np.linalg.norm(w)
        dirs[j] = w / nrm if nrm > 0 else w
        folds = int(min(5, ok.sum() // 2))
        cv = KFold(n_splits=folds, shuffle=True, random_state=seed)
        r2s.append(float(np.mean(cross_val_score(Ridge(alpha=1.0), x, y, cv=cv, scoring="r2"))))
    return dirs, r2s


def effect_size(group: NDArray[np.float64], pool: NDArray[np.float64]) -> float:
    """코헨의 d: (집단 평균 − 풀 평균) / 풀 표준편차."""
    g = group[~np.isnan(group)]
    p = pool[~np.isnan(pool)]
    if len(g) == 0 or len(p) < 2:
        return 0.0
    sd = float(p.std(ddof=1))
    return 0.0 if sd == 0 else float((g.mean() - p.mean()) / sd)


def neighbour_test(
    sim: NDArray[np.float64], values: NDArray[np.float64], k: int = 10, perms: int = 500, seed: int = 0
) -> dict[str, Any]:
    """스타일 공간에서 가까운 10장의 속성 차이가 무작위보다 작은지 (순열 검정)."""
    s = sim.copy()
    np.fill_diagonal(s, -np.inf)
    nn = np.argsort(-s, axis=1, kind="stable")[:, :k]

    def stat(v: NDArray[np.float64]) -> float:
        return float(np.nanmean(np.abs(v[:, None] - v[nn])))

    obs = stat(values)
    rng = np.random.default_rng(seed)
    null = np.array([stat(rng.permutation(values)) for _ in range(perms)])
    p = float((np.sum(null <= obs) + 1) / (perms + 1))
    return {"observed": obs, "random_mean": float(null.mean()), "p": p}
