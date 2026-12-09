"""선호 모델: 가우시안 과정 회귀 (구현 명세 9장).

k(a,b) = exp(−(1 − cos(a,b)) / ℓ) + γ · Σ_k m_k (A_ak − 0.5)(A_bk − 0.5)
m_k = min(1, c_k / 3). c_k는 속성 k를 이유로 고르거나 비교 쌍에서 답한 횟수.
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


def observations(
    release: Release, responses: list[Response]
) -> tuple[NDArray[np.int64], NDArray[np.float64]]:
    """평가 응답의 (행 번호, y = 평가/2). 같은 참조가 여러 번이면 마지막 값."""
    latest: dict[int, float] = {}
    for r in responses:
        if r.kind == "rating" and r.reference_id is not None and r.rating is not None:
            row = release.ref_index.get(r.reference_id)
            if row is not None:
                latest[row] = r.rating / 2.0
    rows = np.array(sorted(latest), dtype=np.int64)
    y = np.array([latest[i] for i in rows.tolist()], dtype=np.float64)
    return rows, y


def kernel(release: Release, config: EngineConfig, m: NDArray[np.float64]) -> NDArray[np.float64]:
    k0 = release.base_kernel(config.length_scale)
    if not np.any(m > 0):
        return k0
    ac = release.centered_attributes()
    active = m > 0
    a = ac[:, active] * np.sqrt(m[active])[None, :]
    return k0 + config.attr_gamma * (a @ a.T)


def fit(release: Release, responses: list[Response], config: EngineConfig) -> GPResult:
    c, _ = reason_counts(release, responses)
    m = np.minimum(1.0, c / config.reason_saturation)
    k = kernel(release, config, m)
    rows, y = observations(release, responses)
    if len(rows) == 0:
        cov = k
        mu = np.zeros(k.shape[0])
    else:
        koo = k[np.ix_(rows, rows)] + config.noise_var * np.eye(len(rows))
        chol = np.linalg.cholesky(koo)
        alpha = np.linalg.solve(chol.T, np.linalg.solve(chol, y))
        kxo = k[:, rows]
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
    )
