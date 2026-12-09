"""가이드 검사 공용: 견본 릴리스에서 가상 프로필 만들기."""

from __future__ import annotations

from typing import Any

import numpy as np

from engine.config import DEFAULT_CONFIG
from engine.release import Release
from engine.session import build_snapshot
from engine.types import Response, SessionContext


def virtual_snapshot(release: Release, seed: int, n: int = 70) -> dict[str, Any]:
    """임의의 두 중심 근처를 좋아하고 한 중심 근처를 싫어하는 가상 사용자의 스냅숏."""
    rng = np.random.default_rng(seed)
    style = np.asarray(release.style, dtype=np.float64)
    centers = rng.choice(len(release.references), size=3, replace=False)
    s_like = np.maximum(style @ style[centers[0]], style @ style[centers[1]])
    s_hate = style @ style[centers[2]]
    order = rng.permutation(len(release.references))[:n]
    hi, lo = np.quantile(s_like, 0.75), np.quantile(s_hate, 0.85)
    resps = []
    for i, row in enumerate(order):
        rid = release.references[int(row)].id
        if s_like[row] >= hi:
            rating = 2 if rng.random() < 0.7 else 1
        elif s_hate[row] >= lo:
            rating = -2
        else:
            rating = int(rng.choice([-1, 0, 0, 1]))
        resps.append(
            Response(
                id=f"r{seed}-{i}",
                kind="rating",
                reference_id=rid,
                rating=rating,
                pair_id=None,
                choice=None,
                reasons=(),
                slot="seed",
            )
        )
    ctx = SessionContext(
        session_id=f"virtual-{seed}",
        seed_set=0,
        entry_path="new",
        focus_reference_ids=(),
        excluded_reference_ids=frozenset(),
    )
    return build_snapshot(release, resps, DEFAULT_CONFIG, ctx)
