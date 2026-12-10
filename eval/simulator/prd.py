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


# ---- 실험 D: 신규 탐색의 발견 정책 ------------------------------------------------------
KINDS_D: tuple[str, ...] = ("multi_region", "multi_concept")
D_POLICIES: dict[str, tuple[str, ...]] = {
    "current": ("fit", "fit", "info", "fit", "novel", "fit", "diverse", "fit"),
    "exploit": ("fit",),
    "prd4": ("fit", "novel", "diverse", "fit", "novel", "diverse", "fit", "info"),
    "explore": ("fit", "novel", "diverse", "info", "novel", "diverse", "ucb", "fit"),
    "ucb": ("ucb",),
    "ucb_mix": ("fit", "ucb", "fit", "ucb", "novel", "ucb", "diverse", "ucb"),
    "random": ("random",),
    "prd4c": ("fit", "novel", "concept", "fit", "novel", "diverse", "fit", "concept"),
    "explore_c": ("fit", "concept", "diverse", "novel", "concept", "diverse", "info", "fit"),
    "prd4cf": ("fit", "novel", "concept", "follow", "novel", "diverse", "follow", "concept"),
}
D_CHECKS: tuple[int, ...] = (15, 30)
UCB_BETA = 1.5


@dataclass
class DiscoveryUser:
    user: VirtualUser
    familiar: set[int]
    latent: list[set[int]]


def discovery_user(release: Release, config: EngineConfig, kind: str, seed: int) -> DiscoveryUser | None:
    """익숙한 취향 하나(첫 12장 중 하나가 중심) + 몰랐던 취향 둘(다른 갈래, 첫 12장과 닮지 않음)."""
    rng = np.random.default_rng(seed)
    sim = release.sim64()
    thr = release.cluster_threshold(config.cluster_percentile)
    seeds = [release.ref_index[r] for r in release.seeds[seed % len(release.seeds)] if r in release.ref_index]
    c0 = int(rng.choice(seeds))
    familiar = set(np.nonzero(sim[c0] >= thr)[0].tolist()) | {c0}
    near_seed = sim[:, seeds].max(axis=1) >= thr
    st0 = release.strata[c0]
    latent: list[set[int]] = []
    used_strata = {st0}
    if kind == "multi_region":
        order = rng.permutation(len(release.references))
        for c in order.tolist():
            if len(latent) >= 2:
                break
            if near_seed[c] or release.strata[c] in used_strata or not release.displayable[c]:
                continue
            region = set(np.nonzero(sim[c] >= thr)[0].tolist()) | {c}
            region = {r for r in region if not near_seed[r]}
            if len(region) < 6 or region & familiar or any(region & x for x in latent):
                continue
            latent.append(region)
            used_strata.add(release.strata[c])
    else:
        fs = feature_space(release)
        styles = [i for i, g in enumerate(fs.groups) if g == "style"]
        rng.shuffle(styles)
        for i in styles:
            if len(latent) >= 2:
                break
            members = {int(r) for r in np.nonzero(fs.phi[:, i] > 0)[0] if release.displayable[r]}
            members = {r for r in members if not near_seed[r] and r not in familiar}
            if len(members) < 6:
                continue
            main = max(
                set(release.strata[list(members)].tolist()), key=list(release.strata[list(members)]).count
            )
            if main in used_strata or any(members & x for x in latent):
                continue
            latent.append(members)
            used_strata.add(main)
    if len(latent) < 2:
        return None
    util = np.zeros(len(release.references))
    for r in [familiar, *latent]:
        util[list(r)] = 2.0
    user = VirtualUser(centers=[c0], regions=[familiar, *latent], dislike_attrs=[], seed=seed, utility=util)
    return DiscoveryUser(user, familiar, latent)


def discovery_session(
    release: Release,
    du: DiscoveryUser,
    config: EngineConfig,
    hold: NDArray[np.int64],
    seed: int,
    cycle: tuple[str, ...],
) -> list[Response]:
    import dataclasses

    from engine.select import eligible_mask, next_item, seen_rows
    from engine.types import SessionContext

    cfg = dataclasses.replace(config, pair_max=0)
    excl = frozenset(release.references[i].id for i in hold.tolist())
    ctx = SessionContext(
        session_id=f"d{seed}", seed_set=seed % max(1, len(release.seeds)), excluded_reference_ids=excl
    )
    rng = np.random.default_rng(seed + 4242)
    responses: list[Response] = []
    ratings, step, pos = 0, 0, 0
    while ratings < max(D_CHECKS) and step < 120:
        step += 1
        a = analyze(release, responses, cfg)
        items = sum(1 for r in responses if r.kind in ("rating", "skip"))
        slot = cycle[pos % len(cycle)] if items >= cfg.seed_count else "seed"
        row: int | None = None
        if slot in ("ucb", "random", "concept", "follow"):
            seen_now = seen_rows(release, responses)
            mask = eligible_mask(release, ctx, seen_now)
            if not mask.any():
                break
            if slot == "follow":
                # 확인 이어가기: 좋아한 이미지와 같은 양식 개념에 속한 다른 이미지 (가설을 다른 이미지로 다시 확인)
                fs = feature_space(release)
                member = fs.phi[:, [i for i, g in enumerate(fs.groups) if g == "style"]] > 0
                liked_rows = [x for x in a.liked]
                if liked_rows:
                    concepts = member[liked_rows].any(axis=0)
                    cand = mask & member[:, concepts].any(axis=1)
                else:
                    cand = np.zeros_like(mask)
                if cand.any():
                    row = int(np.argmax(np.where(cand, a.gp.mu, -np.inf)))
                else:
                    row = int(np.argmax(np.where(mask, a.gp.mu, -np.inf)))
            elif slot == "concept":
                # 온톨로지 넓히기: 아직 한 장도 보지 않은 양식 개념의 이미지 중 예상 점수가 가장 높은 것
                fs = feature_space(release)
                member = fs.phi[:, [i for i, g in enumerate(fs.groups) if g == "style"]] > 0
                seen_any = (
                    member[sorted(seen_now)].any(axis=0) if seen_now else np.zeros(member.shape[1], bool)
                )
                cand = mask & member[:, ~seen_any].any(axis=1)
                use = cand if cand.any() else mask
                row = int(
                    np.argmax(np.where(use, a.gp.mu + 0.5 * np.sqrt(np.maximum(a.gp.var, 0.0)), -np.inf))
                )
            elif slot == "ucb":
                score = a.gp.mu + UCB_BETA * np.sqrt(np.maximum(a.gp.var, 0.0))
                row = int(np.argmax(np.where(mask, score, -np.inf)))
            else:
                row = int(rng.choice(np.nonzero(mask)[0]))
        else:
            c2 = dataclasses.replace(cfg, slot_cycle=(slot,) if slot != "seed" else cfg.slot_cycle)
            item = next_item(release, responses, c2, ctx, a.gp, a.like_groups, a.liked)
            if item.kind != "reference" or item.reference_id is None:
                break
            row = release.ref_index[item.reference_id]
        if items >= cfg.seed_count:
            pos += 1
        rid = release.references[row].id
        r = du.user.rate(release, row)
        if r is None:
            responses.append(Response(id=f"r{step}", kind="skip", reference_id=rid, slot="fit"))  # type: ignore[arg-type]
            continue
        responses.append(Response(id=f"r{step}", kind="rating", reference_id=rid, rating=r, slot="fit"))  # type: ignore[arg-type]
        ratings += 1
    return responses


def run_d(path: str, kind: str, seed: int) -> list[dict[str, Any]] | None:
    release = _release(path)
    config = DEFAULT_CONFIG
    du = discovery_user(release, config, kind, seed)
    if du is None:
        return None
    hold = holdout_rows(release)
    truth = np.zeros(len(release.references), dtype=bool)
    for r in du.user.regions:
        truth[list(r)] = True
    rows = []
    for policy, cycle in D_POLICIES.items():
        du.user.rng = np.random.default_rng(seed + 7919)
        responses = discovery_session(release, du, config, hold, seed, cycle)
        out: dict[str, Any] = {
            "kind": kind,
            "seed": seed,
            "policy": policy,
            "latent_sizes": [len(x) for x in du.latent],
            "familiar_size": len(du.familiar),
        }
        for t in D_CHECKS:
            pre = prefix(responses, t)
            rated = [
                (release.ref_index[r.reference_id], r.rating)
                for r in pre
                if r.kind == "rating" and r.reference_id and r.rating is not None
            ]
            liked = [row for row, v in rated if v >= 1]
            after_seed = [row for row, _ in rated[DEFAULT_CONFIG.seed_count :]]
            out[f"latent_touched@{t}"] = float(np.mean([any(x in lat for x in liked) for lat in du.latent]))
            out[f"latent_found@{t}"] = float(
                np.mean([sum(1 for x in liked if x in lat) >= 2 for lat in du.latent])
            )
            out[f"familiar_share@{t}"] = (
                float(np.mean([x in du.familiar for x in after_seed])) if after_seed else 0.0
            )
            out[f"liked_strata@{t}"] = float(len({release.strata[x] for x in liked}))
            out[f"hits@{t}"] = float(len(liked))
            out[f"auc@{t}"] = (
                auc(fit(release, pre, config).mu[hold], truth[hold]) if truth[hold].any() else float("nan")
            )
            # 몰랐던 취향만 따로 맞히나 (검증 이미지 중 몰랐던 취향 vs 취향 아님)
            lat = np.zeros(len(release.references), dtype=bool)
            for x in du.latent:
                lat[list(x)] = True
            keep = hold[~np.isin(hold, list(du.familiar))]
            out[f"latent_auc@{t}"] = (
                auc(fit(release, pre, config).mu[keep], lat[keep]) if lat[keep].any() else float("nan")
            )
        rows.append(out)
    return rows


def summarize_d(rows: list[dict[str, Any]]) -> dict[str, Any]:
    rng = np.random.default_rng(0)
    out: dict[str, Any] = {}
    mets = ("latent_touched", "latent_found", "familiar_share", "liked_strata", "hits", "auc", "latent_auc")
    for kind in sorted({r["kind"] for r in rows}):
        idx = {(r["seed"], r["policy"]): r for r in rows if r["kind"] == kind}
        seeds = sorted({s for s, _ in idx})
        for policy in D_POLICIES:
            rs = [idx[(s, policy)] for s in seeds if (s, policy) in idx]
            e: dict[str, Any] = {"n": len(rs)}
            for t in D_CHECKS:
                e[f"@{t}"] = {m: round(float(np.nanmean([r[f"{m}@{t}"] for r in rs])), 3) for m in mets}
            if policy != "current":
                e["paired@30_vs_current"] = {
                    m: paired_ci(
                        [idx[(s, policy)][f"{m}@30"] for s in seeds],
                        [idx[(s, "current")][f"{m}@30"] for s in seeds],
                        rng,
                    )
                    for m in ("latent_found", "auc", "latent_auc", "hits")
                }
            out[f"{kind}|{policy}"] = e
    return out


# ---- 실험 E: 인상(Perception) 경유와 분야 넘는 전이 --------------------------------------
KINDS_E: tuple[str, ...] = ("perc", "attr", "region")
E_TARGETS: tuple[str, ...] = ("interface", "architecture", "poster_book")


def _perc_ids(release: Release) -> list[str]:
    return [a.id for a in release.attribute_infos if a.id.startswith("perception.")]


def perception_filled(release: Release) -> NDArray[np.float64]:
    """속성 → 인상 다리: 인상 값이 없는 이미지는 계측 속성에서 릿지로 예측해 채운 열 (참조 수 × 인상 수)."""
    key = "perc_filled"
    cache = release._cache  # noqa: SLF001
    if key in cache:
        return cache[key]  # type: ignore[no-any-return]
    m = release.centered_attributes()[:, release.measured_columns()]
    m = (m - m.mean(0)) / (m.std(0) + 1e-9)
    x = np.concatenate([m, np.ones((len(m), 1))], axis=1)
    out = []
    for pid in _perc_ids(release):
        v = release.attributes[:, release.attribute_column[pid]].astype(np.float64) - 0.5
        ok = ~np.isnan(v)
        w = np.linalg.solve(x[ok].T @ x[ok] + 1.0 * np.eye(x.shape[1]), x[ok].T @ v[ok])
        out.append(np.where(ok, v, x @ w))
    arr = np.stack(out, axis=1)
    cache[key] = arr
    return arr


def perc_user(release: Release, seed: int, idio: float = 0.3) -> PrdUser:
    rng = np.random.default_rng(seed)
    pid = str(rng.choice(_perc_ids(release)))
    sign = float(rng.choice([-1.0, 1.0]))
    v = release.attributes[:, release.attribute_column[pid]].astype(np.float64) - 0.5
    ok = ~np.isnan(v)
    z = np.zeros(len(v))
    z[ok] = (v[ok] - v[ok].mean()) / (v[ok].std() + 1e-12)
    u = np.sqrt(1 - idio) * sign * z + np.sqrt(idio) * _idio(release, rng)
    pu = PrdUser(_from_utility(release, u, seed), [(pid, "high" if sign > 0 else "low")])
    pu.meta["known"] = ok.tolist()
    return pu


def _space_with(
    release: Release, extra: NDArray[np.float64], names: list[str], groups: tuple[str, ...]
) -> Any:
    from engine.hypothesis import FeatureSpace

    base = feature_space(release, groups) if groups else None
    cols = [extra / (extra.std(0, keepdims=True) + 1e-12)]
    nm, gr, pv = list(names), ["perception"] * len(names), [0.03] * len(names)
    if base is not None:
        cols.insert(0, base.phi)
        nm = list(base.names) + nm
        gr = list(base.groups) + gr
        pv = list(base.prior_var) + pv
    return FeatureSpace(tuple(nm), tuple(gr), np.concatenate(cols, axis=1), np.array(pv))


def run_e(path: str, kind: str, seed: int) -> list[dict[str, Any]] | None:
    """출발 분야에서만 평가하고(목표 분야 이미지는 하나도 보여주지 않음) 목표 분야의 취향을 맞히나."""
    release = _release(path)
    config = DEFAULT_CONFIG
    if kind == "perc":
        pu = perc_user(release, seed)
    elif kind == "attr":
        pu = feature_user(release, seed, k=int(np.random.default_rng(seed).integers(1, 3)))
    else:
        pu = region_user(release, config, seed)
        u = np.zeros(len(release.references))
        for r in pu.user.regions:
            u[list(r)] = 2.0
        pu.user.utility = u
    known = np.array(pu.meta.get("known", [True] * len(release.references)))
    util = np.asarray(pu.user.utility, dtype=np.float64)
    liked = np.zeros(len(release.references), dtype=bool)
    for r in pu.user.regions:
        liked[list(r)] = True
    spaces = {
        "featgp": feature_space(release),
        "attr_only": feature_space(release, ("attribute",)),
        "perc_only": feature_space(release, ("perception",)),
        "perc_bridge": _space_with(
            release, perception_filled(release), [f"{p}~" for p in _perc_ids(release)], ()
        ),
        "feat_bridge": _space_with(
            release, perception_filled(release), [f"{p}~" for p in _perc_ids(release)], ("attribute", "style")
        ),
    }
    rows = []
    for target in E_TARGETS:
        tmask = (release.strata == target) & known
        if liked[tmask].sum() < 2 or (~liked[tmask]).sum() < 2:
            continue
        excl = tuple(release.references[i].id for i in np.nonzero(release.strata == target)[0].tolist())
        pu.user.rng = np.random.default_rng(seed + 7919)
        res = run_session(
            release,
            pu.user,
            config,
            policy="engine",
            max_ratings=30,
            seed=seed,
            track_found=False,
            exclude=excl,
        )
        rows_t = np.nonzero(tmask)[0]
        out: dict[str, Any] = {
            "kind": kind,
            "seed": seed,
            "target": target,
            "truth": pu.truth,
            "n_target": int(len(rows_t)),
            "base_rate": float(liked[rows_t].mean()),
        }
        mus = {"gp": fit(release, res.responses, config).mu}
        evid = {}
        from engine.hypothesis import FeatureSpace

        n_ref = len(release.references)
        spaces["image_only"] = FeatureSpace((), (), np.zeros((n_ref, 0)), np.zeros(0))
        for name, sp in spaces.items():
            iv = 1.0 if name == "image_only" else 0.5
            h = fit_hypotheses(release, res.responses, config, sp, image_var=iv)
            mus[name] = h.mu
            evid[name] = h.loo_mse
        pick = min(("attr_only", "perc_only", "perc_bridge", "featgp", "image_only"), key=lambda n: evid[n])
        mus["layer_loo"] = mus[pick]
        out["layer_pick"] = pick
        for name, mu in mus.items():
            out[f"{name}.auc"] = auc(mu[rows_t], liked[rows_t])
            from eval.simulator.fair import spearman

            out[f"{name}.rho"] = spearman(mu[rows_t], util[rows_t])
        rows.append(out)
    return rows


def summarize_e(rows: list[dict[str, Any]]) -> dict[str, Any]:
    rng = np.random.default_rng(0)
    models = (
        "gp",
        "featgp",
        "attr_only",
        "perc_only",
        "perc_bridge",
        "feat_bridge",
        "image_only",
        "layer_loo",
    )
    out: dict[str, Any] = {}
    for kind in sorted({r["kind"] for r in rows}):
        for target in E_TARGETS + ("all",):
            rs = [r for r in rows if r["kind"] == kind and (target == "all" or r["target"] == target)]
            if not rs:
                continue
            e: dict[str, Any] = {"n": len(rs)}
            e["auc"] = {m: round(float(np.nanmean([r[f"{m}.auc"] for r in rs])), 4) for m in models}
            e["rho"] = {m: round(float(np.nanmean([r[f"{m}.rho"] for r in rs])), 4) for m in models}
            e["paired_auc_vs_gp"] = {
                m: paired_ci([r[f"{m}.auc"] for r in rs], [r["gp.auc"] for r in rs], rng) for m in models[1:]
            }
            picks = [r["layer_pick"] for r in rs]
            e["layer_picks"] = {p: picks.count(p) for p in sorted(set(picks))}
            out[f"{kind}|{target}"] = e
    return out


# ---- 실험 F: 분야별 조건부 취향 (공통 + 분야별) -----------------------------------------
KINDS_F: tuple[str, ...] = ("cond", "shared_attr")
F_CHECKS: tuple[int, ...] = (20, 40)


def cond_user(release: Release, seed: int, flip: bool = True, idio: float = 0.3) -> PrdUser:
    """속성 a를 어떤 갈래들에서는 높은 쪽, 나머지에서는 낮은 쪽으로 좋아함(PRD 19쪽: 웹은 절제, 게임은 장식)
    + 모든 분야에 공통인 속성 b. flip=False면 a도 공통."""
    rng = np.random.default_rng(seed)
    a, b = (str(x) for x in rng.choice(_measured_ids(release), size=2, replace=False))
    strata = sorted(set(release.strata.tolist()))
    plus = (
        set(str(x) for x in rng.choice(strata, size=len(strata) // 2, replace=False)) if flip else set(strata)
    )
    sign_d = np.array([1.0 if st in plus else -1.0 for st in release.strata])
    sb = float(rng.choice([-1.0, 1.0]))
    lin = _std(0.8 * sign_d * _zcol(release, a) + 0.5 * sb * _zcol(release, b))
    u = np.sqrt(1 - idio) * lin + np.sqrt(idio) * _idio(release, rng)
    pu = PrdUser(_from_utility(release, u, seed), [(b, "high" if sb > 0 else "low")])
    pu.meta.update({"a": a, "plus": sorted(plus), "b": b})
    return pu


def domain_space(release: Release, tau_int: float = 0.02) -> Any:
    """공통 특징 + (계측 속성 × 갈래) 상호작용. 상호작용 사전분산을 작게 두어 공통으로 먼저 설명하게 한다."""
    from engine.hypothesis import FeatureSpace

    key = f"domain_space:{tau_int}"
    cache = release._cache  # noqa: SLF001
    if key in cache:
        return cache[key]
    base = feature_space(release)
    cols, names = [], []
    for aid in _measured_ids(release):
        z = _zcol(release, aid)
        for st in sorted(set(release.strata.tolist())):
            m = (release.strata == st).astype(np.float64)
            cols.append(z * m)
            names.append(f"{aid}@{st}")
    phi = np.concatenate([base.phi, np.stack(cols, axis=1)], axis=1)
    fs = FeatureSpace(
        base.names + tuple(names),
        base.groups + tuple(["domain_specific"] * len(names)),
        phi,
        np.concatenate([base.prior_var, np.full(len(names), tau_int)]),
    )
    cache[key] = fs
    return fs


def _slope_signs(
    release: Release, mu: NDArray[np.float64], attr: str, rows: NDArray[np.int64]
) -> dict[str, float]:
    """갈래마다 예상 점수와 속성 a의 순위 상관 (모델이 배운 취향의 기울기)."""
    from eval.simulator.fair import spearman

    z = _zcol(release, attr)
    out = {}
    for st in sorted(set(release.strata.tolist())):
        r = rows[release.strata[rows] == st]
        if len(r) >= 10:
            out[st] = spearman(mu[r], z[r])
    return out


def run_f(path: str, kind: str, seed: int) -> dict[str, Any] | None:
    release = _release(path)
    config = DEFAULT_CONFIG
    pu = cond_user(release, seed, flip=(kind == "cond"))
    hold = holdout_rows(release)
    truth = np.zeros(len(release.references), dtype=bool)
    for r in pu.user.regions:
        truth[list(r)] = True
    excl = tuple(release.references[i].id for i in hold.tolist())
    res = run_session(
        release,
        pu.user,
        config,
        policy="engine",
        max_ratings=max(F_CHECKS),
        seed=seed,
        track_found=False,
        exclude=excl,
    )
    out: dict[str, Any] = {"kind": kind, "seed": seed, **pu.meta}
    shared, dom = feature_space(release), domain_space(release)
    plus = set(pu.meta["plus"])
    for t in F_CHECKS:
        pre = prefix(res.responses, t)
        shown = {release.ref_index[r.reference_id] for r in pre if r.reference_id}
        eval_rows = np.array(
            [i for i in range(len(release.references)) if i not in shown and release.displayable[i]]
        )
        mus = {
            "gp": fit(release, pre, config).mu,
            "shared": fit_hypotheses(release, pre, config, shared, image_var=0.5).mu,
            "hier": fit_hypotheses(release, pre, config, dom, image_var=0.5).mu,
        }
        for name, mu in mus.items():
            out[f"{name}.auc@{t}"] = auc(mu[hold], truth[hold])
            slopes = _slope_signs(release, mu, pu.meta["a"], eval_rows)
            want = {st: (1.0 if st in plus else -1.0) for st in slopes}
            ok = [np.sign(v) == want[st] and abs(v) >= 0.1 for st, v in slopes.items() if np.isfinite(v)]
            out[f"{name}.domain_sign@{t}"] = float(np.mean(ok)) if ok else float("nan")
        # 분야별로 다르다고 잘못 말하기: hier의 상호작용 근거가 큰(|z|≥1.5) 항 중 정답과 반대거나 공통 사용자인 것
        h = fit_hypotheses(release, pre, config, dom, image_var=0.5)
        claims = [(n, z) for n, z in zip(h.names, h.z, strict=True) if "@" in n and abs(z) >= 1.5]
        good = 0
        for n, z in claims:
            aid, st = n.split("@")
            if kind == "cond" and aid == pu.meta["a"]:
                good += int(np.sign(z) == (1.0 if st in plus else -1.0))
        out[f"hier.claims@{t}"] = float(len(claims))
        out[f"hier.good_claims@{t}"] = float(good)
    return out


def summarize_f(rows: list[dict[str, Any]]) -> dict[str, Any]:
    rng = np.random.default_rng(0)
    out: dict[str, Any] = {}
    for kind in sorted({r["kind"] for r in rows}):
        rs = [r for r in rows if r["kind"] == kind]
        e: dict[str, Any] = {"n": len(rs)}
        for t in F_CHECKS:
            e[f"@{t}"] = {
                f"{m}.{k}": round(float(np.nanmean([r[f"{m}.{k}@{t}"] for r in rs])), 3)
                for m in ("gp", "shared", "hier")
                for k in ("auc", "domain_sign")
            }
            e[f"@{t}"]["hier.claims"] = round(float(np.mean([r[f"hier.claims@{t}"] for r in rs])), 2)
            e[f"@{t}"]["hier.good_claims"] = round(
                float(np.mean([r[f"hier.good_claims@{t}"] for r in rs])), 2
            )
        t = max(F_CHECKS)
        e["paired@40"] = {
            f"{m} - gp {k}": paired_ci([r[f"{m}.{k}@{t}"] for r in rs], [r[f"gp.{k}@{t}"] for r in rs], rng)
            for m in ("shared", "hier")
            for k in ("auc", "domain_sign")
        }
        e["paired@40"]["hier - shared domain_sign"] = paired_ci(
            [r[f"hier.domain_sign@{t}"] for r in rs], [r[f"shared.domain_sign@{t}"] for r in rs], rng
        )
        e["paired@40"]["hier - shared auc"] = paired_ci(
            [r[f"hier.auc@{t}"] for r in rs], [r[f"shared.auc@{t}"] for r in rs], rng
        )
        out[kind] = e
    return out


# ---- 실험 G: 복수 취향 보존 (섞지 않기) ---------------------------------------------------
KINDS_G: tuple[str, ...] = ("mix_kinds", "two_regions")
G_ALPHAS: tuple[float, ...] = (1.0, 0.5, 0.0)  # 1.0 = 스타일 공간만(지금), 0.0 = 배운 특징만


def multi_taste_user(
    release: Release, config: EngineConfig, kind: str, seed: int
) -> tuple[VirtualUser, list[set[int]]]:
    rng = np.random.default_rng(seed)
    sim = release.sim64()
    thr = release.cluster_threshold(config.cluster_percentile)
    disp = np.nonzero(release.displayable)[0]
    tastes: list[set[int]] = []

    def region() -> set[int]:
        for _ in range(200):
            c = int(rng.choice(disp))
            r = set(np.nonzero(sim[c] >= thr)[0].tolist()) | {c}
            if 15 <= len(r) <= 250 and not any(r & t for t in tastes):
                return r
        return set()

    tastes.append(region())
    if kind == "two_regions":
        tastes.append(region())
    else:
        a = str(rng.choice(_measured_ids(release)))
        sgn = float(rng.choice([-1.0, 1.0]))
        z = sgn * _zcol(release, a)
        cut = np.quantile(z[disp], 0.9)
        tastes.append({int(i) for i in disp if z[i] >= cut} - tastes[0])
    tastes = [t for t in tastes if t]
    util = np.zeros(len(release.references))
    for t in tastes:
        util[list(t)] = 2.0
    return VirtualUser(centers=[], regions=tastes, dislike_attrs=[], seed=seed, utility=util), tastes


def personal_similarity(
    release: Release, space: Any, w: NDArray[np.float64], alpha: float
) -> tuple[NDArray[np.float64], float]:
    """스타일 공간과 '이 사람에게 중요한 특징' 공간을 alpha 대 1−alpha로 합친 코사인, 풀 85백분위 임계값."""
    style = release.style.astype(np.float64)
    style = style / (np.linalg.norm(style, axis=1, keepdims=True) + 1e-12)
    f = space.phi * np.sqrt(np.abs(w) / (np.abs(w).sum() + 1e-12))[None, :]
    f = f / (np.linalg.norm(f, axis=1, keepdims=True) + 1e-12)
    x = np.concatenate([np.sqrt(alpha) * style, np.sqrt(1 - alpha) * f], axis=1)
    sim = x @ x.T
    iu = np.triu_indices(len(sim), 1)
    return sim, float(np.percentile(sim[iu], 85.0))


def run_g(path: str, kind: str, seed: int) -> dict[str, Any] | None:
    from engine.cluster import _groups_from_items
    from engine.session import like_thresholds
    from eval.simulator.core import adjusted_rand

    release = _release(path)
    config = DEFAULT_CONFIG
    user, tastes = multi_taste_user(release, config, kind, seed)
    if len(tastes) < 2:
        return None
    hold = holdout_rows(release)
    excl = tuple(release.references[i].id for i in hold.tolist())
    res = run_session(
        release, user, config, policy="engine", max_ratings=40, seed=seed, track_found=False, exclude=excl
    )
    ratings = {
        release.ref_index[r.reference_id]: r.rating
        for r in res.responses
        if r.kind == "rating" and r.reference_id and r.rating is not None
    }
    up, _ = like_thresholds({k: (int(v), "") for k, v in ratings.items()}, config)
    liked = sorted(r for r, v in ratings.items() if v >= up)
    label = {}
    for r in liked:
        owners = [i for i, t in enumerate(tastes) if r in t]
        if len(owners) == 1:
            label[r] = owners[0]
    rows = [r for r in liked if r in label]
    if len(rows) < 4:
        return None
    space = feature_space(release)
    h = fit_hypotheses(release, res.responses, config, space, image_var=0.5)
    out: dict[str, Any] = {
        "kind": kind,
        "seed": seed,
        "liked": len(rows),
        "tastes_liked": int(len({label[r] for r in rows})),
    }
    for alpha in G_ALPHAS:
        if alpha == 1.0:
            sim, thr = release.sim64(), release.cluster_threshold(config.cluster_percentile)
        else:
            sim, thr = personal_similarity(release, space, h.w_mean, alpha)
        groups = _groups_from_items(sim, rows, [1] * len(rows), thr)
        lab_c = np.zeros(len(rows), dtype=np.int64)
        for gi, g in enumerate(groups):
            for r in g:
                lab_c[rows.index(r)] = gi
        lab_t = np.array([label[r] for r in rows])
        big = [g for g in groups if len(g) >= config.cluster_min_size]
        mixed = 0
        majority: set[int] = set()
        for g in big:
            cnt = np.bincount([label[r] for r in g], minlength=len(tastes))
            share = cnt.max() / cnt.sum()
            mixed += int(share < 0.75)
            if share >= 0.75:
                majority.add(int(cnt.argmax()))
        eligible = {
            t for t in range(len(tastes)) if sum(1 for r in rows if label[r] == t) >= config.cluster_min_size
        }
        key = f"a{alpha}"
        out[f"{key}.ari"] = adjusted_rand(lab_c, lab_t)
        out[f"{key}.clusters"] = float(len(big))
        out[f"{key}.mixed_share"] = mixed / len(big) if big else float("nan")
        out[f"{key}.recovered"] = len(majority & eligible) / len(eligible) if eligible else float("nan")
    return out


def summarize_g(rows: list[dict[str, Any]]) -> dict[str, Any]:
    rng = np.random.default_rng(0)
    out: dict[str, Any] = {}
    for kind in sorted({r["kind"] for r in rows}):
        rs = [r for r in rows if r["kind"] == kind]
        e: dict[str, Any] = {"n": len(rs), "liked": round(float(np.mean([r["liked"] for r in rs])), 1)}
        for alpha in G_ALPHAS:
            k = f"a{alpha}"
            e[k] = {
                m: round(float(np.nanmean([r[f"{k}.{m}"] for r in rs])), 3)
                for m in ("ari", "clusters", "mixed_share", "recovered")
            }
        for alpha in G_ALPHAS[1:]:
            k = f"a{alpha}"
            e[f"{k} - a1.0"] = {
                m: paired_ci([r[f"{k}.{m}"] for r in rs], [r[f"a1.0.{m}"] for r in rs], rng)
                for m in ("ari", "recovered", "mixed_share")
            }
        out[kind] = e
    return out


EXPERIMENTS = {
    "A": (run_a, summarize_a, KINDS_A),
    "B": (run_b, summarize_b, KINDS_A),
    "C": (run_c, summarize_c, KINDS_C),
    "D": (run_d, summarize_d, KINDS_D),
    "E": (run_e, summarize_e, KINDS_E),
    "F": (run_f, summarize_f, KINDS_F),
    "G": (run_g, summarize_g, KINDS_G),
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
