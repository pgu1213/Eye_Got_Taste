"""선호 모델: 가우시안 과정 회귀 (구현 명세 9장).

k(a,b) = exp(−(1 − cos(a,b)) / ℓ) + γ · Σ_k m_k (A_ak − 0.5)(A_bk − 0.5) + k_attr(a,b)
m_k = min(1, c_k / 3). c_k는 속성 k를 이유로 고르거나 비교 쌍에서 답한 횟수.

k_attr는 세션마다 데이터로 고르는 속성 항이다. 취향이 양식 이웃이 아니라 색·밀도 같은
속성으로 정해지는 사람을 위해서다. 평가가 attr_select_min_ratings개 이상이면 후보
(없음, 계측 속성 내적 × 가중치, 계측 속성 거리의 가우스 핵) 가운데 하나 빼고 맞히기(LOO)
제곱 오차가 가장 작은 것을 고른다. 속성 항을 켜려면 없음보다 attr_select_margin 넘게 작아야 한다.
주변 가능도로 고르면 핵의 분산이 커지는 만큼 벌점을 받아 늘 '없음'이 골라져서 쓰지 않는다.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

from engine.config import EngineConfig
from engine.release import Release
from engine.types import GPResult, Response


def reason_counts(
    release: Release, responses: list[Response]
) -> tuple[NDArray[np.float64], dict[str, dict[str, int]]]:
    """속성별 언급 횟수 c_k와, 속성·방향별 횟수."""
    c = np.zeros(len(release.attribute_infos))
    by_pole: dict[str, dict[str, int]] = {}
    col = release.attribute_column
    for r in responses:
        mentions: list[tuple[str, str]] = []
        if r.kind == "rating":
            mentions = list(r.reasons)
        elif r.kind == "pair" and r.pair_id and r.choice in ("a", "b"):
            p = release.pair_index.get(r.pair_id)
            if p is not None and p.attribute in col:
                j = col[p.attribute]
                ra, rb = release.ref_index.get(p.a), release.ref_index.get(p.b)
                if ra is not None and rb is not None:
                    va, vb = float(release.attributes[ra, j]), float(release.attributes[rb, j])
                    chosen, other = (va, vb) if r.choice == "a" else (vb, va)
                    mentions = [(p.attribute, "high" if chosen >= other else "low")]
        for attr, pole in mentions:
            if attr in col:
                c[col[attr]] += 1
                by_pole.setdefault(attr, {}).setdefault(pole, 0)
                by_pole[attr][pole] += 1
    return c, by_pole


def _normal_scores(r: NDArray[np.float64]) -> NDArray[np.float64]:
    """평가의 순서만 남긴 정규 점수. 같은 평가끼리는 같은 값(중간 순위)."""
    from scipy.special import ndtri  # type: ignore[import-untyped]
    from scipy.stats import rankdata  # type: ignore[import-untyped]

    n = len(r)
    return np.asarray(ndtri((rankdata(r) - 0.5) / n), dtype=np.float64)


def transform_ratings(r: NDArray[np.float64], config: EngineConfig) -> NDArray[np.float64]:
    """평가(−2~+2)를 회귀 목표 y로 바꾼다.

    raw: y = 평가/2 (사람마다 척도 쓰는 버릇을 그대로 믿음)
    center: 세션 평균을 빼고(적을 때는 0 쪽으로 당김) 2로 나눔. 후하게 주는 사람의 +1을 보통으로 봄
    rank: 세션 안 순서만 남긴 정규 점수 × rating_rank_scale. 가운데만 쓰는 사람과 끝까지 쓰는 사람이 같아짐
    """
    if config.rating_transform == "raw" or len(r) == 0:
        return r / 2.0
    n = len(r)
    if config.rating_transform == "center":
        shrink = n / (n + config.rating_prior_n)
        return (r - shrink * float(r.mean())) / 2.0
    if config.rating_transform == "rank":
        if np.all(r == r[0]):
            return np.zeros(n)
        z = _normal_scores(r) * config.rating_rank_scale
        shrink = n / (n + config.rating_prior_n)
        return shrink * z + (1.0 - shrink) * r / 2.0
    raise ValueError(config.rating_transform)


def observations(
    release: Release, responses: list[Response], config: EngineConfig | None = None
) -> tuple[NDArray[np.int64], NDArray[np.float64]]:
    """평가 응답의 (행 번호, y). 같은 참조가 여러 번이면 마지막 값. y는 transform_ratings로 만든다."""
    latest: dict[int, float] = {}
    for r in responses:
        if r.kind == "rating" and r.reference_id is not None and r.rating is not None:
            row = release.ref_index.get(r.reference_id)
            if row is not None:
                latest[row] = float(r.rating)
    rows = np.array(sorted(latest), dtype=np.int64)
    raw = np.array([latest[i] for i in rows.tolist()], dtype=np.float64)
    if config is None:
        return rows, raw / 2.0
    return rows, transform_ratings(raw, config)


def kernel(release: Release, config: EngineConfig, m: NDArray[np.float64]) -> NDArray[np.float64]:
    k0 = release.base_kernel(config.length_scale)
    if not np.any(m > 0):
        return k0
    ac = release.centered_attributes()
    active = m > 0
    a = ac[:, active] * np.sqrt(m[active])[None, :]
    return k0 + config.attr_gamma * (a @ a.T)


def _attr_kernel(release: Release, name: str, rows: NDArray[np.int64] | None = None) -> NDArray[np.float64]:
    """후보 이름 'lin:가중치' 또는 'rbf:폭'의 속성 핵. rows가 있으면 그 부분만."""
    kind, val = name.split(":")
    v = float(val)
    if kind == "lin":
        g = release.attribute_gram()
        return v * (g if rows is None else g[np.ix_(rows, rows)])
    if kind == "rbf":
        d2 = release.attribute_sqdist()
        d2 = d2 if rows is None else d2[np.ix_(rows, rows)]
        return np.exp(-d2 / (2.0 * v * v))
    raise ValueError(name)


def _loo_mse(k_oo: NDArray[np.float64], y: NDArray[np.float64], noise: float) -> float:
    """가우시안 과정 회귀의 하나 빼고 맞히기 제곱 오차 (닫힌 식)."""
    ki = np.linalg.inv(k_oo + noise * np.eye(len(y)))
    resid = (ki @ y) / np.diag(ki)
    return float(np.mean(resid * resid))


def choose_attribute_kernel(
    release: Release,
    config: EngineConfig,
    m: NDArray[np.float64],
    rows: NDArray[np.int64],
    y: NDArray[np.float64],
) -> str:
    """세션 데이터로 속성 항을 고른다. 빈 문자열이면 속성 항 없음."""
    if not config.attr_kernels or len(rows) < config.attr_select_min_ratings or not release.measured_columns():
        return ""
    k_oo = release.base_kernel(config.length_scale)[np.ix_(rows, rows)]
    if np.any(m > 0):
        a = release.centered_attributes()[rows][:, m > 0] * np.sqrt(m[m > 0])[None, :]
        k_oo = k_oo + config.attr_gamma * (a @ a.T)
    best_name, best = "", _loo_mse(k_oo, y, config.noise_var) - config.attr_select_margin
    for name in config.attr_kernels:
        val = _loo_mse(k_oo + _attr_kernel(release, name, rows), y, config.noise_var)
        if val < best:
            best_name, best = name, val
    return best_name


def pair_observations(
    release: Release, responses: list[Response], rated: set[int], config: EngineConfig
) -> tuple[list[tuple[int, int, float]], list[tuple[int, float]]]:
    """비교 응답을 관측으로 바꾼다.

    a·b를 고르면 '고른 쪽 − 다른 쪽 = pair_diff'인 차이 관측 (a행, b행, 값).
    둘 다 좋음/둘 다 별로는 두 이미지에 ±pair_point 점 관측 (행, 값). 이미 평가한 이미지는 평가가 이긴다.
    잘 모르겠음은 버린다. 같은 쌍을 여러 번 답하면 마지막 답.
    """
    latest: dict[str, str] = {}
    for r in responses:
        if r.kind == "pair" and r.pair_id is not None and r.choice is not None:
            latest[r.pair_id] = r.choice
    diffs: list[tuple[int, int, float]] = []
    points: dict[int, float] = {}
    for pid in sorted(latest):
        p = release.pair_index.get(pid)
        if p is None:
            continue
        ra, rb = release.ref_index.get(p.a), release.ref_index.get(p.b)
        if ra is None or rb is None:
            continue
        ch = latest[pid]
        if ch == "a":
            diffs.append((ra, rb, config.pair_diff))
        elif ch == "b":
            diffs.append((rb, ra, config.pair_diff))
        elif ch in ("both", "neither"):
            val = config.pair_point if ch == "both" else -config.pair_point
            for row in (ra, rb):
                if row not in rated:
                    points[row] = val
    return diffs, sorted(points.items())


def fit(release: Release, responses: list[Response], config: EngineConfig) -> GPResult:
    c, _ = reason_counts(release, responses)
    m = np.minimum(1.0, c / config.reason_saturation)
    rows, y = observations(release, responses, config)
    chosen = choose_attribute_kernel(release, config, m, rows, y)
    k = kernel(release, config, m)
    if chosen:
        k = k + _attr_kernel(release, chosen)
    diffs: list[tuple[int, int, float]] = []
    points: list[tuple[int, float]] = []
    if config.pair_observations:
        diffs, points = pair_observations(release, responses, set(rows.tolist()), config)
    # 관측 = 평가 점(rows) + 비교에서 온 점(points) + 비교에서 온 차이(diffs)
    p_rows = np.array([r for r, _ in points], dtype=np.int64)
    obs_y = np.concatenate([y, np.array([v for _, v in points]), np.array([v for _, _, v in diffs])])
    noise = np.concatenate(
        [
            np.full(len(rows), config.noise_var),
            np.full(len(points), config.pair_noise),
            np.full(len(diffs), config.pair_noise),
        ]
    )
    if len(obs_y) == 0:
        cov = k
        mu = np.zeros(k.shape[0])
    else:
        cols = [k[:, rows], k[:, p_rows]]
        if diffs:
            da = np.array([a for a, _, _ in diffs], dtype=np.int64)
            db = np.array([b for _, b, _ in diffs], dtype=np.int64)
            cols.append(k[:, da] - k[:, db])
        kxo = np.concatenate(cols, axis=1)
        koo_rows = [kxo[rows], kxo[p_rows]]
        if diffs:
            koo_rows.append(kxo[da] - kxo[db])
        koo = np.concatenate(koo_rows, axis=0) + np.diag(noise)
        chol = np.linalg.cholesky(koo)
        alpha = np.linalg.solve(chol.T, np.linalg.solve(chol, obs_y))
        mu = kxo @ alpha
        v = np.linalg.solve(chol, kxo.T)
        cov = k - v.T @ v
    var = np.clip(np.diag(cov).copy(), 0.0, None)
    info = np.einsum("ij,ij->i", cov, cov) / (var + config.noise_var)
    return GPResult(
        mu=mu,
        var=var,
        info_gain=info,
        total_var=float(var.sum()),
        attribute_weights=m,
        observed_rows=rows,
        attribute_kernel=chosen,
    )
