"""시뮬레이터 격자와 기준선 비교 (구현 명세 W10)."""

from __future__ import annotations

from typing import Any

import numpy as np

from engine.config import EngineConfig
from engine.release import Release
from eval.simulator.core import cluster_quality, make_user, run_session

CAP = 81  # 80개 안에 못 찾으면 81로 센다


def selection_gain(
    release: Release, config: EngineConfig, users: int = 200, seed: int = 0, n_regions: int | None = None
) -> dict[str, Any]:
    eng, rnd = [], []
    for u in range(users):
        user = make_user(release, config, seed=seed * 100000 + u, n_regions=n_regions)
        if not user.regions:
            continue
        a = run_session(release, user, config, policy="engine", seed=u, track_found=True)
        eng.append(a.ratings_to_find_all or CAP)
        user_r = make_user(release, config, seed=seed * 100000 + u, n_regions=n_regions)
        b = run_session(release, user_r, config, policy="random", seed=u, track_found=True)
        rnd.append(b.ratings_to_find_all or CAP)
    return {
        "users": len(eng),
        "engine_median": float(np.median(eng)),
        "random_median": float(np.median(rnd)),
        "gain": float(1 - np.median(eng) / np.median(rnd)) if np.median(rnd) else 0.0,
    }


def evaluate(release: Release, config: EngineConfig, users: int, seed: int) -> dict[str, Any]:
    found, mixing, ari, finish, two_found40 = [], [], [], [], []
    for u in range(users):
        user = make_user(release, config, seed=seed * 100000 + u)
        if not user.regions:
            continue
        res = run_session(release, user, config, policy="engine", seed=u)
        found.append(res.ratings_to_find_all or CAP)
        q = cluster_quality(release, user, res.responses, config)
        mixing.append(q["mixing"])
        ari.append(q["ari"])
        if res.finish_recommended_at is not None:
            finish.append(res.finish_recommended_at)
        if len(user.regions) == 2:
            two_found40.append(1.0 if (res.ratings_to_find_all or CAP) <= 40 else 0.0)
    return {
        "users": len(found),
        "ratings_to_find_all_median": float(np.median(found)) if found else None,
        "mixing_rate": float(np.mean(mixing)) if mixing else None,
        "ari_mean": float(np.mean(ari)) if ari else None,
        "finish_recommended_median": float(np.median(finish)) if finish else None,
        "two_regions_found_within_40": float(np.mean(two_found40)) if two_found40 else None,
    }
