"""공정한 비교: 모든 방식이 같은 고정 검증 이미지로 평가받는다.

검토 문서(2026-12-10)의 지적을 반영했다.
- 고정 검증 이미지: 첫 12장 후보가 아닌 표시 가능 이미지 중 갈래별 20%를 씨앗 0으로 뽑아, 모든 방식·사용자에서
  보여 주지 않는다(세션의 제외 목록). 정확도는 이 집합에서만 잰다. 방식마다 남은 이미지가 달라지는 문제를 없앤다.
- 짝지은 비교: 같은 가상 사용자(같은 씨앗)에서 방식끼리 차이를 내고 부트스트랩 2,000번으로 95% 구간.
- 여러 시점: 평가 10, 20, 30개.
- 여러 지표: ROC-AUC, 평균 정밀도(PR-AUC), 속마음 점수와의 스피어만 상관, 상위 10장 적중.
- 남의 프로필 대조: 같은 종류의 다른 사용자 응답으로 만든 모델로 이 사용자의 검증 이미지를 맞혀 본다.
  이 값이 높으면 개인 취향이 아니라 '누구나 좋아하는 것'을 맞히고 있다는 뜻이다.

python -m eval.simulator.fair [릴리스] [--users 40] [--kinds ...] [--methods ...] [--out 경로]
방식(method)은 '수집 정책@설정 이름'이다. 설정 이름은 CONFIGS에 있다.
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import json
import sys
import time
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from engine.config import DEFAULT_CONFIG, EngineConfig
from engine.release import Release, load_release
from engine.types import Response
from eval.simulator.core import VirtualUser, run_session
from eval.simulator.kinds import EXTRA_KINDS, KINDS, auc, make_kind, prefix
from eval.simulator.models import MODEL_SCORERS

CHECKPOINTS: tuple[int, ...] = (10, 20, 30)
HOLDOUT_SHARE = 0.2

# 비교할 엔진 설정. v030은 main(설정 0.3.0)과 같은 동작이다.
CONFIGS: dict[str, EngineConfig] = {
    "v030": dataclasses.replace(
        DEFAULT_CONFIG,
        attr_kernels=(),
        rating_transform="raw",
        like_rule="fixed",
        pair_observations=False,
    ),
    "cur": DEFAULT_CONFIG,
}

# 응답으로 모델을 만들어 모든 참조의 점수를 내는 함수. 실험 1~3에서 GP 말고 다른 모델을 끼워 넣는다.
Scorer = Callable[[Release, list[Response], EngineConfig], NDArray[np.float64]]


def gp_scorer(release: Release, responses: list[Response], config: EngineConfig) -> NDArray[np.float64]:
    from engine.preference import fit

    return fit(release, responses, config).mu


SCORERS: dict[str, Scorer] = {"gp": gp_scorer}
SCORERS.update(MODEL_SCORERS)


def holdout_rows(release: Release, share: float = HOLDOUT_SHARE, seed: int = 0) -> NDArray[np.int64]:
    seeds = {rid for s in release.seeds for rid in s}
    rng = np.random.default_rng(seed)
    out: list[int] = []
    for st in sorted(set(release.strata.tolist())):
        idx = [
            i
            for i in np.nonzero(release.strata == st)[0].tolist()
            if release.displayable[i] and release.references[i].id not in seeds
        ]
        k = int(round(share * len(idx)))
        out += [int(x) for x in rng.choice(idx, size=k, replace=False)] if k else []
    return np.array(sorted(out), dtype=np.int64)


def user_value(release: Release, user: VirtualUser) -> NDArray[np.float64]:
    """검증용 속마음 점수 (잡음 없음)."""
    if user.utility is not None:
        return np.asarray(user.utility, dtype=np.float64)
    return np.array([user._value(release, i) for i in range(len(release.references))])


def average_precision(score: NDArray[np.float64], pos: NDArray[np.bool_]) -> float:
    if pos.sum() == 0:
        return float("nan")
    order = np.argsort(-score, kind="stable")
    hits = pos[order].astype(np.float64)
    prec = np.cumsum(hits) / np.arange(1, len(hits) + 1)
    return float((prec * hits).sum() / hits.sum())


def spearman(a: NDArray[np.float64], b: NDArray[np.float64]) -> float:
    from scipy.stats import spearmanr  # type: ignore[import-untyped]

    if np.all(b == b[0]) or np.all(a == a[0]):
        return float("nan")
    return float(spearmanr(a, b).statistic)


def score_metrics(
    mu: NDArray[np.float64], truth: NDArray[np.bool_], value: NDArray[np.float64], hold: NDArray[np.int64]
) -> dict[str, float]:
    m, t, v = mu[hold], truth[hold], value[hold]
    top = np.argsort(-m, kind="stable")[:10]
    return {
        "auc": auc(m, t),
        "ap": average_precision(m, t),
        "rho": spearman(m, v),
        "p10": float(t[top].mean()),
    }


_REL: dict[str, Release] = {}


def _release(path: str) -> Release:
    if path not in _REL:
        _REL[path] = load_release(Path(path), verify=False)
    return _REL[path]


def run_one(path: str, kind: str, method: str, seed: int, scorers: tuple[str, ...]) -> dict[str, Any] | None:
    release = _release(path)
    policy, cfg_name = method.split("@")
    config = CONFIGS[cfg_name]
    user = make_kind(release, config, kind, seed)
    if not user.regions:
        return None
    hold = holdout_rows(release)
    truth = np.zeros(len(release.references), dtype=bool)
    for r in user.regions:
        truth[list(r)] = True
    if truth[hold].sum() == 0:
        return None
    value = user_value(release, user)
    exclude = tuple(release.references[i].id for i in hold.tolist())
    res = run_session(
        release,
        user,
        config,
        policy=policy,
        max_ratings=max(CHECKPOINTS),
        seed=seed,  # type: ignore[arg-type]
        track_found=False,
        exclude=exclude,
    )
    out: dict[str, Any] = {"kind": kind, "method": method, "seed": seed, "responses": res.responses}
    for t in CHECKPOINTS:
        pre = prefix(res.responses, t)
        shown = {r.reference_id for r in pre if r.kind == "rating"}
        out[f"hits@{t}"] = float(sum(1 for rid in shown if rid and truth[release.ref_index[rid]]))
        for sc in scorers:
            mu = SCORERS[sc](release, pre, config)
            for k, v in score_metrics(mu, truth, value, hold).items():
                out[f"{sc}.{k}@{t}"] = v
    return out


def swap_control(path: str, rows: list[dict[str, Any]], scorer: str = "gp") -> list[dict[str, Any]]:
    """같은 종류·같은 방식 안에서 사용자 i의 검증 이미지를 사용자 i+1의 응답으로 맞혀 본다 (평가 30개)."""
    release = _release(path)
    hold = holdout_rows(release)
    t = max(CHECKPOINTS)
    out = []
    by: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for r in rows:
        by.setdefault((r["kind"], r["method"]), []).append(r)
    for (kind, method), group in sorted(by.items()):
        group.sort(key=lambda r: r["seed"])
        config = CONFIGS[method.split("@")[1]]
        for i, r in enumerate(group):
            other = group[(i + 1) % len(group)]
            if other is r:
                continue
            user = make_kind(release, config, kind, r["seed"])
            truth = np.zeros(len(release.references), dtype=bool)
            for reg in user.regions:
                truth[list(reg)] = True
            mu = SCORERS[scorer](release, prefix(other["responses"], t), config)
            m = score_metrics(mu, truth, user_value(release, user), hold)
            out.append(
                {
                    "kind": kind,
                    "method": method,
                    "seed": r["seed"],
                    **{f"swap.{k}@{t}": v for k, v in m.items()},
                }
            )
    return out


def paired_ci(a: list[float], b: list[float], rng: np.random.Generator, rounds: int = 2000) -> dict[str, Any]:
    d = np.array([x - y for x, y in zip(a, b, strict=True) if np.isfinite(x) and np.isfinite(y)])
    if len(d) == 0:
        return {"mean": None, "ci95": None, "n": 0}
    boots = rng.choice(d, size=(rounds, len(d))).mean(axis=1)
    return {
        "mean": round(float(d.mean()), 4),
        "ci95": [round(float(np.quantile(boots, 0.025)), 4), round(float(np.quantile(boots, 0.975)), 4)],
        "n": int(len(d)),
    }


def summarize(rows: list[dict[str, Any]], baseline: str) -> dict[str, Any]:
    rng = np.random.default_rng(0)
    metrics = sorted({k for r in rows for k in r if "@" in k})
    kinds = sorted({r["kind"] for r in rows})
    methods = sorted({r["method"] for r in rows})
    idx = {(r["kind"], r["method"], r["seed"]): r for r in rows}
    table: dict[str, Any] = {}
    for kind in kinds + ["all"]:
        ks = kinds if kind == "all" else [kind]
        entry: dict[str, Any] = {}
        for m in methods:
            vals = [r for (k, mm, _), r in idx.items() if k in ks and mm == m]
            entry[m] = {
                met: round(float(np.nanmean([v.get(met, np.nan) for v in vals])), 4)
                for met in metrics
                if any(met in v for v in vals)
            }
            entry[m]["n"] = len(vals)
        for m in methods:
            if m == baseline:
                continue
            seeds = [(k, s) for (k, mm, s) in idx if k in ks and mm == m and (k, baseline, s) in idx]
            for met in metrics:
                if met.split(".")[-1].split("@")[0] not in ("auc", "ap", "rho") or not met.endswith("@30"):
                    continue
                a = [idx[(k, m, s)].get(met, np.nan) for k, s in seeds]
                b = [idx[(k, baseline, s)].get(met, np.nan) for k, s in seeds]
                entry.setdefault("paired", {})[f"{m} - {baseline} {met}"] = paired_ci(a, b, rng)
        table[kind] = entry
    return table


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m eval.simulator.fair")
    ap.add_argument("release", nargs="?", default="data/release/fixture")
    ap.add_argument("--users", type=int, default=40)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--kinds", default=",".join(KINDS + EXTRA_KINDS))
    ap.add_argument("--methods", default="engine@v030,engine@cur,random@cur,similarity@cur")
    ap.add_argument("--baseline", default="random@cur")
    ap.add_argument("--scorers", default="gp")
    ap.add_argument("--swap", action="store_true", help="남의 프로필 대조도 잰다")
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    t0 = time.time()
    scorers = tuple(args.scorers.split(","))
    jobs = [
        (args.release, k, m, args.seed * 100000 + u, scorers)
        for k in args.kinds.split(",")
        for m in args.methods.split(",")
        for u in range(args.users)
    ]
    with ProcessPoolExecutor(max_workers=max(1, args.workers)) as ex:
        rows = [r for r in ex.map(run_one, *zip(*jobs, strict=True), chunksize=2) if r is not None]
    swap = swap_control(args.release, rows) if args.swap else []
    for s in swap:
        idx = next(
            r for r in rows if (r["kind"], r["method"], r["seed"]) == (s["kind"], s["method"], s["seed"])
        )
        idx.update({k: v for k, v in s.items() if k.startswith("swap.")})
    clean = [{k: v for k, v in r.items() if k != "responses"} for r in rows]
    report = {
        "date": dt.date.today().isoformat(),
        "release": args.release,
        "users_per_kind": args.users,
        "methods": args.methods.split(","),
        "baseline": args.baseline,
        "holdout_share": HOLDOUT_SHARE,
        "checkpoints": list(CHECKPOINTS),
        "summary": summarize(clean, args.baseline),
        "rows": clean,
        "seconds": round(time.time() - t0, 1),
    }
    out = Path(args.out or f"eval/reports/fair-{report['date']}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{report['seconds']}초 → {out}")
    for kind, entry in report["summary"].items():
        for m in args.methods.split(","):
            e = entry.get(m, {})
            print(
                f"{kind:<11} {m:<18} auc {e.get('gp.auc@10', float('nan')):.3f}/{e.get('gp.auc@30', float('nan')):.3f}"
                f"  ap {e.get('gp.ap@30', float('nan')):.3f}  rho {e.get('gp.rho@30', float('nan')):.3f}"
                f"  p10 {e.get('gp.p10@30', float('nan')):.2f}  hits {e.get('hits@30', float('nan')):.1f}"
                + (f"  swap {e['swap.auc@30']:.3f}" if "swap.auc@30" in e else "")
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
