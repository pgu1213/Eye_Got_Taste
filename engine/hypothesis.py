"""특징 단위 선호 가설 (PRD v5.0: "평가는 이미지가 아니라 특징 단위로 쌓입니다").

이미지 선호 GP와 따로, 특징마다 선호 가중치의 사후분포를 둔다. 두 모델은 한 식으로 함께 푼다.

    f(x) = φ(x)ᵀ w + g(x),   w ~ N(0, Σ_w),   g ~ GP(0, s · k_style)

- φ(x): 지식베이스의 특징. 시각 속성(계측 M, 모델 합의 A), 인상(perception), 양식 개념(기관 기록 C),
  필요하면 분야(갈래). 속성은 백분위 − 0.5를 표준화하고 값이 없으면 0(모름)으로 둔다.
- g(x): 특징으로 설명되지 않는 이미지 고유의 끌림(스타일 공간 GP). 이것이 있어야 좋아한 이미지끼리
  비슷하다는 사실만으로 특징 가설이 확정되지 않는다.
- 관측: 평가(세션 평균을 뺀 값), 비교 a/b(고른 쪽 − 다른 쪽 = d), 잘 모르겠음(두 쪽 차이 = 0, 잡음 큼),
  둘 다 좋음/별로(두 이미지 점 관측). 모두 선형 가우스 관측이라 사후분포가 닫힌 식이다.
- 가설: 특징 k의 근거 z_k = 사후평균 / 사후표준편차. 부호가 극(높은 쪽/낮은 쪽)이다.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from engine.config import EngineConfig
from engine.preference import observations, pair_observations
from engine.release import Release
from engine.types import Response

GROUPS_DEFAULT: tuple[str, ...] = ("attribute", "perception", "style")


@dataclass(frozen=True)
class FeatureSpace:
    names: tuple[str, ...]
    groups: tuple[str, ...]
    phi: NDArray[np.float64]  # (참조 수, 특징 수)
    prior_var: NDArray[np.float64]  # (특징 수,)


@dataclass(frozen=True)
class HypothesisResult:
    mu: NDArray[np.float64]  # 모든 참조의 예상 선호
    names: tuple[str, ...]
    w_mean: NDArray[np.float64]
    w_sd: NDArray[np.float64]
    log_evidence: float

    @property
    def z(self) -> NDArray[np.float64]:
        return self.w_mean / np.maximum(self.w_sd, 1e-12)

    def ranked(self) -> list[tuple[str, str, float]]:
        """(특징, 극 high/low, 근거 z) 근거가 큰 순."""
        z = self.z
        order = np.argsort(-np.abs(z), kind="stable")
        return [(self.names[i], "high" if z[i] > 0 else "low", float(z[i])) for i in order]

    def confirmed(self, threshold: float) -> list[tuple[str, str, float]]:
        return [t for t in self.ranked() if abs(t[2]) >= threshold]


def feature_space(
    release: Release,
    groups: tuple[str, ...] = GROUPS_DEFAULT,
    *,
    exclude: tuple[str, ...] = (),
    tau_attr: float = 0.03,
    tau_style: float = 0.3,
    tau_domain: float = 0.3,
) -> FeatureSpace:
    key = f"fs:{','.join(groups)}:{','.join(exclude)}:{tau_attr}:{tau_style}:{tau_domain}"
    cache = release._cache  # noqa: SLF001
    if key in cache:
        return cache[key]  # type: ignore[no-any-return]
    cols: list[NDArray[np.float64]] = []
    names: list[str] = []
    kinds: list[str] = []
    prior: list[float] = []
    a = release.attributes.astype(np.float64) - 0.5
    for info in release.attribute_infos:
        if info.id in exclude:
            continue
        concept = release.concept(info.id)
        kind = concept.kind if concept is not None else "attribute"
        if kind not in groups:
            continue
        v = np.nan_to_num(a[:, info.column], nan=0.0)
        sd = float(v.std())
        if sd == 0:
            continue
        cols.append(v / sd)
        names.append(info.id)
        kinds.append(str(kind))
        prior.append(tau_attr)
    if "style" in groups:
        members: dict[str, list[int]] = {}
        for i, ref in enumerate(release.references):
            for c in ref.concepts:
                cid = str(c.get("id", ""))
                if cid.startswith("style.") and "century" not in cid:
                    members.setdefault(cid, []).append(i)
        for cid in sorted(members):
            if cid in exclude or len(members[cid]) < 5:
                continue
            v = np.zeros(len(release.references))
            v[members[cid]] = 1.0
            cols.append(v - v.mean())
            names.append(cid)
            kinds.append("style")
            prior.append(tau_style)
    if "domain" in groups:
        for st in sorted(set(release.strata.tolist())):
            v = (release.strata == st).astype(np.float64)
            cols.append(v - v.mean())
            names.append(f"domain.{st}")
            kinds.append("domain")
            prior.append(tau_domain)
    fs = FeatureSpace(
        names=tuple(names),
        groups=tuple(kinds),
        phi=np.stack(cols, axis=1) if cols else np.zeros((len(release.references), 0)),
        prior_var=np.array(prior, dtype=np.float64),
    )
    cache[key] = fs
    return fs


def observation_rows(
    release: Release,
    responses: list[Response],
    config: EngineConfig,
    *,
    use_pairs: bool = True,
    use_unsure: bool = True,
    unsure_noise: float = 0.5,
) -> tuple[NDArray[np.int64], NDArray[np.float64], NDArray[np.float64], NDArray[np.float64]]:
    """관측을 (관련 참조 U, 관측 행렬 H (관측 수 × |U|), 값 y, 잡음 분산)로."""
    rows, y = observations(release, responses, config)
    obs: list[tuple[dict[int, float], float, float]] = [
        ({int(r): 1.0}, float(v), config.noise_var) for r, v in zip(rows.tolist(), y.tolist(), strict=True)
    ]
    if use_pairs:
        diffs, points = pair_observations(release, responses, set(rows.tolist()), config)
        obs += [({a: 1.0, b: -1.0}, v, config.pair_noise) for a, b, v in diffs]
        obs += [({r: 1.0}, v, config.pair_noise) for r, v in points]
        if use_unsure:
            latest: dict[str, str] = {}
            for r in responses:
                if r.kind == "pair" and r.pair_id is not None and r.choice is not None:
                    latest[r.pair_id] = r.choice
            for pid, ch in sorted(latest.items()):
                p = release.pair_index.get(pid)
                if ch != "unsure" or p is None:
                    continue
                ra, rb = release.ref_index.get(p.a), release.ref_index.get(p.b)
                if ra is not None and rb is not None:
                    obs.append(({ra: 1.0, rb: -1.0}, 0.0, unsure_noise))
    u = sorted({r for o, _, _ in obs for r in o})
    col = {r: j for j, r in enumerate(u)}
    h = np.zeros((len(obs), len(u)))
    for i, (o, _, _) in enumerate(obs):
        for r, c in o.items():
            h[i, col[r]] = c
    return (
        np.array(u, dtype=np.int64),
        h,
        np.array([v for _, v, _ in obs], dtype=np.float64),
        np.array([n for _, _, n in obs], dtype=np.float64),
    )


def fit_hypotheses(
    release: Release,
    responses: list[Response],
    config: EngineConfig,
    space: FeatureSpace,
    *,
    image_var: float = 0.5,
    use_pairs: bool = True,
    use_unsure: bool = True,
    prior_mean: NDArray[np.float64] | None = None,
) -> HypothesisResult:
    """특징 가중치와 이미지 고유 항을 함께 푼 사후분포. image_var=0이면 특징 모델만."""
    p = space.phi.shape[1]
    n = len(release.references)
    m0 = np.zeros(p) if prior_mean is None else prior_mean
    u, h, y, noise = observation_rows(release, responses, config, use_pairs=use_pairs, use_unsure=use_unsure)
    sw = space.prior_var
    if len(y) == 0:
        mu = space.phi @ m0
        return HypothesisResult(mu, space.names, m0.copy(), np.sqrt(sw), 0.0)
    phi_u = space.phi[u]
    k_uu = phi_u @ (sw[:, None] * phi_u.T)
    if image_var > 0:
        k_uu = k_uu + image_var * release.base_kernel(config.length_scale)[np.ix_(u, u)]
    c = h @ k_uu @ h.T + np.diag(noise)
    resid = y - h @ (phi_u @ m0)
    chol = np.linalg.cholesky(c + 1e-9 * np.eye(len(y)))
    alpha = np.linalg.solve(chol.T, np.linalg.solve(chol, resid))
    g = h @ phi_u * sw[None, :]  # (관측 수, 특징 수) = H Φ_U Σ_w
    w_mean = m0 + g.T @ alpha
    v = np.linalg.solve(chol, g)
    w_var = np.maximum(sw - np.sum(v * v, axis=0), 1e-12)
    cross = space.phi @ (sw[:, None] * phi_u.T)
    if image_var > 0:
        cross = cross + image_var * release.base_kernel(config.length_scale)[:, u]
    mu = space.phi @ m0 + cross @ (h.T @ alpha)
    log_ev = float(-0.5 * resid @ alpha - np.sum(np.log(np.diag(chol))) - 0.5 * len(y) * np.log(2 * np.pi))
    del n
    return HypothesisResult(mu, space.names, w_mean, np.sqrt(w_var), log_ev)


def choose_hypothesis_pair(
    release: Release,
    responses: list[Response],
    config: EngineConfig,
    space: FeatureSpace,
    *,
    excluded: frozenset[str] = frozenset(),
    image_var: float = 0.5,
    top: int = 5,
) -> str | None:
    """가설 검증용 비교 쌍 (PRD 7쪽: 특징 하나만 다른 사례로 가설을 강화하거나 약화).

    근거가 가장 큰 가설 top개에 대해, 이 쌍의 답이 각 특징 가중치의 사후분산을 얼마나 줄이는지(비율)의 합이
    가장 큰 쌍을 고른다. 이미 보인 쌍, 제외 이미지가 든 쌍은 뺀다.
    """
    shown = {r.pair_id for r in responses if r.kind == "pair"}
    cands = [
        p
        for p in release.pairs
        if p.id not in shown
        and p.a not in excluded
        and p.b not in excluded
        and p.a in release.ref_index
        and p.b in release.ref_index
    ]
    if not cands:
        return None
    a_rows = np.array([release.ref_index[p.a] for p in cands])
    b_rows = np.array([release.ref_index[p.b] for p in cands])
    sw = space.prior_var
    d_phi = space.phi[a_rows] - space.phi[b_rows]  # (쌍, 특징)
    k0 = release.base_kernel(config.length_scale)
    cov_wd = sw[:, None] * d_phi.T  # 사전 Cov(w, d)
    var_d = np.einsum("jp,p,jp->j", d_phi, sw, d_phi)
    if image_var > 0:
        var_d = var_d + image_var * (k0[a_rows, a_rows] + k0[b_rows, b_rows] - 2 * k0[a_rows, b_rows])
    h_res = fit_hypotheses(release, responses, config, space, image_var=image_var)
    u, h, y, noise = observation_rows(release, responses, config)
    if len(y):
        phi_u = space.phi[u]
        k_uu = phi_u @ (sw[:, None] * phi_u.T)
        k_ud = phi_u @ (sw[:, None] * d_phi.T)
        if image_var > 0:
            k_uu = k_uu + image_var * k0[np.ix_(u, u)]
            k_ud = k_ud + image_var * (k0[np.ix_(u, a_rows)] - k0[np.ix_(u, b_rows)])
        c = h @ k_uu @ h.T + np.diag(noise)
        chol = np.linalg.cholesky(c + 1e-9 * np.eye(len(y)))
        q = np.linalg.solve(chol, h @ k_ud)  # L⁻¹ Cov(y, d)
        g = np.linalg.solve(chol, h @ phi_u * sw[None, :])  # L⁻¹ Cov(y, w)
        cov_wd = cov_wd - g.T @ q
        var_d = var_d - np.sum(q * q, axis=0)
    order = np.argsort(-np.abs(h_res.z), kind="stable")[:top]
    var_w = h_res.w_sd[order] ** 2
    gain = (cov_wd[order] ** 2) / ((np.maximum(var_d, 1e-9) + config.pair_noise)[None, :] * var_w[:, None])
    score = gain.sum(axis=0)
    j = int(np.argmax(score))
    return cands[j].id
