"""특징 단위 선호 가설 (engine/hypothesis.py)."""

from __future__ import annotations

import numpy as np

from engine.config import EngineConfig
from engine.hypothesis import feature_space, fit_hypotheses, observation_rows
from engine.release import Release
from engine.types import Response

CFG = EngineConfig()


def _ratings(release: Release, values: dict[int, int]) -> list[Response]:
    return [
        Response(id=f"r{i}", kind="rating", reference_id=release.references[row].id, rating=v, slot="fit")
        for i, (row, v) in enumerate(values.items())
    ]


def test_planted_feature_ranks_first(fixture_release: Release) -> None:
    space = feature_space(fixture_release, ("attribute",))
    assert space.phi.shape[0] == len(fixture_release.references)
    k = 0
    z = space.phi[:, k]
    rows = list(range(min(30, len(z))))
    vals = {r: int(np.clip(np.round(1.5 * z[r]), -2, 2)) for r in rows}
    h = fit_hypotheses(fixture_release, _ratings(fixture_release, vals), CFG, space, image_var=0.0)
    name, pole, score = h.ranked()[0]
    assert name == space.names[k] and pole == "high" and score > 0
    assert h.mu.shape == (len(fixture_release.references),)


def test_no_data_gives_prior(fixture_release: Release) -> None:
    space = feature_space(fixture_release)
    h = fit_hypotheses(fixture_release, [], CFG, space)
    assert np.allclose(h.w_mean, 0) and np.allclose(h.w_sd, np.sqrt(space.prior_var))


def test_unsure_pair_becomes_zero_difference(fixture_release: Release) -> None:
    if not fixture_release.pairs:
        return
    p = fixture_release.pairs[0]
    resp = [Response(id="p1", kind="pair", pair_id=p.id, choice="unsure", slot="pair")]
    u, h, y, noise = observation_rows(fixture_release, resp, CFG)
    assert h.shape == (1, 2) and sorted(h[0].tolist()) == [-1.0, 1.0] and y[0] == 0.0
    u2, h2, y2, _ = observation_rows(fixture_release, resp, CFG, use_unsure=False)
    assert len(y2) == 0


def test_hypothesis_pair_targets_open_question(fixture_release: Release) -> None:
    from engine.hypothesis import choose_hypothesis_pair

    if not fixture_release.pairs:
        return
    space = feature_space(fixture_release, ("attribute",))
    z = space.phi[:, 0]
    vals = {r: int(np.clip(np.round(1.5 * z[r]), -2, 2)) for r in range(min(20, len(z)))}
    resp = _ratings(fixture_release, vals)
    pid = choose_hypothesis_pair(fixture_release, resp, CFG, space)
    assert pid is not None and pid in fixture_release.pair_index
    shown = resp + [Response(id="p", kind="pair", pair_id=pid, choice="a", slot="pair")]
    pid2 = choose_hypothesis_pair(fixture_release, shown, CFG, space)
    assert pid2 != pid
    excluded = frozenset({fixture_release.pair_index[pid].a})
    pid3 = choose_hypothesis_pair(fixture_release, resp, CFG, space, excluded=excluded)
    assert pid3 is None or fixture_release.pair_index[pid3].a not in excluded


def test_ontology_tools(fixture_release: Release) -> None:
    from engine.hypothesis import linked_space, ontology_links, ontology_pairs, propagate_claims

    space = feature_space(fixture_release)
    links = ontology_links(fixture_release, space)
    linked = linked_space(fixture_release, space)
    cov = linked.cov()
    assert np.allclose(cov, cov.T) and np.linalg.eigvalsh(cov).min() > 0
    h = fit_hypotheses(fixture_release, [], CFG, linked)
    assert h.mu.shape == (len(fixture_release.references),)
    for i, j, sign in links[:1]:
        claims = [(space.names[i], "high", 2.0)]
        prop = propagate_claims(fixture_release, space, claims)
        assert (space.names[j], "high" if sign > 0 else "low") in {(n, p) for n, p, _ in prop}
    pairs = ontology_pairs(fixture_release, space, h)
    for p in pairs:
        assert p.a in fixture_release.ref_index and p.b in fixture_release.ref_index and p.a != p.b


def test_fit_contexts_matches_single_and_separates_opposite_tastes(fixture_release: Release) -> None:
    from engine.hypothesis import ContextObs, fit_contexts
    from engine.preference import observations

    space = feature_space(fixture_release, ("attribute",))
    j = 0
    col = space.phi[:, j]
    rows = list(range(min(30, len(col))))
    vals = {r: int(np.clip(np.round(1.5 * col[r]), -2, 2)) for r in rows}
    responses = _ratings(fixture_release, vals)
    single = fit_hypotheses(fixture_release, responses, CFG, space, use_pairs=False)
    rr, yy = observations(fixture_release, responses, CFG)
    obs = [ContextObs({int(r): 1.0}, float(y), CFG.noise_var, 0) for r, y in zip(rr, yy, strict=True)]
    one = fit_contexts(fixture_release, space, obs, 1, CFG)
    assert np.allclose(one.w_mean[0], single.w_mean)
    assert np.allclose(one.w_sd[0], single.w_sd)
    assert np.allclose(one.mu[0], single.mu)
    # 맥락 0은 높은 쪽, 맥락 1은 낮은 쪽을 좋아함: 따로 풀면 부호가 반대, 하나로 풀면 상쇄
    obs2 = [ContextObs({r: 1.0}, float(col[r]), 0.1, 0) for r in rows] + [
        ContextObs({r: 1.0}, float(-col[r]), 0.1, 1) for r in rows
    ]
    two = fit_contexts(fixture_release, space, obs2, 2, CFG, shared=0.0)
    assert two.z[0, j] > 0 > two.z[1, j]
    merged = fit_contexts(fixture_release, space, [ContextObs(o.coef, o.y, o.noise, 0) for o in obs2], 1, CFG)
    assert abs(merged.z[0, j]) < min(abs(two.z[0, j]), abs(two.z[1, j]))


def test_residual_kernel_and_ard(fixture_release: Release) -> None:
    from engine.hypothesis import fit_hypotheses_ard, residual_kernel

    space = feature_space(fixture_release, ("attribute",))
    k = residual_kernel(fixture_release, space, CFG, 1.0)
    # 특징 열공간 방향은 핵에서 빠진다
    assert np.allclose(space.phi.T @ k @ space.phi, 0.0, atol=1e-6)
    z = space.phi[:, 0]
    rows = list(range(min(30, len(z))))
    vals = {r: int(np.clip(np.round(1.5 * z[r]), -2, 2)) for r in rows}
    h = fit_hypotheses_ard(fixture_release, _ratings(fixture_release, vals), CFG, space, iters=5)
    assert h.ranked()[0][0] == space.names[0]


def test_laplace_gauss_matches_closed_form(fixture_release: Release) -> None:
    from engine.hypothesis import fit_hypotheses_laplace

    space = feature_space(fixture_release, ("attribute",))
    z = space.phi[:, 0]
    rows = list(range(min(20, len(z))))
    vals = {r: int(np.clip(np.round(1.5 * z[r]), -2, 2)) for r in rows}
    resp = _ratings(fixture_release, vals)
    a = fit_hypotheses(fixture_release, resp, CFG, space)
    b = fit_hypotheses_laplace(fixture_release, resp, CFG, space, pair_model="gauss", unsure="zero")
    assert np.allclose(a.w_mean, b.w_mean, atol=1e-5)
    assert np.allclose(a.w_sd, b.w_sd, atol=1e-5)
