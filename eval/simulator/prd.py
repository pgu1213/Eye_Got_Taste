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


def typical_attr_user(release: Release, seed: int, idio: float = 0.3) -> PrdUser:
    """어떤 양식의 전형 속성(온톨로지 TYPICALLY_HAS)을 좋아하는 사용자. 양식 자체는 정답이 아니다."""
    from engine.hypothesis import ontology_links

    rng = np.random.default_rng(seed)
    fs = feature_space(release)
    links = ontology_links(release, fs)
    si, aj, sign = links[int(rng.integers(len(links)))]
    attr = fs.names[aj]
    u = np.sqrt(1 - idio) * _std(sign * _zcol(release, attr)) + np.sqrt(idio) * _idio(release, rng)
    pu = PrdUser(_from_utility(release, u, seed), [(attr, "high" if sign > 0 else "low")])
    pu.meta["style"] = fs.names[si]
    return pu


def make_prd_user(release: Release, config: EngineConfig, kind: str, seed: int) -> PrdUser:
    if kind == "typattr":
        return typical_attr_user(release, seed)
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


# ---- 실험 B: 비교 이미지를 가설 검증으로 -------------------------------------------------
PAIR_AT: tuple[int, ...] = (12, 15, 18, 21, 24, 27)
PAIR_AT_12: tuple[int, ...] = (12, 14, 16, 18, 20, 22, 24, 25, 26, 27, 28, 29)
PAIR_POLICIES: tuple[str, ...] = ("none", "current", "random", "hyp", "random12", "hyp12")
ANSWER_MODES: tuple[str, ...] = ("full", "no_unsure", "ab_only")


def session_with_pairs(
    release: Release,
    pu: PrdUser,
    config: EngineConfig,
    hold: NDArray[np.int64],
    seed: int,
    pair_policy: str,
    space: Any = None,
) -> list[Response]:
    """평가는 지금 엔진이 고르고, 평가 12·15·18·21·24·27장째 뒤에 비교 한 쌍을 정책대로 묻는다."""
    import dataclasses

    from engine.hypothesis import choose_hypothesis_pair
    from engine.select import choose_pair as engine_choose_pair
    from engine.session import compute_next
    from engine.types import NextItem, SessionContext

    cfg = dataclasses.replace(config, pair_max=0)
    excl = frozenset(release.references[i].id for i in hold.tolist())
    ctx = SessionContext(
        session_id=f"b{seed}", seed_set=seed % max(1, len(release.seeds)), excluded_reference_ids=excl
    )
    rng = np.random.default_rng(seed + 31337)
    if space is None:
        space = feature_space(release, exclude=pu.exclude)
    user = pu.user
    responses: list[Response] = []
    ratings, step = 0, 0
    asked: set[int] = set()
    while ratings < max(CHECKPOINTS) and step < 200:
        step += 1
        schedule = PAIR_AT_12 if pair_policy.endswith("12") else PAIR_AT
        if pair_policy != "none" and ratings in schedule and ratings not in asked:
            asked.add(ratings)
            pid: str | None = None
            if pair_policy.startswith("hyp"):
                pid = choose_hypothesis_pair(release, responses, config, space, excluded=excl)
            elif pair_policy.startswith("onto"):
                from engine.hypothesis import fit_hypotheses as _fit
                from engine.hypothesis import ontology_pairs

                extra = ontology_pairs(release, space, _fit(release, responses, config, space), excluded=excl)
                for ep in extra:
                    release.pair_index.setdefault(ep.id, ep)
                pid = choose_hypothesis_pair(release, responses, config, space, excluded=excl, extra=extra)
            elif pair_policy.startswith("random"):
                shown = {r.pair_id for r in responses if r.kind == "pair"}
                cands = sorted(
                    p.id for p in release.pairs if p.id not in shown and p.a not in excl and p.b not in excl
                )
                pid = str(rng.choice(cands)) if cands else None
            elif pair_policy == "current":
                a = analyze(release, responses, cfg)
                p = engine_choose_pair(release, responses, a.liked, ctx)
                pid = p.id if p is not None else None
            if pid is not None:
                pair = release.pair_index[pid]
                choice = user.choose_pair(release, NextItem(kind="pair", slot="pair", pair=pair))
                responses.append(
                    Response(id=f"p{step}", kind="pair", pair_id=pid, choice=choice, slot="pair")  # type: ignore[arg-type]
                )
            continue
        item = compute_next(release, responses, cfg, ctx, analyze(release, responses, cfg))
        if item.kind != "reference" or item.reference_id is None:
            break
        row = release.ref_index[item.reference_id]
        rating = user.rate(release, row)
        if rating is None:
            responses.append(
                Response(id=f"r{step}", kind="skip", reference_id=item.reference_id, slot=item.slot)  # type: ignore[arg-type]
            )
            continue
        reasons: tuple[tuple[str, str], ...] = ()
        if rating >= 2:
            chips = release.chips.get(item.reference_id, ())
            if chips:
                reasons = ((chips[0].attribute, chips[0].pole),)
        responses.append(
            Response(
                id=f"r{step}",
                kind="rating",
                reference_id=item.reference_id,
                rating=rating,
                reasons=reasons,
                slot=item.slot,
            )  # type: ignore[arg-type]
        )
        ratings += 1
    return responses


def _answer_filter(responses: list[Response], mode: str) -> list[Response]:
    if mode == "ab_only":
        return [r for r in responses if r.kind != "pair" or r.choice in ("a", "b")]
    return responses


def run_b(path: str, kind: str, seed: int) -> list[dict[str, Any]] | None:
    release = _release(path)
    config = DEFAULT_CONFIG
    pu = make_prd_user(release, config, kind, seed)
    if not pu.user.regions or not any(pu.user.regions):
        return None
    hold = holdout_rows(release)
    truth = np.zeros(len(release.references), dtype=bool)
    for r in pu.user.regions:
        truth[list(r)] = True
    if truth[hold].sum() == 0:
        return None
    space = feature_space(release, exclude=pu.exclude)
    rows = []
    for policy in PAIR_POLICIES:
        pu.user.rng = np.random.default_rng(seed + 7919)  # 정책마다 같은 잡음 순서
        responses = session_with_pairs(release, pu, config, hold, seed, policy)
        out: dict[str, Any] = {"kind": kind, "seed": seed, "policy": policy, "truth": pu.truth}
        answers = [r.choice for r in responses if r.kind == "pair"]
        out["answers"] = {c: answers.count(c) for c in ("a", "b", "both", "neither", "unsure")}
        for t in CHECKPOINTS[1:]:
            pre = prefix(responses, t)
            out[f"gp.auc@{t}"] = auc(fit(release, pre, config).mu[hold], truth[hold])
            for mode in ANSWER_MODES if policy != "none" else ("full",):
                h = fit_hypotheses(
                    release,
                    _answer_filter(pre, mode),
                    config,
                    space,
                    image_var=0.5,
                    use_unsure=mode == "full",
                )
                if mode == "full":
                    out[f"featgp.auc@{t}"] = auc(h.mu[hold], truth[hold])
                for k, v in hypothesis_stats(h.ranked(), pu.truth).items():
                    out[f"{mode}.{k}@{t}"] = v
        rows.append(out)
    return rows


def summarize_b(rows: list[dict[str, Any]]) -> dict[str, Any]:
    flat = [r for rr in rows for r in (rr if isinstance(rr, list) else [rr])]
    out: dict[str, Any] = {}
    for kind in sorted({r["kind"] for r in flat}):
        for policy in PAIR_POLICIES:
            rs = [r for r in flat if r["kind"] == kind and r["policy"] == policy]
            if not rs:
                continue
            e: dict[str, Any] = {"n": len(rs)}
            ans = {c: sum(r["answers"][c] for r in rs) for c in rs[0]["answers"]}
            e["answers"] = ans
            for t in CHECKPOINTS[1:]:
                e[f"auc@{t}"] = {
                    m: round(float(np.nanmean([r[f"{m}.auc@{t}"] for r in rs])), 4) for m in ("gp", "featgp")
                }
                for mode in ANSWER_MODES:
                    if f"{mode}.truth@{t}" not in rs[0]:
                        continue
                    me: dict[str, Any] = {}
                    if rs[0].get(f"{mode}.recall_at_k@{t}") is not None:
                        me["recall_at_k"] = round(
                            float(np.mean([r[f"{mode}.recall_at_k@{t}"] for r in rs])), 3
                        )
                    for thr in THRESHOLDS:
                        n = sum(r[f"{mode}.n@{thr}@{t}"] for r in rs)
                        tp = sum(r[f"{mode}.tp@{thr}@{t}"] for r in rs)
                        tr = sum(r[f"{mode}.truth@{t}"] for r in rs)
                        me[f"conf@{thr}"] = {
                            "per_user": round(n / len(rs), 2),
                            "precision": round(tp / n, 3) if n else None,
                            "recall": round(tp / tr, 3) if tr else None,
                        }
                    e[f"{mode}@{t}"] = me
            out[f"{kind}|{policy}"] = e
    return out


# ---- 실험 C: 온톨로지로 가설 만들기 vs 선호 자동 전파 ------------------------------------
KINDS_C: tuple[str, ...] = ("concept", "typattr", "feat", "region", "hidden")
C_POLICIES: tuple[str, ...] = ("hyp12", "onto12", "onto12_linked")


def _group_stats(
    ranked: list[tuple[str, str, float]], truth: list[tuple[str, str]], thr: float
) -> dict[str, float]:
    t = set(truth)
    conf = [(n, p) for n, p, z in ranked if abs(z) >= thr]
    style = [c for c in conf if c[0].startswith("style.")]
    attr = [c for c in conf if not c[0].startswith("style.")]
    return {
        "n_style": float(len(style)),
        "tp_style": float(sum(1 for c in style if c in t)),
        "n_attr": float(len(attr)),
        "tp_attr": float(sum(1 for c in attr if c in t)),
        "truth_style": float(sum(1 for c in t if c[0].startswith("style."))),
        "truth_attr": float(sum(1 for c in t if not c[0].startswith("style."))),
    }


def run_c(path: str, kind: str, seed: int) -> list[dict[str, Any]] | None:
    from engine.hypothesis import linked_space, propagate_claims

    release = _release(path)
    config = DEFAULT_CONFIG
    pu = make_prd_user(release, config, kind, seed)
    if not pu.user.regions or not any(pu.user.regions):
        return None
    hold = holdout_rows(release)
    truth = np.zeros(len(release.references), dtype=bool)
    for r in pu.user.regions:
        truth[list(r)] = True
    if truth[hold].sum() == 0:
        return None
    base = feature_space(release, exclude=pu.exclude)
    linked = linked_space(release, base)
    rows = []
    for policy in C_POLICIES:
        pu.user.rng = np.random.default_rng(seed + 7919)
        sel_space = linked if policy.endswith("linked") else base
        responses = session_with_pairs(release, pu, config, hold, seed, policy.split("_")[0], space=sel_space)
        out: dict[str, Any] = {"kind": kind, "seed": seed, "policy": policy, "truth": pu.truth, **pu.meta}
        answers = [r.choice for r in responses if r.kind == "pair"]
        out["answers"] = {c: answers.count(c) for c in ("a", "b", "both", "neither", "unsure")}
        out["onto_pairs"] = sum(
            1 for r in responses if r.kind == "pair" and (r.pair_id or "").startswith("onto:")
        )
        t = max(CHECKPOINTS)
        pre = prefix(responses, t)
        out["gp.auc"] = auc(fit(release, pre, config).mu[hold], truth[hold])
        for inf, sp in (("indep", base), ("linked", linked)):
            h = fit_hypotheses(release, pre, config, sp, image_var=0.5)
            out[f"{inf}.auc"] = auc(h.mu[hold], truth[hold])
            ranked = h.ranked()
            if pu.truth:
                k = len(pu.truth)
                out[f"{inf}.recall_at_k"] = len({(n, p) for n, p, _ in ranked[:k]} & set(pu.truth)) / k
            for thr in (1.0, 1.5):
                for kk, v in _group_stats(ranked, pu.truth, thr).items():
                    out[f"{inf}.{kk}@{thr}"] = v
            if inf == "indep":
                for thr in (1.0, 1.5):
                    prop = propagate_claims(release, base, [c for c in ranked if abs(c[2]) >= thr])
                    for kk, v in _group_stats(prop, pu.truth, 0.0).items():
                        out[f"propagate.{kk}@{thr}"] = v
        rows.append(out)
    return rows


def summarize_c(rows: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for kind in sorted({r["kind"] for r in rows}):
        for policy in C_POLICIES:
            rs = [r for r in rows if r["kind"] == kind and r["policy"] == policy]
            if not rs:
                continue
            e: dict[str, Any] = {
                "n": len(rs),
                "onto_pairs": round(float(np.mean([r["onto_pairs"] for r in rs])), 2),
            }
            e["answers"] = {c: sum(r["answers"][c] for r in rs) for c in rs[0]["answers"]}
            e["auc"] = {
                m: round(float(np.nanmean([r[f"{m}.auc"] for r in rs])), 4) for m in ("gp", "indep", "linked")
            }
            for inf in ("indep", "linked", "propagate"):
                if f"{inf}.recall_at_k" in rs[0]:
                    e[f"{inf}.recall_at_k"] = round(float(np.mean([r[f"{inf}.recall_at_k"] for r in rs])), 3)
                for thr in (1.0, 1.5):
                    agg = {
                        kk: sum(r[f"{inf}.{kk}@{thr}"] for r in rs)
                        for kk in ("n_style", "tp_style", "n_attr", "tp_attr", "truth_style", "truth_attr")
                    }
                    e[f"{inf}@{thr}"] = {
                        "style_per_user": round(agg["n_style"] / len(rs), 2),
                        "style_prec": round(agg["tp_style"] / agg["n_style"], 3) if agg["n_style"] else None,
                        "style_recall": round(agg["tp_style"] / agg["truth_style"], 3)
                        if agg["truth_style"]
                        else None,
                        "attr_per_user": round(agg["n_attr"] / len(rs), 2),
                        "attr_prec": round(agg["tp_attr"] / agg["n_attr"], 3) if agg["n_attr"] else None,
                        "attr_recall": round(agg["tp_attr"] / agg["truth_attr"], 3)
                        if agg["truth_attr"]
                        else None,
                    }
            out[f"{kind}|{policy}"] = e
    return out


EXPERIMENTS = {
    "A": (run_a, summarize_a, KINDS_A),
    "B": (run_b, summarize_b, KINDS_A),
    "C": (run_c, summarize_c, KINDS_C),
}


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
    rows = [x for r in rows for x in (r if isinstance(r, list) else [r])]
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
    return 0


if __name__ == "__main__":
    sys.exit(main())
