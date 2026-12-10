"""사람마다 다른 척도 습관 보정 (engine/preference.transform_ratings, engine/session.like_thresholds)."""

from __future__ import annotations

import dataclasses

import numpy as np

from engine.config import EngineConfig
from engine.preference import transform_ratings
from engine.session import like_thresholds

CFG = EngineConfig()


def _ratings(values: list[int]) -> dict[int, tuple[int, str]]:
    return {i: (v, f"r{i}") for i, v in enumerate(values)}


def test_center_treats_generous_neutral_as_neutral() -> None:
    cfg = dataclasses.replace(CFG, rating_transform="center")
    normal = np.array([0.0] * 20 + [2.0] * 5 + [-2.0] * 5)
    generous = normal + 1.0
    generous[generous > 2] = 2.0
    y_n, y_g = transform_ratings(normal, cfg), transform_ratings(generous, cfg)
    assert abs(float(y_g[:20].mean())) < 0.15  # 후한 사람의 +1이 보통(0 근처)으로
    assert float(y_g[20:25].mean()) > 0.2 and float(y_n[20:25].mean()) > 0.2


def test_rank_ignores_scale_width() -> None:
    cfg = dataclasses.replace(CFG, rating_transform="rank", rating_prior_n=0.0)
    wide = np.array([0.0] * 10 + [2.0] * 5 + [-2.0] * 5)
    narrow = wide / 2.0
    assert np.allclose(transform_ratings(wide, cfg), transform_ratings(narrow, cfg))


def test_raw_is_half_rating() -> None:
    cfg = dataclasses.replace(CFG, rating_transform="raw")
    assert np.allclose(transform_ratings(np.array([2.0, -1.0]), cfg), [1.0, -0.5])


def test_relative_like_rule() -> None:
    cfg = dataclasses.replace(CFG, like_rule="relative")
    assert like_thresholds(_ratings([1] * 8 + [2] * 3 + [0]), cfg) == (2, -1)  # 후한 사람
    assert like_thresholds(_ratings([-1] * 8 + [1] * 3 + [0]), cfg) == (1, -2)  # 박한 사람
    assert like_thresholds(_ratings([0] * 8 + [2] * 3 + [-1]), cfg) == (1, -1)
    assert like_thresholds(_ratings([1] * 5), cfg) == (1, -1)  # 평가가 적으면 고정
    fixed = dataclasses.replace(CFG, like_rule="fixed")
    assert like_thresholds(_ratings([1] * 12), fixed) == (1, -1)
