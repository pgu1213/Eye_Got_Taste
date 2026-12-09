"""가상 사용자 시뮬레이터 격자 (구현 명세 W10).

python -m eval.simulator [릴리스 폴더] [--users 200] [--workers 3] [--quick] [--out 경로]

격자: 군집 임계값 백분위 3가지 x 슬롯 주기 3가지 x 핵 폭 3가지, 조합마다 가상 사용자 N명.
기준선(무작위, 유사도만 쓰는 단순 규칙)은 백분위마다 한 번 돈다. 같은 씨앗이면 같은 수치가 나온다.
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np

from engine.config import DEFAULT_CONFIG, EngineConfig
from engine.release import Release, load_release
from eval.simulator.core import cluster_quality, make_user, run_session
from eval.simulator.grid import CAP

PERCENTILES = (80.0, 85.0, 90.0)
LENGTH_SCALES = (0.25, 0.35, 0.5)
SLOT_CYCLES: dict[str, tuple[str, ...]] = {
    "default": tuple(DEFAULT_CONFIG.slot_cycle),
    "fit": ("fit", "fit", "info", "fit", "novel", "fit", "diverse", "fit"),
    "info": ("info", "fit", "info", "novel", "info", "diverse", "info", "fit"),
}

_REL: dict[str, Release] = {}


def _release(path: str) -> Release:
    if path not in _REL:
        _REL[path] = load_release(Path(path))
    return _REL[path]


def _config(p: float, cycle: str, ls: float) -> EngineConfig:
    return dataclasses.replace(
        DEFAULT_CONFIG, cluster_percentile=p, slot_cycle=SLOT_CYCLES[cycle], length_scale=ls
    )


def run_policy(
    path: str, policy: str, p: float, cycle: str, ls: float, users: int, seed: int
) -> dict[str, Any]:
    """한 조합(또는 기준선)에서 가상 사용자 N명을 돌린다."""
    release = _release(path)
    config = _config(p, cycle, ls)
    found, mixing, ari, finish, two40 = [], [], [], [], []
    t = time.time()
    for u in range(users):
        user = make_user(release, config, seed=seed * 100000 + u)
        if not user.regions:
            continue
        res = run_session(release, user, config, policy=policy, seed=u)  # type: ignore[arg-type]
        n = res.ratings_to_find_all or CAP
        found.append(n)
        if len(user.regions) == 2:
            two40.append(1.0 if n <= 40 else 0.0)
        if policy == "engine":
            q = cluster_quality(release, user, res.responses, config)
            mixing.append(q["mixing"])
            ari.append(q["ari"])
            if res.finish_recommended_at is not None:
                finish.append(res.finish_recommended_at)
    return {
        "policy": policy,
        "cluster_percentile": p,
        "slot_cycle": cycle,
        "length_scale": ls,
        "users": len(found),
        "ratings_to_find_all_median": float(np.median(found)) if found else None,
        "two_regions_found_within_40": float(np.mean(two40)) if two40 else None,
        "mixing_rate": float(np.mean(mixing)) if mixing else None,
        "ari_mean": float(np.mean(ari)) if ari else None,
        "finish_recommended_median": float(np.median(finish)) if finish else None,
        "seconds": round(time.time() - t, 1),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m eval.simulator")
    ap.add_argument("release", nargs="?", default="data/release/fixture")
    ap.add_argument("--users", type=int, default=200)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--quick", action="store_true", help="백분위를 기본값 하나로 줄인다 (시간이 모자랄 때)")
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    pcts = (DEFAULT_CONFIG.cluster_percentile,) if args.quick else PERCENTILES
    jobs: list[tuple[str, str, float, str, float, int, int]] = []
    for p in pcts:
        for pol in ("random", "similarity"):
            jobs.append((args.release, pol, p, "default", DEFAULT_CONFIG.length_scale, args.users, args.seed))
        for cycle in SLOT_CYCLES:
            for ls in LENGTH_SCALES:
                jobs.append((args.release, "engine", p, cycle, ls, args.users, args.seed))

    t0 = time.time()
    with ProcessPoolExecutor(max_workers=max(1, args.workers)) as ex:
        results = list(ex.map(run_policy, *zip(*jobs, strict=True)))

    base = {(r["cluster_percentile"], r["policy"]): r for r in results if r["policy"] != "engine"}
    rows = []
    for r in results:
        if r["policy"] != "engine":
            continue
        rnd = base[(r["cluster_percentile"], "random")]["ratings_to_find_all_median"]
        sim = base[(r["cluster_percentile"], "similarity")]["ratings_to_find_all_median"]
        mine = r["ratings_to_find_all_median"]
        r["gain_vs_random"] = round(1 - mine / rnd, 4) if rnd and mine is not None else None
        r["gain_vs_similarity"] = round(1 - mine / sim, 4) if sim and mine is not None else None
        r["passes"] = bool(
            r["gain_vs_random"] is not None
            and r["gain_vs_random"] >= 0.20
            and (r["mixing_rate"] or 0) <= 0.05
            and (r["two_regions_found_within_40"] or 0) >= 0.80
        )
        rows.append(r)
    rows.sort(key=lambda r: (not r["passes"], r["ratings_to_find_all_median"] or CAP, r["mixing_rate"] or 1))

    report = {
        "date": dt.date.today().isoformat(),
        "release": args.release,
        "users": args.users,
        "seed": args.seed,
        "grid": "quick" if args.quick else "full",
        "criteria": {
            "gain_vs_random": ">= 0.20",
            "mixing_rate": "<= 0.05",
            "two_regions_found_within_40": ">= 0.80",
        },
        "default": {
            "cluster_percentile": DEFAULT_CONFIG.cluster_percentile,
            "slot_cycle": "default",
            "length_scale": DEFAULT_CONFIG.length_scale,
        },
        "baselines": sorted(base.values(), key=lambda r: (r["cluster_percentile"], r["policy"])),
        "engine": rows,
        "best": rows[0] if rows else None,
        "seconds": round(time.time() - t0, 1),
    }
    out = Path(args.out or f"eval/reports/sim-{report['date']}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"격자 {len(rows)}개 조합, 사용자 {args.users}명, {report['seconds']}초 → {out}")
    print("백분위  주기     핵폭   찾기중앙  무작위대비  섞임   2영역40안  통과")
    for r in rows:
        print(
            f"{r['cluster_percentile']:>5.0f}  {r['slot_cycle']:<7}  {r['length_scale']:<5}  "
            f"{r['ratings_to_find_all_median']:>7}  {r['gain_vs_random']:>9}  "
            f"{(r['mixing_rate'] or 0):.3f}  {(r['two_regions_found_within_40'] or 0):.2f}  {r['passes']}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
