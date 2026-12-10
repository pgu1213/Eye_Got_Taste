"""여러 종류의 가상 사용자로 엔진의 판단 정확도를 잰다.

기본 가상 사용자(core.make_user)는 엔진이 군집을 자르는 유사도와 임계값으로 취향 영역을 정한다.
그래서 그 사용자만으로 재면 엔진이 스스로와 맞는지를 재게 된다. 여기서는 다섯 종류를 함께 쓴다.

- region: 기존 사용자. 유사도 공간의 이웃이 취향 영역
- attribute: 계측 속성 두 개의 극단(상·하위 30%)이 겹치는 이미지가 취향 영역 (1~2개)
- graded: 속성 세 개와 양식 유사도를 섞은 속마음 점수로 평가. 상위 15%가 '좋아하는 것'
- scale: region 사용자인데 척도 습관이 다름 (후하게 +1, 또는 가운데로 절반)
- fickle: region 사용자인데 평가 잡음이 두 배 (표준편차 1.0)

지표는 평가 30개 시점에서 잰다.
- mixing: 3장 이상 묶음 중 주된 영역 밖 이미지(영역 밖 좋아요 포함)가 10% 넘는 묶음 비율
- AUC: 아직 안 본 이미지에서 엔진 예상 점수가 좋아하는 이미지를 앞에 세우는 정도 (0.5 = 찍기)
- p20: 엔진이 가장 높게 본 안 본 이미지 20장 중 실제로 좋아하는 비율
- hits: 지금까지 보여 준 이미지 중 좋아하는 이미지 수 (사용자가 느끼는 만족)

python -m eval.simulator.kinds [릴리스 폴더] [--users 30] [--ratings 30] [--workers 4] [--out 경로]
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
from numpy.typing import NDArray

from engine.config import DEFAULT_CONFIG, EngineConfig
from engine.release import Release, load_release
from engine.select import seen_rows
from engine.session import analyze
from engine.types import Response
from eval.simulator.core import VirtualUser, found_regions, make_user, run_session

KINDS: tuple[str, ...] = ("region", "attribute", "graded", "scale", "fickle")
# 검토 문서(2026-12-10)의 가설을 시험하려고 더한 사용자: 기관 양식, 분야별 반대 취향, 적정점, 거부 조건, 공통 취향
EXTRA_KINDS: tuple[str, ...] = ("label", "conditional", "ideal", "veto", "shared")
POLICIES: tuple[str, ...] = ("engine", "similarity", "random")
TOP_SHARE = 0.15  # graded 사용자의 '좋아하는 것' 비율


def _measured(release: Release) -> list[int]:
    return [i for i, a in enumerate(release.attribute_infos) if a.tier == "M"]


def _extreme(release: Release, col: int, high: bool, q: float = 0.3) -> NDArray[np.bool_]:
    v = release.attributes[:, col].astype(np.float64)
    ok = ~np.isnan(v)
    if not ok.any():
        return np.zeros(len(v), dtype=bool)
    lo, hi = np.quantile(v[ok], [q, 1 - q])
    out = (v >= hi) if high else (v <= lo)
    return out & ok


def attribute_user(release: Release, seed: int, noise: float = 0.5, skip: float = 0.05) -> VirtualUser:
    rng = np.random.default_rng(seed)
    measured = _measured(release)
    k = int(rng.integers(1, 3))
    regions: list[set[int]] = []
    used: set[int] = set()
    tries = 0
    min_size = max(4, int(0.015 * len(release.references)))
    while len(regions) < k and tries < 500 and len(measured) >= 2:
        tries += 1
        a, b = (int(x) for x in rng.choice(measured, 2, replace=False))
        m = _extreme(release, a, bool(rng.integers(2))) & _extreme(release, b, bool(rng.integers(2)))
        m &= release.displayable
        region = set(np.nonzero(m)[0].tolist())
        if len(region) < min_size or any(region & r for r in regions):
            continue
        regions.append(region)
        used |= {a, b}
    free = [c for c in measured if c not in used]
    nd = int(rng.integers(0, 3))
    dislikes = [int(x) for x in rng.choice(free, size=min(nd, len(free)), replace=False)] if free else []
    return VirtualUser(
        centers=[], regions=regions, dislike_attrs=dislikes, noise=noise, skip_prob=skip, seed=seed
    )


def _z(v: NDArray[np.float64]) -> NDArray[np.float64]:
    v = np.nan_to_num(v, nan=float(np.nanmean(v)) if np.isfinite(np.nanmean(v)) else 0.0)
    sd = float(v.std())
    return (v - v.mean()) / sd if sd > 0 else v * 0.0


def graded_user(release: Release, seed: int, noise: float = 0.5, skip: float = 0.05) -> VirtualUser:
    rng = np.random.default_rng(seed)
    measured = _measured(release)
    n = len(release.references)
    u = np.zeros(n)
    for c in rng.choice(measured, size=min(3, len(measured)), replace=False):
        u += (
            float(rng.choice([-1.0, 1.0]))
            * float(rng.uniform(0.5, 1.0))
            * _z(release.attributes[:, int(c)].astype(np.float64))
        )
    center = int(rng.integers(n))
    u += 0.7 * _z(release.sim64()[center].astype(np.float64))
    u = _z(u)
    utility = np.clip(u, -2.0, 2.0)
    cut = np.quantile(utility[release.displayable], 1 - TOP_SHARE)
    top = set(np.nonzero((utility >= cut) & release.displayable)[0].tolist())
    return VirtualUser(
        centers=[center],
        regions=[top],
        dislike_attrs=[],
        noise=noise,
        skip_prob=skip,
        seed=seed,
        utility=utility,
    )


def label_user(release: Release, seed: int, noise: float = 0.5, skip: float = 0.05) -> VirtualUser:
    """기관 기록의 양식 개념(세기 표기는 뺌) 2~3개에 속한 이미지를 좋아하는 사용자.

    취향이 엔진의 임베딩이나 속성이 아니라 사람이 붙인 양식 분류로 정해진다.
    """
    rng = np.random.default_rng(seed)
    by: dict[str, set[int]] = {}
    for i, ref in enumerate(release.references):
        if not release.displayable[i]:
            continue
        for c in ref.concepts:
            cid = str(c.get("id", ""))
            if cid.startswith("style.") and "century" not in cid:
                by.setdefault(cid, set()).add(i)
    names = sorted(k for k, v in by.items() if len(v) >= 8)
    if not names:
        return VirtualUser(centers=[], regions=[], dislike_attrs=[], noise=noise, skip_prob=skip, seed=seed)
    k = int(rng.integers(2, 4))
    picked = [str(x) for x in rng.choice(names, size=min(k, len(names)), replace=False)]
    regions = [by[n] for n in picked]
    # 영역끼리 겹치면 합친다 (한 이미지가 두 양식에 속할 수 있음)
    merged: list[set[int]] = []
    for r in regions:
        for m in merged:
            if m & r:
                m |= r
                break
        else:
            merged.append(set(r))
    return VirtualUser(centers=[], regions=merged, dislike_attrs=[], noise=noise, skip_prob=skip, seed=seed)


def conditional_user(release: Release, seed: int, noise: float = 0.5, skip: float = 0.05) -> VirtualUser:
    """분야마다 반대 취향: 어떤 갈래들에서는 속성이 높은 것, 나머지 갈래에서는 낮은 것을 좋아함."""
    rng = np.random.default_rng(seed)
    measured = _measured(release)
    strata = sorted(set(release.strata.tolist()))
    for _ in range(50):
        a = int(rng.choice(measured))
        group = set(str(x) for x in rng.choice(strata, size=max(1, len(strata) // 2), replace=False))
        in_group = np.array([s in group for s in release.strata.tolist()])
        m = (in_group & _extreme(release, a, True, 0.25)) | (~in_group & _extreme(release, a, False, 0.25))
        m &= release.displayable
        region = set(np.nonzero(m)[0].tolist())
        if len(region) >= 20:
            return VirtualUser(
                centers=[], regions=[region], dislike_attrs=[], noise=noise, skip_prob=skip, seed=seed
            )
    return VirtualUser(centers=[], regions=[], dislike_attrs=[], noise=noise, skip_prob=skip, seed=seed)


def ideal_user(release: Release, seed: int, noise: float = 0.5, skip: float = 0.05) -> VirtualUser:
    """적정점 취향: 속성 1~2개가 '중간쯤'일 때 가장 좋아함 (끝으로 갈수록 싫어함)."""
    rng = np.random.default_rng(seed)
    measured = _measured(release)
    n = len(release.references)
    u = np.zeros(n)
    for c in rng.choice(measured, size=int(rng.integers(1, 3)), replace=False):
        v = release.attributes[:, int(c)].astype(np.float64)
        v = np.nan_to_num(v, nan=0.5)
        peak = float(rng.uniform(0.35, 0.65))
        u -= (v - peak) ** 2
    u = _z(u)
    utility = np.clip(u, -2.0, 2.0)
    cut = np.quantile(utility[release.displayable], 1 - TOP_SHARE)
    top = set(np.nonzero((utility >= cut) & release.displayable)[0].tolist())
    return VirtualUser(
        centers=[], regions=[top], dislike_attrs=[], noise=noise, skip_prob=skip, seed=seed, utility=utility
    )


def veto_user(release: Release, config: EngineConfig, seed: int) -> VirtualUser:
    """거부 조건: 유사도 영역을 좋아하지만, 어떤 속성이 상위 20%이면 영역 안이어도 −2."""
    u = make_user(release, config, seed)
    rng = np.random.default_rng(seed + 31)
    measured = _measured(release)
    v = int(rng.choice(measured))
    veto = _extreme(release, v, True, 0.2)
    n = len(release.references)
    utility = np.zeros(n)
    for r in u.regions:
        utility[list(r)] = 2.0
    utility[veto] = -2.0
    regions = [set(r) - set(np.nonzero(veto)[0].tolist()) for r in u.regions]
    regions = [r for r in regions if len(r) >= 3]
    return dataclasses.replace(u, regions=regions, utility=utility)


_SHARED: dict[int, NDArray[np.float64]] = {}


def shared_user(release: Release, seed: int, share: float = 0.5) -> VirtualUser:
    """공통 취향이 섞인 점수형 사용자: 속마음 = √share × 모두에게 같은 점수 + √(1−share) × 개인 점수.

    개인화가 아니라 '모두가 좋아하는 것'만 맞혀도 점수가 나오는 상황을 만들어, 남의 프로필 대조를 시험한다.
    """
    n = len(release.references)
    if n not in _SHARED:
        g = graded_user(release, seed=987654)
        assert g.utility is not None
        _SHARED[n] = _z(g.utility)
    own = graded_user(release, seed)
    assert own.utility is not None
    u = _z(np.sqrt(share) * _SHARED[n] + np.sqrt(1 - share) * _z(own.utility))
    utility = np.clip(u, -2.0, 2.0)
    cut = np.quantile(utility[release.displayable], 1 - TOP_SHARE)
    top = set(np.nonzero((utility >= cut) & release.displayable)[0].tolist())
    return dataclasses.replace(own, regions=[top], utility=utility)


def make_kind(release: Release, config: EngineConfig, kind: str, seed: int) -> VirtualUser:
    if kind == "region":
        return make_user(release, config, seed)
    if kind == "attribute":
        return attribute_user(release, seed)
    if kind == "graded":
        return graded_user(release, seed)
    if kind == "scale":
        u = make_user(release, config, seed)
        if seed % 2 == 0:
            return dataclasses.replace(u, shift=1.0)  # 후한 사람: 보통은 +1, 좋으면 +2
        return dataclasses.replace(u, squeeze=0.5)  # 가운데만 쓰는 사람: 좋아도 +1
    if kind == "fickle":
        return dataclasses.replace(make_user(release, config, seed), noise=1.0)
    if kind == "label":
        return label_user(release, seed)
    if kind == "conditional":
        return conditional_user(release, seed)
    if kind == "ideal":
        return ideal_user(release, seed)
    if kind == "veto":
        return veto_user(release, config, seed)
    if kind == "shared":
        return shared_user(release, seed)
    raise ValueError(kind)


def liked_mask(release: Release, user: VirtualUser) -> NDArray[np.bool_]:
    m = np.zeros(len(release.references), dtype=bool)
    for r in user.regions:
        m[list(r)] = True
    return m


def auc(score: NDArray[np.float64], pos: NDArray[np.bool_]) -> float:
    from scipy.stats import rankdata  # type: ignore[import-untyped]

    n1 = int(pos.sum())
    n0 = len(pos) - n1
    if n1 == 0 or n0 == 0:
        return float("nan")
    r = rankdata(score)
    return float((r[pos].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def prefix(responses: list[Response], ratings: int) -> list[Response]:
    """평가 수가 ratings개가 되는 지점까지의 응답."""
    out: list[Response] = []
    n = 0
    for r in responses:
        if n >= ratings:
            break
        out.append(r)
        if r.kind == "rating":
            n += 1
    return out


def accuracy(
    release: Release, user: VirtualUser, responses: list[Response], config: EngineConfig
) -> dict[str, float]:
    a = analyze(release, responses, config)
    seen = seen_rows(release, responses)
    truth = liked_mask(release, user)
    unseen = np.array([i for i in range(len(release.references)) if i not in seen and release.displayable[i]])
    mu = a.gp.mu[unseen]
    top = unseen[np.argsort(-mu, kind="stable")[:20]]
    big = [g for g in a.like_groups if len(g.rows) >= config.cluster_min_size]
    mixed = 0
    for g in big:
        inside = [user.region_of(r) for r in g.rows]
        known = [x for x in inside if x is not None]
        dominant = max((known.count(x) for x in set(known)), default=0)
        if (len(g.rows) - dominant) / len(g.rows) > 0.10:
            mixed += 1
    return {
        "mixing": mixed / len(big) if big else 0.0,
        "auc": auc(mu, truth[unseen]),
        "p20": float(truth[top].mean()) if len(top) else float("nan"),
        "hits": float(sum(1 for i in seen if truth[i])),
        "base_rate": float(truth[unseen].mean()) if len(unseen) else float("nan"),
    }


_REL: dict[str, Release] = {}


def _release(path: str) -> Release:
    if path not in _REL:
        _REL[path] = load_release(Path(path), verify=False)
    return _REL[path]


def run_one(
    path: str, kind: str, policy: str, seed: int, ratings: int, config: EngineConfig, with_found: bool
) -> dict[str, Any] | None:
    release = _release(path)
    user = make_kind(release, config, kind, seed)
    if not user.regions:
        return None
    res = run_session(release, user, config, policy=policy, max_ratings=ratings, seed=seed, track_found=False)  # type: ignore[arg-type]
    out: dict[str, Any] = dict(accuracy(release, user, prefix(res.responses, ratings), config))
    if with_found:
        out["found_share"] = found_regions(release, user, res.responses, config) / len(user.regions)
    out.update(kind=kind, policy=policy, seed=seed)
    return out


def _ci(diffs: list[float], rng: np.random.Generator, rounds: int = 2000) -> list[float]:
    d = np.array([x for x in diffs if np.isfinite(x)])
    if len(d) == 0:
        return [float("nan"), float("nan")]
    boots = [float(rng.choice(d, size=len(d)).mean()) for _ in range(rounds)]
    return [round(float(np.quantile(boots, 0.025)), 4), round(float(np.quantile(boots, 0.975)), 4)]


def summarize(rows: list[dict[str, Any]], kinds: list[str], policies: list[str]) -> dict[str, Any]:
    """종류×방식별 평균과, 같은 사용자끼리 짝지은 엔진−기준선 차이의 95% 구간."""
    rng = np.random.default_rng(0)
    by: dict[tuple[str, str], dict[int, dict[str, Any]]] = {}
    for r in rows:
        by.setdefault((r["kind"], r["policy"]), {})[r["seed"]] = r
    table: dict[str, Any] = {}
    metrics = ["auc", "p20", "hits", "mixing", "found_share"]
    for kind in kinds + ["all"]:
        ks = kinds if kind == "all" else [kind]
        entry: dict[str, Any] = {}
        for pol in policies:
            vals = [v for k in ks for v in by.get((k, pol), {}).values()]
            if not vals:
                continue
            entry[pol] = {
                m: round(float(np.nanmean([v[m] for v in vals])), 4) for m in metrics if m in vals[0]
            }
            entry[pol]["n"] = len(vals)
        if "engine" in policies:
            for pol in policies:
                if pol == "engine":
                    continue
                for m in ("auc", "p20"):
                    diffs = []
                    for k in ks:
                        e, b = by.get((k, "engine"), {}), by.get((k, pol), {})
                        diffs += [e[s][m] - b[s][m] for s in e if s in b]
                    entry[f"engine_minus_{pol}_{m}"] = {
                        "mean": round(float(np.nanmean(diffs)), 4) if diffs else None,
                        "ci95": _ci(diffs, rng),
                    }
        table[kind] = entry
    return table


def evaluate_kinds(
    path: str,
    config: EngineConfig = DEFAULT_CONFIG,
    *,
    users: int = 30,
    ratings: int = 30,
    kinds: list[str] | None = None,
    policies: list[str] | None = None,
    seed: int = 0,
    workers: int = 1,
    with_found: bool = False,
) -> dict[str, Any]:
    kinds = list(kinds or KINDS)
    policies = list(policies or POLICIES)
    jobs = [
        (path, k, p, seed * 100000 + u, ratings, config, with_found)
        for k in kinds
        for p in policies
        for u in range(users)
    ]
    if workers > 1:
        with ProcessPoolExecutor(max_workers=workers) as ex:
            results = list(ex.map(run_one, *zip(*jobs, strict=True), chunksize=4))
    else:
        results = [run_one(*j) for j in jobs]
    rows = [r for r in results if r is not None]
    return {"rows": rows, "summary": summarize(rows, kinds, policies)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m eval.simulator.kinds")
    ap.add_argument("release", nargs="?", default="data/release/fixture")
    ap.add_argument("--users", type=int, default=30)
    ap.add_argument("--ratings", type=int, default=30)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--kinds", default=",".join(KINDS))
    ap.add_argument("--policies", default=",".join(POLICIES))
    ap.add_argument("--found", action="store_true", help="영역 찾음 비율도 잰다 (느림)")
    ap.add_argument("--set", action="append", default=[], help="엔진 설정 덮어쓰기, 예: attr_gamma=0.5")
    ap.add_argument("--label", default="")
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    config = DEFAULT_CONFIG
    for kv in args.set:
        key, val = kv.split("=", 1)
        cur = getattr(config, key)
        if isinstance(cur, bool):
            new: Any = val == "true"
        elif isinstance(cur, tuple):
            new = tuple(x for x in val.split(",") if x)
        else:
            new = type(cur)(val)
        config = dataclasses.replace(config, **{key: new})

    t0 = time.time()
    res = evaluate_kinds(
        args.release,
        config,
        users=args.users,
        ratings=args.ratings,
        kinds=args.kinds.split(","),
        policies=args.policies.split(","),
        seed=args.seed,
        workers=args.workers,
        with_found=args.found,
    )
    report = {
        "date": dt.date.today().isoformat(),
        "release": args.release,
        "label": args.label,
        "engine_config": config.to_dict(),
        "users_per_kind": args.users,
        "ratings": args.ratings,
        "seed": args.seed,
        "summary": res["summary"],
        "seconds": round(time.time() - t0, 1),
    }
    out = Path(
        args.out or f"eval/reports/kinds-{report['date']}{'-' + args.label if args.label else ''}.json"
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{report['seconds']}초 → {out}")
    print("종류        방식        AUC     p20    hits  섞임")
    for kind, entry in res["summary"].items():
        for pol in args.policies.split(","):
            if pol in entry:
                e = entry[pol]
                print(
                    f"{kind:<10}  {pol:<10}  {e['auc']:.3f}  {e['p20']:.3f}  {e['hits']:.1f}  {e.get('mixing', 0):.3f}"
                )
        if "engine_minus_random_auc" in entry:
            d = entry["engine_minus_random_auc"]
            print(f"{'':<10}  엔진−무작위 AUC {d['mean']} {d['ci95']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
