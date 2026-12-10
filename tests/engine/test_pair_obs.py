"""비교 응답을 선호 모델 관측으로 넣기 (engine/preference.pair_observations)."""

from __future__ import annotations

import dataclasses

import numpy as np

from engine import preference
from engine.config import EngineConfig
from engine.release import Release
from engine.types import Response

CFG = EngineConfig()


def _pair_responses(release: Release, choice: str, n: int = 3) -> list[Response]:
    return [
        Response(id=f"p{i}", kind="pair", pair_id=p.id, choice=choice)  # type: ignore[arg-type]
        for i, p in enumerate(release.pairs[:n])
    ]


def test_choice_moves_chosen_side_up(fixture_release: Release) -> None:
    p = fixture_release.pairs[0]
    ra, rb = fixture_release.ref_index[p.a], fixture_release.ref_index[p.b]
    gp = preference.fit(fixture_release, _pair_responses(fixture_release, "a", 1), CFG)
    assert gp.mu[ra] > gp.mu[rb]
    gp_b = preference.fit(fixture_release, _pair_responses(fixture_release, "b", 1), CFG)
    assert gp_b.mu[rb] > gp_b.mu[ra]


def test_both_and_neither_become_points(fixture_release: Release) -> None:
    p = fixture_release.pairs[0]
    ra = fixture_release.ref_index[p.a]
    up = preference.fit(fixture_release, _pair_responses(fixture_release, "both", 1), CFG)
    down = preference.fit(fixture_release, _pair_responses(fixture_release, "neither", 1), CFG)
    assert up.mu[ra] > 0 > down.mu[ra]


def test_unsure_and_switch_off_change_nothing(fixture_release: Release) -> None:
    empty = preference.fit(fixture_release, [], CFG)
    unsure = preference.fit(fixture_release, _pair_responses(fixture_release, "unsure"), CFG)
    assert np.allclose(empty.mu, unsure.mu)
    off = dataclasses.replace(CFG, pair_observations=False)
    chose = preference.fit(fixture_release, _pair_responses(fixture_release, "a"), off)
    assert np.allclose(empty.mu, chose.mu)


def test_rating_wins_over_pair_point(fixture_release: Release) -> None:
    p = fixture_release.pairs[0]
    ra = fixture_release.ref_index[p.a]
    resp = [Response(id="r0", kind="rating", reference_id=p.a, rating=-2)] + _pair_responses(
        fixture_release, "both", 1
    )
    diffs, points = preference.pair_observations(fixture_release, resp, {ra}, CFG)
    assert ra not in [r for r, _ in points]
