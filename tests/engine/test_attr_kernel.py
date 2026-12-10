"""세션 데이터로 속성 항을 고르는 선호 모델 (engine/preference.py)."""

from __future__ import annotations

import dataclasses

import numpy as np

from engine import preference
from engine.config import EngineConfig
from engine.types import Response
from tests.conftest import make_big_release

CFG = EngineConfig()


def _ratings(release, rows, values):  # type: ignore[no-untyped-def]
    return [
        Response(id=f"r{i}", kind="rating", reference_id=release.references[r].id, rating=int(v))
        for i, (r, v) in enumerate(zip(rows, values, strict=True))
    ]


def test_attribute_taste_turns_attribute_kernel_on() -> None:
    rel, _lab = make_big_release()
    rng = np.random.default_rng(1)
    rows = rng.choice(len(rel.references), size=40, replace=False)
    a0 = rel.attributes[rows, 0]
    values = np.where(a0 > 0.6, 2, np.where(a0 < 0.4, -2, 0))
    gp = preference.fit(rel, _ratings(rel, rows, values), CFG)
    assert gp.attribute_kernel != ""
    unseen = np.setdiff1d(np.arange(len(rel.references)), rows)
    top = unseen[np.argsort(-gp.mu[unseen])[:50]]
    assert rel.attributes[top, 0].mean() > 0.6


def test_style_taste_keeps_attribute_kernel_off() -> None:
    rel, lab = make_big_release()
    rng = np.random.default_rng(2)
    rows = rng.choice(len(rel.references), size=40, replace=False)
    values = np.where(np.isin(lab[rows], [0, 1]), 2, -1)
    gp = preference.fit(rel, _ratings(rel, rows, values), CFG)
    assert gp.attribute_kernel == ""


def test_attribute_kernel_can_be_disabled_and_needs_enough_ratings() -> None:
    rel, _lab = make_big_release()
    rows = np.arange(40)
    values = np.where(rel.attributes[rows, 0] > 0.5, 2, -2)
    off = dataclasses.replace(CFG, attr_kernels=())
    assert preference.fit(rel, _ratings(rel, rows, values), off).attribute_kernel == ""
    few = preference.fit(rel, _ratings(rel, rows[:5], values[:5]), CFG)
    assert few.attribute_kernel == ""
