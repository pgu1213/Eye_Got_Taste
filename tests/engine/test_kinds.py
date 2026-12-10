"""여러 종류의 가상 사용자와 정확도 지표 (eval/simulator/kinds.py)."""

from __future__ import annotations

import numpy as np

from engine.config import EngineConfig
from engine.release import Release
from eval.simulator.core import run_session
from eval.simulator.kinds import KINDS, accuracy, auc, liked_mask, make_kind, prefix

CFG = EngineConfig()


def test_auc_basics() -> None:
    pos = np.array([True, True, False, False])
    assert auc(np.array([4.0, 3.0, 2.0, 1.0]), pos) == 1.0
    assert auc(np.array([1.0, 2.0, 3.0, 4.0]), pos) == 0.0
    assert np.isnan(auc(np.array([1.0, 2.0]), np.array([True, True])))


def test_every_kind_has_a_truth(fixture_release: Release) -> None:
    for kind in KINDS:
        made = [make_kind(fixture_release, CFG, kind, seed=s) for s in range(6)]
        assert any(u.regions and liked_mask(fixture_release, u).any() for u in made), kind


def test_scale_habits_change_ratings(fixture_release: Release) -> None:
    generous = make_kind(fixture_release, CFG, "scale", seed=2)
    central = make_kind(fixture_release, CFG, "scale", seed=3)
    assert generous.shift == 1.0 and central.squeeze == 0.5


def test_accuracy_is_deterministic(fixture_release: Release) -> None:
    u1 = make_kind(fixture_release, CFG, "attribute", seed=4)
    u2 = make_kind(fixture_release, CFG, "attribute", seed=4)
    if not u1.regions:
        return
    r1 = run_session(fixture_release, u1, CFG, max_ratings=15, seed=4, track_found=False)
    r2 = run_session(fixture_release, u2, CFG, max_ratings=15, seed=4, track_found=False)
    a1 = accuracy(fixture_release, u1, prefix(r1.responses, 15), CFG)
    a2 = accuracy(fixture_release, u2, prefix(r2.responses, 15), CFG)
    assert a1 == a2
    assert 0.0 <= a1["p20"] <= 1.0


def test_prefix_counts_ratings(fixture_release: Release) -> None:
    u = make_kind(fixture_release, CFG, "region", seed=1)
    res = run_session(fixture_release, u, CFG, max_ratings=20, seed=1, track_found=False)
    p = prefix(res.responses, 10)
    assert sum(1 for r in p if r.kind == "rating") == 10


def test_extra_kinds_and_fair_holdout(fixture_release: Release) -> None:
    from eval.simulator.fair import holdout_rows, score_metrics, user_value
    from eval.simulator.kinds import EXTRA_KINDS

    hold = holdout_rows(fixture_release)
    seeds = {rid for s in fixture_release.seeds for rid in s}
    assert len(hold) > 0
    assert not any(fixture_release.references[i].id in seeds for i in hold.tolist())
    for kind in EXTRA_KINDS:
        made = [make_kind(fixture_release, CFG, kind, seed=s) for s in range(8)]
        assert any(u.regions for u in made), kind
    u = make_kind(fixture_release, CFG, "region", seed=1)
    exclude = tuple(fixture_release.references[i].id for i in hold.tolist())
    res = run_session(fixture_release, u, CFG, max_ratings=15, seed=1, track_found=False, exclude=exclude)
    shown = {r.reference_id for r in res.responses if r.reference_id}
    assert not shown & set(exclude)
    truth = liked_mask(fixture_release, u)
    m = score_metrics(np.zeros(len(truth)), truth, user_value(fixture_release, u), hold)
    assert set(m) == {"auc", "ap", "rho", "p10"}
