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
from engine.types import Pair, Response

GROUPS_DEFAULT: tuple[str, ...] = ("attribute", "perception", "style")


@dataclass(frozen=True)
class FeatureSpace:
    names: tuple[str, ...]
    groups: tuple[str, ...]
    phi: NDArray[np.float64]  # (참조 수, 특징 수)
    prior_var: NDArray[np.float64]  # (특징 수,)
    prior_cov: NDArray[np.float64] | None = None  # 있으면 대각 대신 이 공분산 (온톨로지 연결)

    def cov(self) -> NDArray[np.float64]:
        return self.prior_cov if self.prior_cov is not None else np.diag(self.prior_var)


@dataclass(frozen=True)
class HypothesisResult:
    mu: NDArray[np.float64]  # 모든 참조의 예상 선호
    names: tuple[str, ...]
    w_mean: NDArray[np.float64]
    w_sd: NDArray[np.float64]
    log_evidence: float
    loo_mse: float = float("nan")  # 관측 하나씩 빼고 맞히기 평균제곱오차 (닫힌 식)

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
    image_kernel: NDArray[np.float64] | None = None,
) -> HypothesisResult:
    """특징 가중치와 이미지 고유 항을 함께 푼 사후분포. image_var=0이면 특징 모델만.

    image_kernel을 주면 이미지 고유 항의 핵으로 스타일 핵 대신 쓴다 (실험 I: 특징 방향을 뺀 핵).
    """
    p = space.phi.shape[1]
    n = len(release.references)
    m0 = np.zeros(p) if prior_mean is None else prior_mean
    u, h, y, noise = observation_rows(release, responses, config, use_pairs=use_pairs, use_unsure=use_unsure)
    sc = space.cov()
    if len(y) == 0:
        mu = space.phi @ m0
        return HypothesisResult(mu, space.names, m0.copy(), np.sqrt(np.diag(sc)), 0.0)
    phi_u = space.phi[u]
    k_uu = phi_u @ sc @ phi_u.T
    k_img = release.base_kernel(config.length_scale) if image_kernel is None else image_kernel
    if image_var > 0:
        k_uu = k_uu + image_var * k_img[np.ix_(u, u)]
    c = h @ k_uu @ h.T + np.diag(noise)
    resid = y - h @ (phi_u @ m0)
    chol = np.linalg.cholesky(c + 1e-9 * np.eye(len(y)))
    alpha = np.linalg.solve(chol.T, np.linalg.solve(chol, resid))
    g = h @ phi_u @ sc  # (관측 수, 특징 수) = H Φ_U Σ_w
    w_mean = m0 + g.T @ alpha
    v = np.linalg.solve(chol, g)
    w_var = np.maximum(np.diag(sc) - np.sum(v * v, axis=0), 1e-12)
    cross = space.phi @ sc @ phi_u.T
    if image_var > 0:
        cross = cross + image_var * k_img[:, u]
    mu = space.phi @ m0 + cross @ (h.T @ alpha)
    log_ev = float(-0.5 * resid @ alpha - np.sum(np.log(np.diag(chol))) - 0.5 * len(y) * np.log(2 * np.pi))
    linv = np.linalg.solve(chol, np.eye(len(y)))
    cinv_diag = np.sum(linv * linv, axis=0)
    loo = float(np.mean((alpha / cinv_diag) ** 2))
    del n
    return HypothesisResult(mu, space.names, w_mean, np.sqrt(w_var), log_ev, loo)


def choose_hypothesis_pair(
    release: Release,
    responses: list[Response],
    config: EngineConfig,
    space: FeatureSpace,
    *,
    excluded: frozenset[str] = frozenset(),
    image_var: float = 0.5,
    top: int = 5,
    extra: tuple[Pair, ...] = (),
) -> str | None:
    """가설 검증용 비교 쌍 (PRD 7쪽: 특징 하나만 다른 사례로 가설을 강화하거나 약화).

    근거가 가장 큰 가설 top개에 대해, 이 쌍의 답이 각 특징 가중치의 사후분산을 얼마나 줄이는지(비율)의 합이
    가장 큰 쌍을 고른다. 이미 보인 쌍, 제외 이미지가 든 쌍은 뺀다.
    """
    shown = {r.pair_id for r in responses if r.kind == "pair"}
    cands = [
        p
        for p in tuple(release.pairs) + tuple(extra)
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
    sc = space.cov()
    d_phi = space.phi[a_rows] - space.phi[b_rows]  # (쌍, 특징)
    k0 = release.base_kernel(config.length_scale)
    cov_wd = sc @ d_phi.T  # 사전 Cov(w, d)
    var_d = np.sum((d_phi @ sc) * d_phi, axis=1)
    if image_var > 0:
        var_d = var_d + image_var * (k0[a_rows, a_rows] + k0[b_rows, b_rows] - 2 * k0[a_rows, b_rows])
    h_res = fit_hypotheses(release, responses, config, space, image_var=image_var)
    u, h, y, noise = observation_rows(release, responses, config)
    if len(y):
        phi_u = space.phi[u]
        k_uu = phi_u @ sc @ phi_u.T
        k_ud = phi_u @ sc @ d_phi.T
        if image_var > 0:
            k_uu = k_uu + image_var * k0[np.ix_(u, u)]
            k_ud = k_ud + image_var * (k0[np.ix_(u, a_rows)] - k0[np.ix_(u, b_rows)])
        c = h @ k_uu @ h.T + np.diag(noise)
        chol = np.linalg.cholesky(c + 1e-9 * np.eye(len(y)))
        q = np.linalg.solve(chol, h @ k_ud)  # L⁻¹ Cov(y, d)
        g = np.linalg.solve(chol, h @ phi_u @ sc)  # L⁻¹ Cov(y, w)
        cov_wd = cov_wd - g.T @ q
        var_d = var_d - np.sum(q * q, axis=0)
    order = np.argsort(-np.abs(h_res.z), kind="stable")[:top]
    var_w = h_res.w_sd[order] ** 2
    gain = (cov_wd[order] ** 2) / ((np.maximum(var_d, 1e-9) + config.pair_noise)[None, :] * var_w[:, None])
    score = gain.sum(axis=0)
    j = int(np.argmax(score))
    return cands[j].id


# ---- 온톨로지 ------------------------------------------------------------------------
def ontology_links(release: Release, space: FeatureSpace) -> list[tuple[int, int, float]]:
    """양식 → 속성 TYPICALLY_HAS 관계 (양식 열, 속성 열, 부호). 둘 다 특징 공간에 있을 때만."""
    col = {n: i for i, n in enumerate(space.names)}
    out = []
    for r in release.relations:
        if r.type != "TYPICALLY_HAS" or r.source not in col or r.target not in col:
            continue
        sign = 1.0 if (r.params or {}).get("pole") == "high" else -1.0
        out.append((col[r.source], col[r.target], sign))
    return out


def linked_space(release: Release, space: FeatureSpace, rho: float = 0.5) -> FeatureSpace:
    """온톨로지 관계를 사전 상관으로만 넣은 공간: 양식 가중치와 그 양식의 전형 속성 가중치가 같은 부호일
    가능성을 사전에 둔다. 데이터가 반대면 뒤집힌다(자동 전파가 아니다)."""
    cov = np.diag(space.prior_var).copy()
    for i, j, sign in ontology_links(release, space):
        c = rho * sign * np.sqrt(space.prior_var[i] * space.prior_var[j])
        cov[i, j] = cov[j, i] = c
    # 양의 정부호 보정
    vals, vecs = np.linalg.eigh(cov)
    if vals.min() < 1e-9:
        cov = vecs @ np.diag(np.maximum(vals, 1e-9)) @ vecs.T
    return FeatureSpace(space.names, space.groups, space.phi, space.prior_var, cov)


def propagate_claims(
    release: Release, space: FeatureSpace, claims: list[tuple[str, str, float]]
) -> list[tuple[str, str, float]]:
    """금지된 지름길을 재현한다: 확정한 양식이 있으면 그 양식의 전형 속성도 이유로 확정한다."""
    out = list(claims)
    have = {(n, p) for n, p, _ in claims}
    for i, j, sign in ontology_links(release, space):
        for n, pole, z in claims:
            if n == space.names[i]:
                prop_pole = pole if sign > 0 else ("low" if pole == "high" else "high")
                key = (space.names[j], prop_pole)
                if key not in have:
                    have.add(key)
                    out.append((key[0], key[1], z))
    return out


def ontology_pairs(
    release: Release,
    space: FeatureSpace,
    result: HypothesisResult,
    *,
    excluded: frozenset[str] = frozenset(),
    top_styles: int = 3,
    per_link: int = 12,
) -> tuple[Pair, ...]:
    """온톨로지로 만든 판별 쌍 (PRD: 종이가 좋은 걸까, 겹쳐진 구조가 좋은 걸까?).

    근거가 큰 양식 s마다
    - 양식 대 속성: s에 속하지만 전형 속성 a가 반대쪽인 이미지 vs s가 아니지만 a가 전형 쪽인 이미지
    - 양식 그 자체: s에 속한 이미지 vs 생김새가 가장 가까운 s 밖의 이미지
    를 스타일 공간에서 가까운 순으로 만든다.
    """
    ok = release.displayable.copy()
    for rid in excluded:
        r = release.ref_index.get(rid)
        if r is not None:
            ok[r] = False
    cos = release.cosine()
    z = result.z
    styles = [i for i, g in enumerate(space.groups) if g == "style"]
    styles.sort(key=lambda i: -abs(z[i]))
    links = ontology_links(release, space)
    out: list[Pair] = []
    for si in styles[:top_styles]:
        member = (space.phi[:, si] > 0) & ok
        outside = (space.phi[:, si] <= 0) & ok
        if not member.any() or not outside.any():
            continue
        mi, oi = np.nonzero(member)[0], np.nonzero(outside)[0]
        sub = cos[np.ix_(mi, oi)]
        best = np.argsort(-sub, axis=None)[: per_link * 4]
        used: set[int] = set()
        n = 0
        for flat in best:
            a, b = mi[flat // len(oi)], oi[flat % len(oi)]
            if a in used:
                continue
            used.add(int(a))
            out.append(
                Pair(
                    f"onto:{space.names[si]}:{a}:{b}",
                    release.references[a].id,
                    release.references[b].id,
                    space.names[si],
                    1.0,
                    float(1 - sub.flat[flat]),
                    "onto",
                )
            )
            n += 1
            if n >= per_link:
                break
        for s_i, a_j, sign in links:
            if s_i != si:
                continue
            v = space.phi[:, a_j] * sign  # 전형 쪽이 양수
            m_rows = mi[v[mi] < 0]  # 양식 안, 속성은 반대쪽
            o_rows = oi[v[oi] > 0.5]  # 양식 밖, 속성은 전형 쪽
            if len(m_rows) == 0 or len(o_rows) == 0:
                continue
            sub2 = cos[np.ix_(m_rows, o_rows)]
            for flat in np.argsort(-sub2, axis=None)[:per_link]:
                a, b = m_rows[flat // len(o_rows)], o_rows[flat % len(o_rows)]
                out.append(
                    Pair(
                        f"onto:{space.names[si]}|{space.names[a_j]}:{a}:{b}",
                        release.references[a].id,
                        release.references[b].id,
                        space.names[a_j],
                        1.0,
                        float(1 - sub2.flat[flat]),
                        "onto",
                    )
                )
    return tuple(out)


# ---- 취향(맥락)별 특징 가설 ------------------------------------------------------------
@dataclass(frozen=True)
class ContextObs:
    """맥락(취향 군집) c에서 본 선형 관측: Σ coef[r]·f_c(r) = y + 잡음."""

    coef: dict[int, float]
    y: float
    noise: float
    ctx: int


@dataclass(frozen=True)
class ContextResult:
    names: tuple[str, ...]
    w_mean: NDArray[np.float64]  # (맥락 수, 특징 수): w0 + δ_c
    w_sd: NDArray[np.float64]
    mu: NDArray[np.float64]  # (맥락 수, 참조 수): 맥락별 예상 선호

    @property
    def z(self) -> NDArray[np.float64]:
        return self.w_mean / np.maximum(self.w_sd, 1e-12)

    def ranked(self, c: int) -> list[tuple[str, str, float]]:
        z = self.z[c]
        order = np.argsort(-np.abs(z), kind="stable")
        return [(self.names[i], "high" if z[i] > 0 else "low", float(z[i])) for i in order]


def fit_contexts(
    release: Release,
    space: FeatureSpace,
    obs: list[ContextObs],
    n_ctx: int,
    config: EngineConfig,
    *,
    shared: float = 0.0,
    image_var: float = 0.5,
) -> ContextResult:
    """취향마다 따로 선 특징 가설.

        f_c(x) = φ(x)ᵀ(w0 + δ_c) + g_c(x),  Var w0 = shared·Σ_w,  Var δ_c = (1 − shared)·Σ_w

    shared=0이면 맥락마다 완전히 독립, n_ctx=1이면 fit_hypotheses와 같다. 맥락마다 사전분산의 합이 Σ_w라서
    공유 비율만 바꾼 비교가 된다. 이미지 고유 항 g_c도 맥락마다 따로 둔다.
    """
    sc = space.cov()
    p = space.phi.shape[1]
    n = len(release.references)
    if not obs:
        z = np.zeros((n_ctx, p))
        return ContextResult(space.names, z, np.tile(np.sqrt(np.diag(sc)), (n_ctx, 1)), np.zeros((n_ctx, n)))
    items = sorted({(r, o.ctx) for o in obs for r in o.coef})
    col = {v: j for j, v in enumerate(items)}
    h = np.zeros((len(obs), len(items)))
    for i, o in enumerate(obs):
        for r, cf in o.coef.items():
            h[i, col[(r, o.ctx)]] = cf
    ir = np.array([r for r, _ in items], dtype=np.int64)
    ic = np.array([c for _, c in items], dtype=np.int64)
    same = (ic[:, None] == ic[None, :]).astype(np.float64)
    phi_v = space.phi[ir]
    lin = phi_v @ sc @ phi_v.T
    k0 = release.base_kernel(config.length_scale) if image_var > 0 else None
    k_vv = shared * lin + same * ((1.0 - shared) * lin)
    if k0 is not None:
        k_vv = k_vv + same * image_var * k0[np.ix_(ir, ir)]
    y = np.array([o.y for o in obs])
    c_mat = h @ k_vv @ h.T + np.diag([o.noise for o in obs])
    chol = np.linalg.cholesky(c_mat + 1e-9 * np.eye(len(y)))
    alpha = np.linalg.solve(chol.T, np.linalg.solve(chol, y))
    beta = h.T @ alpha  # 항목별 가중
    w_mean = np.zeros((n_ctx, p))
    w_sd = np.zeros((n_ctx, p))
    mu = np.zeros((n_ctx, n))
    cross_lin = space.phi @ sc @ phi_v.T  # (참조, 항목)
    for c in range(n_ctx):
        in_c = (ic == c).astype(np.float64)
        scale = shared + (1.0 - shared) * in_c  # 항목별 Cov(w_c, f(v)) 배율
        cov_wv = sc @ phi_v.T * scale[None, :]  # (특징, 항목)
        g = h @ cov_wv.T  # (관측, 특징)
        w_mean[c] = g.T @ alpha
        v = np.linalg.solve(chol, g)
        w_sd[c] = np.sqrt(np.maximum(np.diag(sc) - np.sum(v * v, axis=0), 1e-12))
        cross = cross_lin * scale[None, :]
        if k0 is not None:
            cross = cross + image_var * k0[:, ir] * in_c[None, :]
        mu[c] = cross @ beta
    return ContextResult(space.names, w_mean, w_sd, mu)


def residual_kernel(
    release: Release, space: FeatureSpace, config: EngineConfig, strength: float = 1.0
) -> NDArray[np.float64]:
    """이미지 고유 항의 핵에서 특징 방향을 뺀다: (I − λP) K (I − λP), P = 풀 위에서 특징 열공간으로의 사영.

    λ=1이면 이미지 고유 항이 특징의 선형 결합으로 설명되는 변화를 더는 가져가지 못한다 (풀 기준 직교 GP).
    """
    key = f"reskern:{','.join(space.names)}:{strength}:{config.length_scale}"
    cache = release._cache  # noqa: SLF001
    if key in cache:
        return cache[key]  # type: ignore[no-any-return]
    phi = space.phi
    gram = phi.T @ phi + 1e-6 * np.eye(phi.shape[1])
    proj = phi @ np.linalg.solve(gram, phi.T)
    m = np.eye(len(phi)) - strength * proj
    k = m @ release.base_kernel(config.length_scale) @ m.T
    k = 0.5 * (k + k.T)
    cache[key] = k
    return k


def fit_hypotheses_ard(
    release: Release,
    responses: list[Response],
    config: EngineConfig,
    space: FeatureSpace,
    *,
    groups: bool = False,
    iters: int = 15,
    image_var: float = 0.5,
    image_kernel: NDArray[np.float64] | None = None,
) -> HypothesisResult:
    """특징마다(또는 묶음마다) 사전분산을 EM으로 다시 정하는 자동 관련도 결정(ARD). 쓸모없는 특징은 0으로 줄어든다.

    말굽(horseshoe)·스파이크-슬랩처럼 '대부분 0, 몇 개만 큼'을 가정하는 축소 사전의 닫힌 식 근사다.
    """
    tau = space.prior_var.copy()
    lo, hi = 1e-4 * tau, 10.0 * tau
    res = fit_hypotheses(release, responses, config, space, image_var=image_var, image_kernel=image_kernel)
    for _ in range(iters):
        e2 = res.w_mean**2 + res.w_sd**2
        if groups:
            for g in set(space.groups):
                idx = [i for i, gg in enumerate(space.groups) if gg == g]
                e2[idx] = float(np.mean(e2[idx]))
        tau = np.clip(e2, lo, hi)
        sp = FeatureSpace(space.names, space.groups, space.phi, tau)
        res = fit_hypotheses(release, responses, config, sp, image_var=image_var, image_kernel=image_kernel)
    return res


# ---- 응답 해석: 동률·기권을 다루는 비교 가능도 (라플라스 근사) ------------------------------
def _norm_cdf(x: NDArray[np.float64]) -> NDArray[np.float64]:
    from scipy.special import ndtr

    return np.asarray(ndtr(x), dtype=np.float64)


def _norm_pdf(x: NDArray[np.float64]) -> NDArray[np.float64]:
    return np.exp(-0.5 * x * x) / np.sqrt(2 * np.pi)


def fit_hypotheses_laplace(
    release: Release,
    responses: list[Response],
    config: EngineConfig,
    space: FeatureSpace,
    *,
    pair_model: str = "probit",
    unsure: str = "tie",
    delta: float = 0.25,
    sigma: float = 0.5,
    mix: float = 0.5,
    image_var: float = 0.5,
    iters: int = 30,
) -> HypothesisResult:
    """비교 답을 순서형 프로빗(동률 구간이 있는 Davidson형)으로 읽는 특징 가설. 라플라스 근사.

    d = f(a) − f(b). P(a) = Φ((d−δ)/σ), P(b) = Φ((−d−δ)/σ), P(동률) = 나머지.
    - unsure="tie": 잘 모르겠음 = 동률 구간
    - unsure="mix": mix 확률로 동률, 나머지는 정보 없음 (기권)
    - unsure="drop": 버림
    - pair_model="gauss": 지금 방식(고른 쪽 − 다른 쪽 = pair_diff, 모르겠음 = 0)과 같은 가우스 가능도 (검증용)
    평가와 둘 다 좋음/별로는 지금과 같은 가우스 관측이다.
    """
    from engine.preference import observations, pair_observations

    rows, yr = observations(release, responses, config)
    rated = set(rows.tolist())
    _, points = pair_observations(release, responses, rated, config)
    latest: dict[str, str] = {}
    for r in responses:
        if r.kind == "pair" and r.pair_id is not None and r.choice is not None:
            latest[r.pair_id] = r.choice
    pairs: list[tuple[int, int, str]] = []
    for pid, ch in sorted(latest.items()):
        p = release.pair_index.get(pid)
        if p is None or ch not in ("a", "b", "unsure"):
            continue
        ra, rb = release.ref_index.get(p.a), release.ref_index.get(p.b)
        if ra is None or rb is None:
            continue
        if ch == "unsure" and unsure == "drop":
            continue
        pairs.append((ra, rb, ch))
    gauss = [(int(r), float(v), config.noise_var) for r, v in zip(rows.tolist(), yr.tolist(), strict=True)]
    gauss += [(r, v, config.pair_noise) for r, v in points]
    u = sorted({r for r, _, _ in gauss} | {a for a, _, _ in pairs} | {b for _, b, _ in pairs})
    sc = space.cov()
    p = space.phi.shape[1]
    if not u:
        return HypothesisResult(
            np.zeros(len(release.references)), space.names, np.zeros(p), np.sqrt(np.diag(sc)), 0.0
        )
    col = {r: j for j, r in enumerate(u)}
    ua = np.array(u, dtype=np.int64)
    k0 = release.base_kernel(config.length_scale)
    phi_u = space.phi[ua]
    k = phi_u @ sc @ phi_u.T + image_var * k0[np.ix_(ua, ua)] + 1e-6 * np.eye(len(u))
    kinv = np.linalg.inv(k)
    n = len(u)
    gi = np.array([col[r] for r, _, _ in gauss], dtype=np.int64)
    gy = np.array([v for _, v, _ in gauss])
    gn = np.array([s for _, _, s in gauss])
    pa = np.array([col[a] for a, _, _ in pairs], dtype=np.int64)
    pb = np.array([col[b] for _, b, _ in pairs], dtype=np.int64)
    pc = [c for _, _, c in pairs]

    def grad_hess(f: NDArray[np.float64]) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
        g = np.zeros(n)
        w = np.zeros((n, n))
        np.add.at(g, gi, (gy - f[gi]) / gn)
        np.add.at(w, (gi, gi), 1.0 / gn)
        if len(pairs):
            d = f[pa] - f[pb]
            dl = np.zeros(len(pairs))  # d log p / d d
            dd = np.zeros(len(pairs))  # −d² log p / d d² (0 이상으로 자름)
            for i, c in enumerate(pc):
                if pair_model == "gauss":
                    target = 0.0 if c == "unsure" else (config.pair_diff if c == "a" else -config.pair_diff)
                    s2 = 0.5 if c == "unsure" else config.pair_noise
                    dl[i] = (target - d[i]) / s2
                    dd[i] = 1.0 / s2
                    continue
                if c in ("a", "b"):
                    sgn = 1.0 if c == "a" else -1.0
                    t = (sgn * d[i] - delta) / sigma
                    lam = _norm_pdf(np.array([t]))[0] / max(_norm_cdf(np.array([t]))[0], 1e-12)
                    dl[i] = sgn * lam / sigma
                    dd[i] = lam * (t + lam) / sigma**2
                else:
                    hi, lo = (delta - d[i]) / sigma, (-delta - d[i]) / sigma
                    pt = max(float(_norm_cdf(np.array([hi]))[0] - _norm_cdf(np.array([lo]))[0]), 1e-12)
                    ph, pl = float(_norm_pdf(np.array([hi]))[0]), float(_norm_pdf(np.array([lo]))[0])
                    dpt = -(ph - pl) / sigma  # d P(tie) / d d
                    d2pt = -(hi * ph - lo * pl) / sigma**2  # d² P(tie) / d d²
                    if unsure == "mix":
                        lik = mix * pt + (1 - mix) * (1.0 / 3.0)
                        dpt, d2pt = mix * dpt, mix * d2pt
                    else:
                        lik = pt
                    dl[i] = dpt / lik
                    dd[i] = max(0.0, -(d2pt / lik - (dpt / lik) ** 2))
            np.add.at(g, pa, dl)
            np.add.at(g, pb, -dl)
            np.add.at(w, (pa, pa), dd)
            np.add.at(w, (pb, pb), dd)
            np.add.at(w, (pa, pb), -dd)
            np.add.at(w, (pb, pa), -dd)
        return g, w

    f = np.zeros(n)
    for _ in range(iters):
        g, w = grad_hess(f)
        a_mat = kinv + w
        step = np.linalg.solve(a_mat, g - kinv @ f)
        f = f + step
        if float(np.max(np.abs(step))) < 1e-6:
            break
    _, w = grad_hess(f)
    a_inv = np.linalg.inv(kinv + w)
    alpha = kinv @ f
    cwf = sc @ phi_u.T  # Cov(w, f_U)
    w_mean = cwf @ alpha
    m = cwf @ kinv
    w_cov_diag = np.diag(sc) - np.sum(m * cwf, axis=1) + np.sum((m @ a_inv) * m, axis=1)
    cross = space.phi @ sc @ phi_u.T + image_var * k0[:, ua]
    mu = cross @ alpha
    return HypothesisResult(mu, space.names, w_mean, np.sqrt(np.maximum(w_cov_diag, 1e-12)), 0.0)
