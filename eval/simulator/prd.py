"""PRD v5.0 기준 실험 (2026-12-10 검토 문서 「초기 PRD와 현재 모델의 차이」).

정답이 특징 단위로 정해진 가상 사용자를 만들고, 선호 정확도(검증 이미지 AUC)와 함께
특징 정확도(어떤 특징 때문에 좋아하는지 맞혔나, 틀린 특징을 확정했나)를 잰다.

사용자 종류 (정답 특징)
- feat: 계측 속성 1~3개의 높은/낮은 쪽을 좋아함 + 이미지 고유 끌림 30% (정답: 그 속성과 극)
- combo: 두 속성 조건이 함께 맞을 때만 좋아함 (min 결합, 정답: 두 속성과 극)
- concept: 기관 기록 양식 1~2개에 속한 이미지를 좋아함 (정답: 그 양식)
- region: 스타일 공간의 이웃 영역을 좋아함 (정답 특징 없음. 확정한 특징 수만 본다)
- hidden: 속성 하나로 정해지지만 그 속성을 모델에서 뺀다 (정답 특징 없음. 확정은 모두 잘못된 원인)

python -m eval.simulator.prd <릴리스> --exp A [--users 40] [--kinds ...] [--out ...]
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from engine.config import DEFAULT_CONFIG, EngineConfig
from engine.describe import describe_attributes
from engine.hypothesis import feature_space, fit_hypotheses
from engine.preference import fit
from engine.release import Release
from engine.session import analyze
from engine.types import Response
from eval.simulator.core import VirtualUser, make_user, run_session
from eval.simulator.fair import _release, auc, holdout_rows, paired_ci
from eval.simulator.kinds import prefix

CHECKPOINTS: tuple[int, ...] = (10, 20, 30)
THRESHOLDS: tuple[float, ...] = (1.0, 1.5, 2.0, 2.5)
KINDS_A: tuple[str, ...] = ("feat", "combo", "concept", "region", "hidden")
LIKED_SHARE = 0.2


@dataclass
class PrdUser:
    user: VirtualUser
    truth: list[tuple[str, str]]  # (특징, 극)
    exclude: tuple[str, ...] = ()  # 모델에서 뺄 특징
    meta: dict[str, Any] = field(default_factory=dict)


def _measured_ids(release: Release) -> list[str]:
    return [release.attribute_infos[c].id for c in release.measured_columns()]


def _zcol(release: Release, attr: str) -> NDArray[np.float64]:
    v = release.attributes[:, release.attribute_column[attr]].astype(np.float64) - 0.5
    v = np.nan_to_num(v, nan=0.0)
    return v / (v.std() + 1e-12)


def _std(x: NDArray[np.float64]) -> NDArray[np.float64]:
    return (x - x.mean()) / (x.std() + 1e-12)


def _idio(release: Release, rng: np.random.Generator) -> NDArray[np.float64]:
    """스타일 공간에서 매끄러운 이미지 고유 끌림."""
    v = rng.normal(size=release.style.shape[1])
    return _std(release.style.astype(np.float64) @ v)


def _from_utility(release: Release, u: NDArray[np.float64], seed: int, scale: float = 1.4) -> VirtualUser:
    u = _std(u)
    disp = np.nonzero(release.displayable)[0]
    cut = np.quantile(u[disp], 1.0 - LIKED_SHARE)
    liked = set(int(i) for i in disp if u[i] >= cut)
    return VirtualUser(centers=[], regions=[liked], dislike_attrs=[], seed=seed, utility=scale * u)


def feature_user(release: Release, seed: int, k: int | None = None, idio: float = 0.3) -> PrdUser:
    rng = np.random.default_rng(seed)
    ids = _measured_ids(release)
    k = int(rng.integers(1, 4)) if k is None else k
    picked = [str(x) for x in rng.choice(ids, size=k, replace=False)]
    signs = rng.choice([-1.0, 1.0], size=k)
    lin = _std(sum(s * _zcol(release, a) for s, a in zip(signs, picked, strict=True)))
    u = np.sqrt(1 - idio) * lin + np.sqrt(idio) * _idio(release, rng)
    truth = [(a, "high" if s > 0 else "low") for a, s in zip(picked, signs, strict=True)]
    return PrdUser(_from_utility(release, u, seed), truth)


def combo_user(release: Release, seed: int) -> PrdUser:
    rng = np.random.default_rng(seed)
    a, b = (str(x) for x in rng.choice(_measured_ids(release), size=2, replace=False))
    sa, sb = rng.choice([-1.0, 1.0], size=2)
    u = np.minimum(sa * _zcol(release, a), sb * _zcol(release, b))
    truth = [(a, "high" if sa > 0 else "low"), (b, "high" if sb > 0 else "low")]
    return PrdUser(_from_utility(release, u + 0.3 * _idio(release, rng), seed), truth)


def concept_user(release: Release, seed: int) -> PrdUser:
    rng = np.random.default_rng(seed)
    fs = feature_space(release)
    styles = [n for n, g in zip(fs.names, fs.groups, strict=True) if g == "style"]
    sizes = {n: int((fs.phi[:, fs.names.index(n)] > 0).sum()) for n in styles}
    names = sorted(n for n in styles if sizes[n] >= 8)
    picked = [str(x) for x in rng.choice(names, size=int(rng.integers(1, 3)), replace=False)]
    u = np.zeros(len(release.references))
    for n in picked:
        u += (fs.phi[:, fs.names.index(n)] > 0).astype(np.float64)
    u = np.minimum(u, 1.0) * 2.0 + 0.3 * _idio(release, rng)
    regions = set(int(i) for i in np.nonzero(u > 1.0)[0] if release.displayable[i])
    user = VirtualUser(centers=[], regions=[regions], dislike_attrs=[], seed=seed, utility=np.clip(u, -2, 2))
    return PrdUser(user, [(n, "high") for n in picked])


def hidden_user(release: Release, seed: int) -> PrdUser:
    pu = feature_user(release, seed, k=1)
    return PrdUser(pu.user, [], exclude=(pu.truth[0][0],), meta={"hidden": pu.truth[0]})


def region_user(release: Release, config: EngineConfig, seed: int) -> PrdUser:
    u = make_user(release, config, seed)
    u.dislike_attrs = []
    return PrdUser(u, [])


def make_prd_user(release: Release, config: EngineConfig, kind: str, seed: int) -> PrdUser:
    if kind == "feat":
        return feature_user(release, seed)
    if kind == "combo":
        return combo_user(release, seed)
    if kind == "concept":
        return concept_user(release, seed)
    if kind == "hidden":
        return hidden_user(release, seed)
    if kind == "region":
        return region_user(release, config, seed)
    raise ValueError(kind)


# ---- 측정 ---------------------------------------------------------------------------
def describe_claims(
    release: Release, responses: list[Response], config: EngineConfig
) -> list[tuple[str, str]]:
    """지금 엔진이 결과 화면에서 말하는 이유: 좋아요 군집마다 공통 속성(describe_attributes)."""
    a = analyze(release, responses, config)
    out: set[tuple[str, str]] = set()
    for g in a.like_groups:
        if len(g.rows) < config.cluster_min_size:
            continue
        for d in describe_attributes(release, list(g.rows), list(g.weights), config):
            out.add((d["id"], d["pole"]))
    return sorted(out)


def claim_stats(claims: list[tuple[str, str]], truth: list[tuple[str, str]]) -> dict[str, float]:
    t = set(truth)
    return {"n": float(len(claims)), "tp": float(sum(1 for c in claims if c in t)), "truth": float(len(t))}


def hypothesis_stats(ranked: list[tuple[str, str, float]], truth: list[tuple[str, str]]) -> dict[str, float]:
    t = set(truth)
    out: dict[str, float] = {}
    if t:
        top = {(n, p) for n, p, _ in ranked[: len(t)]}
        out["recall_at_k"] = len(top & t) / len(t)
    for thr in THRESHOLDS:
        conf = [(n, p) for n, p, z in ranked if abs(z) >= thr]
        out[f"n@{thr}"] = float(len(conf))
        out[f"tp@{thr}"] = float(sum(1 for c in conf if c in t))
    out["truth"] = float(len(t))
    return out


def run_a(path: str, kind: str, seed: int) -> dict[str, Any] | None:
    """실험 A: 특징 선호 가설 모델 (특징만, 특징+이미지)과 지금 엔진(GP + 군집 설명) 비교."""
    release = _release(path)
    config = DEFAULT_CONFIG
    pu = make_prd_user(release, config, kind, seed)
    user = pu.user
    if not user.regions or not any(user.regions):
        return None
    hold = holdout_rows(release)
    truth = np.zeros(len(release.references), dtype=bool)
    for r in user.regions:
        truth[list(r)] = True
    if truth[hold].sum() == 0:
        return None
    exclude = tuple(release.references[i].id for i in hold.tolist())
    res = run_session(
        release,
        user,
        config,
        policy="engine",
        max_ratings=max(CHECKPOINTS),
        seed=seed,
        track_found=False,
        exclude=exclude,
    )
    space = feature_space(release, exclude=pu.exclude)
    out: dict[str, Any] = {"kind": kind, "seed": seed, "truth": pu.truth, **pu.meta}
    for t in CHECKPOINTS:
        pre = prefix(res.responses, t)
        mus = {"gp": fit(release, pre, config).mu}
        fits = {
            "feat": fit_hypotheses(release, pre, config, space, image_var=0.0),
            "featgp": fit_hypotheses(release, pre, config, space, image_var=0.5),
        }
        fits["featgp1"] = fit_hypotheses(release, pre, config, space, image_var=1.0)
        for name, h in fits.items():
            mus[name] = h.mu
            ranked = h.ranked()
            for k, v in hypothesis_stats(ranked, pu.truth).items():
                out[f"{name}.{k}@{t}"] = v
            out[f"{name}.top3@{t}"] = [(n, p, round(z, 2)) for n, p, z in ranked[:3]]
        for name, mu in mus.items():
            out[f"{name}.auc@{t}"] = auc(mu[hold], truth[hold])
        cs = claim_stats(describe_claims(release, pre, config), pu.truth)
        for k, v in cs.items():
            out[f"describe.{k}@{t}"] = v
    return out


def summarize_a(rows: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    kinds = sorted({r["kind"] for r in rows})
    for kind in kinds:
        rs = [r for r in rows if r["kind"] == kind]
        e: dict[str, Any] = {"n": len(rs)}
        for t in CHECKPOINTS:
            e[f"auc@{t}"] = {
                m: round(float(np.nanmean([r[f"{m}.auc@{t}"] for r in rs])), 4)
                for m in ("gp", "feat", "featgp", "featgp1")
            }
            for m in ("feat", "featgp", "featgp1"):
                if rs[0].get(f"{m}.recall_at_k@{t}") is not None:
                    e[f"{m}.recall_at_k@{t}"] = round(
                        float(np.mean([r[f"{m}.recall_at_k@{t}"] for r in rs])), 3
                    )
                for thr in THRESHOLDS:
                    n = sum(r[f"{m}.n@{thr}@{t}"] for r in rs)
                    tp = sum(r[f"{m}.tp@{thr}@{t}"] for r in rs)
                    tr = sum(r[f"{m}.truth@{t}"] for r in rs)
                    e[f"{m}.conf@{thr}@{t}"] = {
                        "per_user": round(n / len(rs), 2),
                        "precision": round(tp / n, 3) if n else None,
                        "recall": round(tp / tr, 3) if tr else None,
                    }
            n = sum(r[f"describe.n@{t}"] for r in rs)
            tp = sum(r[f"describe.tp@{t}"] for r in rs)
            tr = sum(r[f"describe.truth@{t}"] for r in rs)
            e[f"describe@{t}"] = {
                "per_user": round(n / len(rs), 2),
                "precision": round(tp / n, 3) if n else None,
                "recall": round(tp / tr, 3) if tr else None,
            }
        rng = np.random.default_rng(0)
        e["paired_auc@30"] = {
            f"{m} - gp": paired_ci([r[f"{m}.auc@30"] for r in rs], [r["gp.auc@30"] for r in rs], rng)
            for m in ("feat", "featgp", "featgp1")
        }
        out[kind] = e
    return out


EXPERIMENTS = {"A": (run_a, summarize_a, KINDS_A)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m eval.simulator.prd")
    ap.add_argument("release")
    ap.add_argument("--exp", default="A", choices=sorted(EXPERIMENTS))
    ap.add_argument("--users", type=int, default=40)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--kinds", default=None)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    run, summarize, kinds = EXPERIMENTS[args.exp]
    ks = args.kinds.split(",") if args.kinds else list(kinds)
    t0 = time.time()
    jobs = [(args.release, k, args.seed * 100000 + u) for k in ks for u in range(args.users)]
    with ProcessPoolExecutor(max_workers=max(1, args.workers)) as ex:
        rows = [r for r in ex.map(run, *zip(*jobs, strict=True), chunksize=2) if r is not None]
    report = {
        "date": dt.date.today().isoformat(),
        "experiment": args.exp,
        "release": args.release,
        "users_per_kind": args.users,
        "summary": summarize(rows),
        "rows": rows,
        "seconds": round(time.time() - t0, 1),
    }
    out = Path(args.out or f"eval/reports/prd-{args.exp}-{report['date']}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{report['seconds']}초 → {out}")
    print(json.dumps(report["summary"], ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
