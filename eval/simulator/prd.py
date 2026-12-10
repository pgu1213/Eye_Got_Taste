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


# ---- 실험 H: 취향(군집)별 특징 가설 ------------------------------------------------------
KINDS_H: tuple[str, ...] = ("memphis", "opp", "partial", "disjoint", "single")
H_CHECKS: tuple[int, ...] = (20, 40, 60)
H_METHODS: tuple[str, ...] = (
    "global",
    "indep_all",
    "indep_near",
    "indep_soft",
    "hier",
    "soft_pos",
    "em",
    "oracle",
    "indep_split",
    "hier_split",
    "merge0",
    "merge5",
    "mergex6",
    "mergex7",
)
MERGE_TAU = {"merge0": 0.0, "merge5": 0.5}
MERGE_X = {"mergex6": 0.6, "mergex7": 0.7}
SOFT_T = 0.05  # 군집 평균 코사인에 쓰는 소프트맥스 온도
MEMPHIS = (
    [("attr.color.chroma", -1.0), ("attr.composition.symmetry", 1.0), ("attr.form.density", -1.0)],
    [("attr.color.chroma", 1.0), ("attr.composition.symmetry", -1.0), ("attr.form.density", 1.0)],
)


def taste_specs(release: Release, kind: str, seed: int) -> list[list[tuple[str, float]]]:
    rng = np.random.default_rng(seed)
    ids = _measured_ids(release)
    if kind == "memphis":
        return [list(t) for t in MEMPHIS]
    a, b, c, d = (str(x) for x in rng.choice(ids, size=4, replace=False))
    sa, sb, sc, sd = (float(x) for x in rng.choice([-1.0, 1.0], size=4))
    if kind == "opp":
        return [[(a, sa), (b, sb)], [(a, -sa), (b, -sb)]]
    if kind == "partial":
        return [[(a, sa), (b, sb)], [(a, sa), (b, -sb)]]
    if kind == "disjoint":
        return [[(a, sa), (b, sb)], [(c, sc), (d, sd)]]
    if kind == "single":
        return [[(a, sa), (b, sb)]]
    raise ValueError(kind)


def taste_user(
    release: Release, kind: str, seed: int, idio: float = 0.3
) -> tuple[PrdUser, list[list[tuple[str, str]]], NDArray[np.int64]]:
    """여러 취향 = 취향마다 선형 효용의 최댓값. 반대 극 취향이면 한 모델에서 가중치가 상쇄된다."""
    specs = taste_specs(release, kind, seed)
    rng = np.random.default_rng(seed + 1)
    us = np.stack([_std(sum(s * _zcol(release, a) for a, s in sp)) for sp in specs])
    u = np.sqrt(1 - idio) * us.max(axis=0) + np.sqrt(idio) * _idio(release, rng)
    truths = [[(a, "high" if s > 0 else "low") for a, s in sp] for sp in specs]
    flat = sorted({t for tr in truths for t in tr})
    return PrdUser(_from_utility(release, u, seed), flat), truths, us.argmax(axis=0)


def _rating_obs(release: Release, responses: list[Response], config: EngineConfig) -> list[tuple[int, float]]:
    from engine.preference import observations

    rows, y = observations(release, responses, config)
    return list(zip(rows.tolist(), y.tolist(), strict=True))


def _ctx_affinity(cos: NDArray[np.float64], row: int, groups: list[list[int]]) -> NDArray[np.float64]:
    """row와 각 군집의 평균 코사인 (자기 자신 제외)."""
    out = np.zeros(len(groups))
    for c, g in enumerate(groups):
        others = [r for r in g if r != row]
        out[c] = float(cos[row, others].mean()) if others else -1.0
    return out


def _softmax(x: NDArray[np.float64], t: float) -> NDArray[np.float64]:
    e = np.exp((x - x.max()) / t)
    return e / e.sum()


def context_obs(
    obs: list[tuple[int, float]],
    pos_ctx: dict[int, NDArray[np.float64]],
    neg_ctx: dict[int, NDArray[np.float64]],
    noise: float,
    min_w: float = 0.05,
) -> list[Any]:
    """관측을 맥락 가중치대로 복사. 가중치 π인 복사본은 잡음 분산 noise/π (π가 작으면 뺀다)."""
    from engine.hypothesis import ContextObs

    out = []
    for r, y in obs:
        wts = pos_ctx.get(r, neg_ctx.get(r))
        if wts is None:
            continue
        for c, w in enumerate(wts.tolist()):
            if w > 0 and w >= min_w:
                out.append(ContextObs({r: 1.0}, y, noise / w, c))
    return out


def _judge(claims: list[tuple[str, str]], truths: list[list[tuple[str, str]]], k: int) -> dict[str, float]:
    """맥락의 주 취향 k 기준으로 주장 판정. cross=다른 취향의 정답, opposite=같은 특징 반대 극."""
    mine = set(truths[k])
    others = {t for j, tr in enumerate(truths) if j != k for t in tr} - mine
    tp = sum(1 for c in claims if c in mine)
    cross = sum(1 for c in claims if c in others)
    flip = {(n, "low" if p == "high" else "high") for n, p in mine}
    opp = sum(1 for c in claims if c in flip and c not in others)
    anyt = sum(1 for c in claims if c in mine | others)
    return {
        "n": float(len(claims)),
        "tp": float(tp),
        "cross": float(cross),
        "opposite": float(opp),
        "wrong": float(len(claims) - tp),
        "any": float(anyt),
    }


def merge_contexts(
    release: Release,
    space: Any,
    obs: list[tuple[int, float]],
    assign0: dict[int, int],
    negs: list[int],
    config: EngineConfig,
    tau: float,
) -> tuple[Any, dict[int, int]]:
    """군집마다 독립 모델을 맞추고, 특징 근거 벡터 z의 코사인이 tau보다 큰 두 군집을 합치기를 반복."""
    from engine.hypothesis import fit_contexts

    assign = dict(assign0)
    while True:
        used = sorted(set(assign.values()))
        remap = {c: i for i, c in enumerate(used)}
        assign = {r: remap[c] for r, c in assign.items()}
        k = len(used)
        eye = np.eye(k)
        fr = fit_contexts(
            release,
            space,
            context_obs(
                obs, {r: eye[c] for r, c in assign.items()}, {r: np.ones(k) for r in negs}, config.noise_var
            ),
            k,
            config,
        )
        if k < 2:
            return fr, assign
        z = fr.z / (np.linalg.norm(fr.z, axis=1, keepdims=True) + 1e-12)
        cs = z @ z.T
        np.fill_diagonal(cs, -np.inf)
        i, j = np.unravel_index(int(np.argmax(cs)), cs.shape)
        if cs[i, j] <= tau:
            return fr, assign
        assign = {r: (int(min(i, j)) if c in (i, j) else c) for r, c in assign.items()}


def merge_cross(
    release: Release,
    space: Any,
    obs: list[tuple[int, float]],
    assign0: dict[int, int],
    negs: list[int],
    config: EngineConfig,
    thr: float,
) -> tuple[Any, dict[int, int]]:
    """교차 설명 검사: 군집 i의 특징 모델(φ·w_i)이 군집 j의 좋아요를 싫어요보다 높게 보고(AUC),
    j의 모델도 i에 대해 그렇다면(둘 다 thr 이상) 같은 취향으로 합친다. 가장 높은 쌍부터 하나씩."""
    from engine.hypothesis import fit_contexts

    assign = dict(assign0)
    while True:
        used = sorted(set(assign.values()))
        remap = {c: i for i, c in enumerate(used)}
        assign = {r: remap[c] for r, c in assign.items()}
        k = len(used)
        eye = np.eye(k)
        fr = fit_contexts(
            release,
            space,
            context_obs(
                obs, {r: eye[c] for r, c in assign.items()}, {r: np.ones(k) for r in negs}, config.noise_var
            ),
            k,
            config,
        )
        if k < 2 or not negs:
            return fr, assign
        score = space.phi @ fr.w_mean.T  # (참조, 맥락)
        best, pair = thr, None
        for i in range(k):
            for j in range(i + 1, k):
                pi = [r for r, c in assign.items() if c == i]
                pj = [r for r, c in assign.items() if c == j]
                lab_j = np.r_[np.ones(len(pj)), np.zeros(len(negs))]
                lab_i = np.r_[np.ones(len(pi)), np.zeros(len(negs))]
                a_ij = auc(np.r_[score[pj, i], score[negs, i]], lab_j.astype(bool))
                a_ji = auc(np.r_[score[pi, j], score[negs, j]], lab_i.astype(bool))
                m = min(a_ij, a_ji)
                if m >= best:
                    best, pair = m, (i, j)
        if pair is None:
            return fr, assign
        i, j = pair
        assign = {r: (i if c == j else c) for r, c in assign.items()}


def run_h(path: str, kind: str, seed: int) -> dict[str, Any] | None:
    from engine.hypothesis import fit_contexts

    release = _release(path)
    config = DEFAULT_CONFIG
    pu, truths, label = taste_user(release, kind, seed)
    user = pu.user
    hold = holdout_rows(release)
    truth_liked = np.zeros(len(release.references), dtype=bool)
    truth_liked[list(user.regions[0])] = True
    if truth_liked[hold].sum() == 0:
        return None
    excl = tuple(release.references[i].id for i in hold.tolist())
    res = run_session(
        release,
        user,
        config,
        policy="engine",
        max_ratings=max(H_CHECKS),
        seed=seed,
        track_found=False,
        exclude=excl,
    )
    space = feature_space(release)
    cos = release.cosine()
    ms = config.cluster_min_size
    out: dict[str, Any] = {"kind": kind, "seed": seed, "truths": truths}
    for t in H_CHECKS:
        pre = prefix(res.responses, t)
        a = analyze(release, pre, config)
        obs = _rating_obs(release, pre, config)
        rated = [r for r, _ in obs]
        liked = [r for r in a.liked if r in set(rated)]
        groups = [list(g.rows) for g in a.like_groups if len(g.rows) >= ms]
        if not groups and liked:
            groups = [liked]
        k_ctx = max(1, len(groups))
        style_of: dict[int, int] = {}
        for c, g in enumerate(groups):
            for r in g:
                style_of[r] = c
        for r in liked:
            if r not in style_of:
                style_of[r] = int(np.argmax(_ctx_affinity(cos, r, groups))) if groups else 0
        negs = [r for r in rated if r not in style_of]
        one = lambda c, k: np.eye(k)[c]  # noqa: E731
        neg_all = {r: np.ones(k_ctx) for r in negs}
        neg_near = (
            {r: one(int(np.argmax(_ctx_affinity(cos, r, groups))), k_ctx) for r in negs}
            if groups
            else neg_all
        )
        neg_soft = {r: _softmax(_ctx_affinity(cos, r, groups), SOFT_T) for r in negs} if groups else neg_all
        pos_hard = {r: one(c, k_ctx) for r, c in style_of.items()}
        pos_soft = (
            {r: _softmax(_ctx_affinity(cos, r, groups), SOFT_T) for r in style_of} if groups else pos_hard
        )
        # 정답 취향 배정 (상한)
        olabels = sorted({int(label[r]) for r in style_of})
        omap = {lab: i for i, lab in enumerate(olabels)}
        pos_oracle = {r: one(omap[int(label[r])], len(olabels)) for r in style_of}
        nv = config.noise_var
        fits: dict[str, Any] = {}
        member: dict[str, dict[int, int]] = {}
        fits["global"] = fit_contexts(
            release, space, context_obs(obs, {}, {r: np.ones(1) for r in rated}, nv), 1, config
        )
        member["global"] = {r: 0 for r in style_of}
        for name, pos, neg, sh in (
            ("indep_all", pos_hard, neg_all, 0.0),
            ("indep_near", pos_hard, neg_near, 0.0),
            ("indep_soft", pos_hard, neg_soft, 0.0),
            ("hier", pos_hard, neg_all, 0.5),
            ("soft_pos", pos_soft, neg_all, 0.0),
            ("indep_split", pos_hard, {r: w / k_ctx for r, w in neg_all.items()}, 0.0),
            ("hier_split", pos_hard, {r: w / k_ctx for r, w in neg_all.items()}, 0.5),
        ):
            fits[name] = fit_contexts(
                release, space, context_obs(obs, pos, neg, nv, min_w=0.0), k_ctx, config, shared=sh
            )
            member[name] = {r: int(np.argmax(w)) for r, w in pos.items()}
        # em: 특징 모델의 맞음으로 다시 배정 (φ·w_c가 가장 큰 맥락), 3번
        assign = dict(style_of)
        for _ in range(3):
            used = sorted(set(assign.values()))
            remap = {c: i for i, c in enumerate(used)}
            assign = {r: remap[c] for r, c in assign.items()}
            k_em = len(used)
            fr = fit_contexts(
                release,
                space,
                context_obs(
                    obs, {r: one(c, k_em) for r, c in assign.items()}, {r: np.ones(k_em) for r in negs}, nv
                ),
                k_em,
                config,
            )
            new = {r: int(np.argmax(space.phi[r] @ fr.w_mean.T)) for r in assign}
            if new == assign:
                break
            assign = new
        used = sorted(set(assign.values()))
        remap = {c: i for i, c in enumerate(used)}
        assign = {r: remap[c] for r, c in assign.items()}
        k_em = len(used)
        fits["em"] = fit_contexts(
            release,
            space,
            context_obs(
                obs, {r: one(c, k_em) for r, c in assign.items()}, {r: np.ones(k_em) for r in negs}, nv
            ),
            k_em,
            config,
        )
        member["em"] = assign
        # merge: 설명(특징 z)이 같은 방향인 군집끼리 합친다 (반대 방향은 남긴다)
        for name, tau in MERGE_TAU.items():
            fr, assign = merge_contexts(release, space, obs, style_of, negs, config, tau)
            fits[name] = fr
            member[name] = assign
        for name, thr_x in MERGE_X.items():
            fr, assign = merge_cross(release, space, obs, style_of, negs, config, thr_x)
            fits[name] = fr
            member[name] = assign
        fits["oracle"] = fit_contexts(
            release,
            space,
            context_obs(obs, pos_oracle, {r: np.ones(len(olabels)) for r in negs}, nv),
            len(olabels),
            config,
        )
        member["oracle"] = {r: int(np.argmax(w)) for r, w in pos_oracle.items()}
        out[f"n_ctx@{t}"] = k_ctx
        out[f"liked@{t}"] = len(style_of)
        n_taste = len(truths)
        counts = (
            np.bincount([int(label[r]) for r in style_of], minlength=n_taste)
            if style_of
            else np.zeros(n_taste)
        )
        eligible = [k for k in range(n_taste) if counts[k] >= ms]
        out[f"eligible@{t}"] = len(eligible)
        out[f"gp.auc@{t}"] = auc(fit(release, pre, config).mu[hold], truth_liked[hold])
        for name, fr in fits.items():
            mem = member[name]
            n_c = fr.z.shape[0]
            ctx_rows = [[r for r, c in mem.items() if c == cc] for cc in range(n_c)]
            out[f"{name}.auc@{t}"] = auc(fr.mu.max(axis=0)[hold], truth_liked[hold])
            maj = [
                int(np.bincount([int(label[r]) for r in rows_c], minlength=n_taste).argmax())
                if rows_c
                else -1
                for rows_c in ctx_rows
            ]
            purity = [
                float(np.bincount([int(label[r]) for r in rows_c], minlength=n_taste).max() / len(rows_c))
                for rows_c in ctx_rows
                if rows_c
            ]
            out[f"{name}.purity@{t}"] = float(np.mean(purity)) if purity else float("nan")
            # 취향별: 그 취향 이미지를 가장 많이 담은 맥락의 설명
            rec, sep, rauc = [], set(), []
            for thr in THRESHOLDS:
                out[f"{name}.taste_tp@{thr}@{t}"] = 0.0
            for k in eligible:
                best = max(range(n_c), key=lambda cc: sum(1 for r in ctx_rows[cc] if label[r] == k))
                sep.add(best)
                ranked = fr.ranked(best)
                top = {(nm, p) for nm, p, _ in ranked[: len(truths[k])]}
                rec.append(len(top & set(truths[k])) / len(truths[k]))
                zc = fr.z[best]
                tcols = {space.names.index(nm): (1.0 if p == "high" else -1.0) for nm, p in truths[k]}
                others = np.abs(np.delete(zc, list(tcols)))
                rauc.append(float(np.mean([np.mean(others < s * zc[j]) for j, s in tcols.items()])))
                for thr in THRESHOLDS:
                    conf = {(nm, p) for nm, p, z in ranked if abs(z) >= thr}
                    out[f"{name}.taste_tp@{thr}@{t}"] += len(conf & set(truths[k]))
            out[f"{name}.recall@{t}"] = float(np.mean(rec)) if rec else float("nan")
            out[f"{name}.rank_auc@{t}"] = float(np.mean(rauc)) if rauc else float("nan")
            out[f"{name}.separated@{t}"] = (
                float(len(sep) == len(eligible)) if len(eligible) >= 2 else float("nan")
            )
            for thr in THRESHOLDS:
                agg = {"n": 0.0, "tp": 0.0, "cross": 0.0, "opposite": 0.0, "wrong": 0.0, "any": 0.0}
                silent = 0
                sizes = []
                for cc in range(n_c):
                    if maj[cc] < 0:
                        continue
                    claims = [(nm, p) for nm, p, z in fr.ranked(cc) if abs(z) >= thr]
                    j = _judge(claims, truths, maj[cc])
                    for kk in agg:
                        agg[kk] += j[kk]
                    silent += int(not claims)
                    sizes.append((len(ctx_rows[cc]), j["n"], j["wrong"]))
                for kk, v in agg.items():
                    out[f"{name}.{kk}@{thr}@{t}"] = v
                out[f"{name}.silent@{thr}@{t}"] = silent
                out[f"{name}.ctx@{thr}@{t}"] = sizes
        out[f"truth_n@{t}"] = float(sum(len(truths[k]) for k in eligible))
    return out


def summarize_h(rows: list[dict[str, Any]]) -> dict[str, Any]:
    rng = np.random.default_rng(0)
    out: dict[str, Any] = {}
    for kind in sorted({r["kind"] for r in rows}):
        rs = [r for r in rows if r["kind"] == kind]
        e: dict[str, Any] = {"n": len(rs)}
        for t in H_CHECKS:
            et: dict[str, Any] = {
                "n_ctx": round(float(np.mean([r[f"n_ctx@{t}"] for r in rs])), 2),
                "eligible_tastes": round(float(np.mean([r[f"eligible@{t}"] for r in rs])), 2),
                "gp.auc": round(float(np.nanmean([r[f"gp.auc@{t}"] for r in rs])), 3),
            }
            for m in H_METHODS:
                em: dict[str, Any] = {
                    k: round(float(np.nanmean([r[f"{m}.{k}@{t}"] for r in rs])), 3)
                    for k in ("auc", "recall", "rank_auc", "purity", "separated")
                }
                for thr in THRESHOLDS:
                    n = sum(r[f"{m}.n@{thr}@{t}"] for r in rs)
                    s = {
                        k: sum(r[f"{m}.{k}@{thr}@{t}"] for r in rs)
                        for k in ("tp", "cross", "opposite", "wrong", "any")
                    }
                    tr = sum(r[f"truth_n@{t}"] for r in rs)
                    em[f"@{thr}"] = {
                        "claims_per_user": round(n / len(rs), 2),
                        "precision": round(s["tp"] / n, 3) if n else None,
                        "any_taste_precision": round(s["any"] / n, 3) if n else None,
                        "wrong_per_user": round(s["wrong"] / len(rs), 2),
                        "cross_per_user": round(s["cross"] / len(rs), 2),
                        "opposite_per_user": round(s["opposite"] / len(rs), 2),
                        "taste_recall": round(sum(r[f"{m}.taste_tp@{thr}@{t}"] for r in rs) / tr, 3)
                        if tr
                        else None,
                        "silent_ctx_per_user": round(
                            float(np.mean([r[f"{m}.silent@{thr}@{t}"] for r in rs])), 2
                        ),
                    }
                et[m] = em
            e[f"@{t}"] = et
        t = max(H_CHECKS)
        e[f"paired@{t}"] = {}
        for m in H_METHODS[1:]:
            for base in ("global", "indep_all"):
                if m == base:
                    continue
                e[f"paired@{t}"][f"{m} - {base}"] = {
                    "recall": paired_ci(
                        [r[f"{m}.recall@{t}"] for r in rs], [r[f"{base}.recall@{t}"] for r in rs], rng
                    ),
                    "rank_auc": paired_ci(
                        [r[f"{m}.rank_auc@{t}"] for r in rs], [r[f"{base}.rank_auc@{t}"] for r in rs], rng
                    ),
                    "tp@1.5": paired_ci(
                        [r[f"{m}.taste_tp@1.5@{t}"] for r in rs],
                        [r[f"{base}.taste_tp@1.5@{t}"] for r in rs],
                        rng,
                    ),
                    "wrong@1.5": paired_ci(
                        [r[f"{m}.wrong@1.5@{t}"] for r in rs], [r[f"{base}.wrong@1.5@{t}"] for r in rs], rng
                    ),
                    "auc": paired_ci(
                        [r[f"{m}.auc@{t}"] for r in rs], [r[f"{base}.auc@{t}"] for r in rs], rng
                    ),
                }
        # 과적합: 맥락 크기별 주장 수와 잘못된 주장 비율 (1.5, 마지막 지점)
        buckets: dict[str, list[tuple[float, float]]] = {}
        for m in ("indep_all", "hier", "indep_split", "hier_split", "oracle"):
            for r in rs:
                for size, n, wrong in r[f"{m}.ctx@1.5@{t}"]:
                    b = "1-3" if size <= 3 else ("4-6" if size <= 6 else "7+")
                    buckets.setdefault(f"{m}:{b}", []).append((n, wrong))
        e["by_ctx_size@1.5"] = {
            k: {
                "ctx": len(v),
                "claims_per_ctx": round(float(np.mean([a for a, _ in v])), 2),
                "wrong_per_ctx": round(float(np.mean([b for _, b in v])), 2),
            }
            for k, v in sorted(buckets.items())
        }
        out[kind] = e
    return out


# ---- 실험 H2: 취향별 비교 질문과 그 답의 연결 ------------------------------------------------
H2_PAIR_AT: tuple[int, ...] = (16, 18, 20, 22, 24, 26, 28, 30, 32, 34, 36, 38)
H2_POLICIES: tuple[str, ...] = ("none", "gB", "g", "c")
H2_MODELS: tuple[str, ...] = ("global", "ctx_near", "ctx_all", "ctx_drop", "oracle_near")
NEAR_N = 40


def _single_obs(
    obs: list[tuple[dict[int, float], float, float]],
) -> tuple[NDArray[np.int64], NDArray[np.float64], NDArray[np.float64], NDArray[np.float64]]:
    u = sorted({r for c, _, _ in obs for r in c})
    col = {r: j for j, r in enumerate(u)}
    h = np.zeros((len(obs), len(u)))
    for i, (c, _, _) in enumerate(obs):
        for r, v in c.items():
            h[i, col[r]] = v
    return (
        np.array(u, dtype=np.int64),
        h,
        np.array([y for _, y, _ in obs]),
        np.array([n for _, _, n in obs]),
    )


def pair_gain(
    release: Release,
    space: Any,
    obs: list[tuple[dict[int, float], float, float]],
    a_rows: NDArray[np.int64],
    b_rows: NDArray[np.int64],
    config: EngineConfig,
    image_var: float = 0.5,
    top: int = 5,
) -> NDArray[np.float64]:
    """한 맥락의 관측으로 본 후보 쌍 점수: 근거 상위 top 특징 가중치의 사후분산이 줄어드는 비율의 합."""
    sc = space.cov()
    d_phi = space.phi[a_rows] - space.phi[b_rows]
    k0 = release.base_kernel(config.length_scale)
    cov_wd = sc @ d_phi.T
    var_d = np.sum((d_phi @ sc) * d_phi, axis=1) + image_var * (
        k0[a_rows, a_rows] + k0[b_rows, b_rows] - 2 * k0[a_rows, b_rows]
    )
    w_mean = np.zeros(len(sc))
    w_var = np.diag(sc).copy()
    if obs:
        u, h, y, noise = _single_obs(obs)
        phi_u = space.phi[u]
        k_uu = phi_u @ sc @ phi_u.T + image_var * k0[np.ix_(u, u)]
        k_ud = phi_u @ sc @ d_phi.T + image_var * (k0[np.ix_(u, a_rows)] - k0[np.ix_(u, b_rows)])
        c = h @ k_uu @ h.T + np.diag(noise)
        chol = np.linalg.cholesky(c + 1e-9 * np.eye(len(y)))
        q = np.linalg.solve(chol, h @ k_ud)
        g = np.linalg.solve(chol, h @ phi_u @ sc)
        cov_wd = cov_wd - g.T @ q
        var_d = var_d - np.sum(q * q, axis=0)
        w_mean = g.T @ np.linalg.solve(chol, y)
        w_var = np.maximum(w_var - np.sum(g * g, axis=0), 1e-12)
    order = np.argsort(-np.abs(w_mean / np.sqrt(w_var)), kind="stable")[:top]
    gain = (cov_wd[order] ** 2) / (
        (np.maximum(var_d, 1e-9) + config.pair_noise)[None, :] * w_var[order][:, None]
    )
    return gain.sum(axis=0)


def _pair_obs(
    release: Release, responses: list[Response], rated: set[int], config: EngineConfig
) -> list[tuple[str, dict[int, float], float, float]]:
    """비교 응답 → (쌍 id, 계수, 값, 잡음). 모르겠음은 차이 0, 잡음 0.5 (실험 A~G와 같다)."""
    latest: dict[str, str] = {}
    for r in responses:
        if r.kind == "pair" and r.pair_id is not None and r.choice is not None:
            latest[r.pair_id] = r.choice
    out: list[tuple[str, dict[int, float], float, float]] = []
    for pid, ch in sorted(latest.items()):
        p = release.pair_index.get(pid)
        if p is None:
            continue
        ra, rb = release.ref_index[p.a], release.ref_index[p.b]
        if ch in ("a", "b"):
            w, lose = (ra, rb) if ch == "a" else (rb, ra)
            out.append((pid, {w: 1.0, lose: -1.0}, config.pair_diff, config.pair_noise))
        elif ch in ("both", "neither"):
            v = config.pair_point if ch == "both" else -config.pair_point
            for row in (ra, rb):
                if row not in rated:
                    out.append((pid, {row: 1.0}, v, config.pair_noise))
        elif ch == "unsure":
            out.append((pid, {ra: 1.0, rb: -1.0}, 0.0, 0.5))
    return out


def _contexts(
    release: Release, responses: list[Response], config: EngineConfig, cos: NDArray[np.float64]
) -> tuple[list[tuple[int, float]], dict[int, int], list[list[int]], list[int]]:
    a = analyze(release, responses, config)
    obs = _rating_obs(release, responses, config)
    rated = {r for r, _ in obs}
    liked = [r for r in a.liked if r in rated]
    groups = [list(g.rows) for g in a.like_groups if len(g.rows) >= config.cluster_min_size]
    if not groups and liked:
        groups = [liked]
    style_of: dict[int, int] = {}
    for c, g in enumerate(groups):
        for r in g:
            style_of[r] = c
    for r in liked:
        if r not in style_of:
            style_of[r] = int(np.argmax(_ctx_affinity(cos, r, groups))) if groups else 0
    negs = [r for r in rated if r not in style_of]
    return obs, style_of, groups, negs


def _nearest_ctx(cos: NDArray[np.float64], rows: list[int], groups: list[list[int]]) -> int:
    if not groups:
        return 0
    return int(np.argmax(sum(_ctx_affinity(cos, r, groups) for r in rows)))


def _gen_pair(
    release: Release,
    space: Any,
    obs: list[tuple[dict[int, float], float, float]],
    members: list[int],
    ok: NDArray[np.bool_],
    shown: set[tuple[int, int]],
    config: EngineConfig,
    cos: NDArray[np.float64],
) -> Any:
    from engine.types import Pair

    aff = cos[:, members].mean(axis=1)
    aff[~ok] = -np.inf
    near = np.argsort(-aff)[:NEAR_N]
    near = near[np.isfinite(aff[near])]
    if len(near) < 2:
        return None
    ia, ib = np.triu_indices(len(near), 1)
    a_rows, b_rows = near[ia], near[ib]
    keep = np.array([(int(x), int(y)) not in shown for x, y in zip(a_rows, b_rows, strict=True)])
    a_rows, b_rows = a_rows[keep], b_rows[keep]
    if len(a_rows) == 0:
        return None
    j = int(np.argmax(pair_gain(release, space, obs, a_rows, b_rows, config)))
    a, b = int(a_rows[j]), int(b_rows[j])
    shown.add((a, b))
    pid = f"gen:{a}:{b}"
    p = Pair(pid, release.references[a].id, release.references[b].id, "gen", 1.0, float(1 - cos[a, b]), "gen")
    release.pair_index.setdefault(pid, p)
    return p


def session_h2(
    release: Release,
    pu: PrdUser,
    config: EngineConfig,
    hold: NDArray[np.int64],
    seed: int,
    policy: str,
    space: Any,
) -> list[Response]:
    import dataclasses

    from engine.hypothesis import choose_hypothesis_pair
    from engine.session import compute_next
    from engine.types import NextItem, SessionContext

    cfg = dataclasses.replace(config, pair_max=0)
    excl = frozenset(release.references[i].id for i in hold.tolist())
    ctx = SessionContext(
        session_id=f"h{seed}", seed_set=seed % max(1, len(release.seeds)), excluded_reference_ids=excl
    )
    cos = release.cosine()
    base_ok = release.displayable.copy()
    base_ok[hold] = False
    user = pu.user
    responses: list[Response] = []
    ratings, step, asked = 0, 0, set()
    shown: set[tuple[int, int]] = set()
    n_pairs = 0
    while ratings < 40 and step < 300:
        step += 1
        if policy != "none" and ratings in H2_PAIR_AT and ratings not in asked:
            asked.add(ratings)
            pair = None
            obs, style_of, groups, negs = _contexts(release, responses, config, cos)
            rated = {r for r, _ in obs}
            ok = base_ok.copy()
            ok[list(rated)] = False
            pobs = _pair_obs(release, responses, rated, config)
            if policy == "gB":
                pid = choose_hypothesis_pair(release, responses, config, space, excluded=excl)
                pair = release.pair_index[pid] if pid else None
            elif policy == "g" and style_of:
                o3 = [({r: 1.0}, y, config.noise_var) for r, y in obs] + [(c, y, n) for _, c, y, n in pobs]
                pair = _gen_pair(release, space, o3, sorted(style_of), ok, shown, config, cos)
            elif policy == "c" and groups:
                k = n_pairs % len(groups)  # 군집을 돌아가며 (큰 군집 먼저)
                order = sorted(range(len(groups)), key=lambda i: -len(groups[i]))
                c = order[k]
                mem = [r for r, cc in style_of.items() if cc == c]
                o3 = [({r: 1.0}, y, config.noise_var) for r, y in obs if r in mem or r in negs]
                for _, cf, y, n in pobs:
                    if _nearest_ctx(cos, list(cf), groups) == c:
                        o3.append((cf, y, n))
                pair = _gen_pair(release, space, o3, mem, ok, shown, config, cos)
            if pair is not None:
                n_pairs += 1
                choice = user.choose_pair(release, NextItem(kind="pair", slot="pair", pair=pair))
                responses.append(
                    Response(id=f"p{step}", kind="pair", pair_id=pair.id, choice=choice, slot="pair")  # type: ignore[arg-type]
                )
            continue
        item = compute_next(release, responses, cfg, ctx, analyze(release, responses, cfg))
        if item.kind != "reference" or item.reference_id is None:
            break
        row = release.ref_index[item.reference_id]
        rating = user.rate(release, row)
        if rating is None:
            responses.append(
                Response(id=f"r{step}", kind="skip", reference_id=item.reference_id, slot=item.slot)
            )  # type: ignore[arg-type]
            continue
        responses.append(
            Response(
                id=f"r{step}", kind="rating", reference_id=item.reference_id, rating=rating, slot=item.slot
            )  # type: ignore[arg-type]
        )
        ratings += 1
    return responses


def run_h2(path: str, kind: str, seed: int) -> list[dict[str, Any]] | None:
    from engine.hypothesis import ContextObs, fit_contexts

    release = _release(path)
    config = DEFAULT_CONFIG
    pu, truths, label = taste_user(release, kind, seed)
    hold = holdout_rows(release)
    truth_liked = np.zeros(len(release.references), dtype=bool)
    truth_liked[list(pu.user.regions[0])] = True
    if truth_liked[hold].sum() == 0:
        return None
    space = feature_space(release)
    cos = release.cosine()
    ms = config.cluster_min_size
    rows_out = []
    for policy in H2_POLICIES:
        pu.user.rng = np.random.default_rng(seed + 7919)
        responses = session_h2(release, pu, config, hold, seed, policy, space)
        obs, style_of, groups, negs = _contexts(release, responses, config, cos)
        rated = {r for r, _ in obs}
        pobs = _pair_obs(release, responses, rated, config)
        answers = [r.choice for r in responses if r.kind == "pair"]
        out: dict[str, Any] = {
            "kind": kind,
            "seed": seed,
            "policy": policy,
            "answers": {c: answers.count(c) for c in ("a", "b", "both", "neither", "unsure")},
        }
        k_ctx = max(1, len(groups))
        olabels = sorted({int(label[r]) for r in style_of})
        omap = {lab: i for i, lab in enumerate(olabels)}
        ogroups = [[r for r in style_of if omap[int(label[r])] == i] for i in range(len(olabels))]
        nv = config.noise_var

        def build(
            assign: dict[int, int],
            k: int,
            link: str,
            grp: list[list[int]],
            obs: list[tuple[int, float]] = obs,
            pobs: list[tuple[str, dict[int, float], float, float]] = pobs,
            nv: float = nv,
        ) -> list[Any]:
            o = [ContextObs({r: 1.0}, y, nv, assign[r]) for r, y in obs if r in assign]
            o += [ContextObs({r: 1.0}, y, nv, c) for r, y in obs if r not in assign for c in range(k)]
            for _, cf, y, n in pobs:
                if link == "drop":
                    continue
                if link == "all" or k == 1:
                    o += [ContextObs(cf, y, n, c) for c in range(k)]
                else:
                    o.append(ContextObs(cf, y, n, _nearest_ctx(cos, list(cf), grp)))
            return o

        fits = {
            "global": (
                fit_contexts(release, space, build({r: 0 for r in style_of}, 1, "all", []), 1, config),
                {r: 0 for r in style_of},
            ),
            "ctx_near": (
                fit_contexts(release, space, build(style_of, k_ctx, "near", groups), k_ctx, config),
                style_of,
            ),
            "ctx_all": (
                fit_contexts(release, space, build(style_of, k_ctx, "all", groups), k_ctx, config),
                style_of,
            ),
            "ctx_drop": (
                fit_contexts(release, space, build(style_of, k_ctx, "drop", groups), k_ctx, config),
                style_of,
            ),
        }
        oassign = {r: omap[int(label[r])] for r in style_of}
        ko = max(1, len(olabels))
        fits["oracle_near"] = (
            fit_contexts(release, space, build(oassign, ko, "near", ogroups), ko, config),
            oassign,
        )
        n_taste = len(truths)
        counts = (
            np.bincount([int(label[r]) for r in style_of], minlength=n_taste)
            if style_of
            else np.zeros(n_taste)
        )
        eligible = [k for k in range(n_taste) if counts[k] >= ms]
        out["eligible"] = len(eligible)
        out["truth_n"] = float(sum(len(truths[k]) for k in eligible))
        out["gp.auc"] = auc(fit(release, responses, config).mu[hold], truth_liked[hold])
        for name, (fr, mem) in fits.items():
            n_c = fr.z.shape[0]
            ctx_rows = [[r for r, c in mem.items() if c == cc] for cc in range(n_c)]
            out[f"{name}.auc"] = auc(fr.mu.max(axis=0)[hold], truth_liked[hold])
            maj = [
                int(np.bincount([int(label[r]) for r in rc], minlength=n_taste).argmax()) if rc else -1
                for rc in ctx_rows
            ]
            rauc = []
            for thr in THRESHOLDS:
                out[f"{name}.taste_tp@{thr}"] = 0.0
            for k in eligible:
                best = max(range(n_c), key=lambda cc: sum(1 for r in ctx_rows[cc] if label[r] == k))
                zc = fr.z[best]
                tcols = {space.names.index(nm): (1.0 if p == "high" else -1.0) for nm, p in truths[k]}
                others = np.abs(np.delete(zc, list(tcols)))
                rauc.append(float(np.mean([np.mean(others < s * zc[j]) for j, s in tcols.items()])))
                for thr in THRESHOLDS:
                    conf = {(nm, p) for nm, p, z in fr.ranked(best) if abs(z) >= thr}
                    out[f"{name}.taste_tp@{thr}"] += len(conf & set(truths[k]))
            out[f"{name}.rank_auc"] = float(np.mean(rauc)) if rauc else float("nan")
            for thr in THRESHOLDS:
                agg = {"n": 0.0, "tp": 0.0, "cross": 0.0, "opposite": 0.0, "wrong": 0.0}
                for cc in range(n_c):
                    if maj[cc] < 0:
                        continue
                    j = _judge([(nm, p) for nm, p, z in fr.ranked(cc) if abs(z) >= thr], truths, maj[cc])
                    for kk in agg:
                        agg[kk] += j[kk]
                for kk, v in agg.items():
                    out[f"{name}.{kk}@{thr}"] = v
        rows_out.append(out)
    return rows_out


def summarize_h2(rows: list[dict[str, Any]]) -> dict[str, Any]:
    rng = np.random.default_rng(0)
    out: dict[str, Any] = {}
    for kind in sorted({r["kind"] for r in rows}):
        e: dict[str, Any] = {}
        by = {p: {r["seed"]: r for r in rows if r["kind"] == kind and r["policy"] == p} for p in H2_POLICIES}
        seeds = sorted(set.intersection(*(set(v) for v in by.values())))
        e["n"] = len(seeds)
        for p in H2_POLICIES:
            rs = [by[p][s] for s in seeds]
            ep: dict[str, Any] = {
                "gp.auc": round(float(np.nanmean([r["gp.auc"] for r in rs])), 3),
                "answers": {
                    c: round(float(np.mean([r["answers"][c] for r in rs])), 2)
                    for c in ("a", "b", "both", "neither", "unsure")
                },
            }
            for m in H2_MODELS:
                em: dict[str, Any] = {
                    "auc": round(float(np.nanmean([r[f"{m}.auc"] for r in rs])), 3),
                    "rank_auc": round(float(np.nanmean([r[f"{m}.rank_auc"] for r in rs])), 3),
                }
                tr = sum(r["truth_n"] for r in rs)
                for thr in (1.5, 2.0):
                    n = sum(r[f"{m}.n@{thr}"] for r in rs)
                    em[f"@{thr}"] = {
                        "claims_per_user": round(n / len(rs), 2),
                        "precision": round(sum(r[f"{m}.tp@{thr}"] for r in rs) / n, 3) if n else None,
                        "wrong_per_user": round(sum(r[f"{m}.wrong@{thr}"] for r in rs) / len(rs), 2),
                        "cross_per_user": round(sum(r[f"{m}.cross@{thr}"] for r in rs) / len(rs), 2),
                        "opposite_per_user": round(sum(r[f"{m}.opposite@{thr}"] for r in rs) / len(rs), 2),
                        "taste_recall": round(sum(r[f"{m}.taste_tp@{thr}"] for r in rs) / tr, 3)
                        if tr
                        else None,
                    }
                ep[m] = em
            e[p] = ep
        pc: dict[str, Any] = {}
        for p, m, bp, bm in (
            ("c", "ctx_near", "gB", "global"),
            ("c", "ctx_near", "g", "global"),
            ("c", "ctx_near", "c", "global"),
            ("c", "ctx_near", "c", "ctx_all"),
            ("c", "ctx_near", "c", "ctx_drop"),
            ("c", "ctx_near", "none", "ctx_near"),
            ("gB", "global", "none", "global"),
            ("g", "ctx_near", "g", "global"),
        ):
            a = [by[p][s] for s in seeds]
            b = [by[bp][s] for s in seeds]
            pc[f"{p}.{m} - {bp}.{bm}"] = {
                "rank_auc": paired_ci([r[f"{m}.rank_auc"] for r in a], [r[f"{bm}.rank_auc"] for r in b], rng),
                "tp@1.5": paired_ci(
                    [r[f"{m}.taste_tp@1.5"] for r in a], [r[f"{bm}.taste_tp@1.5"] for r in b], rng
                ),
                "wrong@1.5": paired_ci(
                    [r[f"{m}.wrong@1.5"] for r in a], [r[f"{bm}.wrong@1.5"] for r in b], rng
                ),
            }
        e["paired"] = pc
        out[kind] = e
    return out


# ---- 실험 I: 특징 모델과 이미지 GP의 겹침 ---------------------------------------------------
KINDS_I: tuple[str, ...] = ("feat", "combo", "concept", "region", "hidden", "confound")
I_CHECKS: tuple[int, ...] = (30, 60)
I_METHODS: tuple[str, ...] = ("feat0", "base", "iv1", "res50", "res100", "ard", "gard")


def confound_user(release: Release, seed: int, idio: float = 0.3, min_corr: float = 0.5) -> PrdUser:
    """서로 강하게 상관된 두 계측 속성 중 하나만 좋아하는 사용자. 다른 하나를 확정하면 잘못된 이유다."""
    rng = np.random.default_rng(seed)
    ids = _measured_ids(release)
    z = np.stack([_zcol(release, a) for a in ids], axis=1)
    c = np.corrcoef(z.T)
    pairs = [(i, j) for i in range(len(ids)) for j in range(i + 1, len(ids)) if abs(c[i, j]) >= min_corr]
    i, j = pairs[int(rng.integers(len(pairs)))]
    if rng.random() < 0.5:
        i, j = j, i
    s = float(rng.choice([-1.0, 1.0]))
    u = np.sqrt(1 - idio) * _std(s * z[:, i]) + np.sqrt(idio) * _idio(release, rng)
    pu = PrdUser(_from_utility(release, u, seed), [(ids[i], "high" if s > 0 else "low")])
    pu.meta["partner"] = ids[j]
    pu.meta["corr"] = round(float(c[i, j]), 2)
    return pu


def _rank_auc(z: NDArray[np.float64], names: tuple[str, ...], truth: list[tuple[str, str]]) -> float:
    cols = {names.index(n): (1.0 if p == "high" else -1.0) for n, p in truth if n in names}
    if not cols:
        return float("nan")
    others = np.abs(np.delete(z, list(cols)))
    return float(np.mean([np.mean(others < s * z[j]) for j, s in cols.items()]))


def run_i(path: str, kind: str, seed: int) -> dict[str, Any] | None:
    from engine.hypothesis import fit_hypotheses_ard, residual_kernel

    release = _release(path)
    config = DEFAULT_CONFIG
    pu = confound_user(release, seed) if kind == "confound" else make_prd_user(release, config, kind, seed)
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
        max_ratings=max(I_CHECKS),
        seed=seed,
        track_found=False,
        exclude=exclude,
    )
    space = feature_space(release, exclude=pu.exclude)
    k50 = residual_kernel(release, space, config, 0.5)
    k100 = residual_kernel(release, space, config, 1.0)
    out: dict[str, Any] = {"kind": kind, "seed": seed, "truth": pu.truth, **pu.meta}
    for t in I_CHECKS:
        pre = prefix(res.responses, t)
        fits = {
            "feat0": fit_hypotheses(release, pre, config, space, image_var=0.0),
            "base": fit_hypotheses(release, pre, config, space, image_var=0.5),
            "iv1": fit_hypotheses(release, pre, config, space, image_var=1.0),
            "res50": fit_hypotheses(release, pre, config, space, image_var=0.5, image_kernel=k50),
            "res100": fit_hypotheses(release, pre, config, space, image_var=0.5, image_kernel=k100),
            "ard": fit_hypotheses_ard(release, pre, config, space),
            "gard": fit_hypotheses_ard(release, pre, config, space, groups=True),
        }
        out[f"gp.auc@{t}"] = auc(fit(release, pre, config).mu[hold], truth[hold])
        for name, h in fits.items():
            ranked = h.ranked()
            for k, v in hypothesis_stats(ranked, pu.truth).items():
                out[f"{name}.{k}@{t}"] = v
            out[f"{name}.rank_auc@{t}"] = _rank_auc(h.z, space.names, pu.truth)
            out[f"{name}.auc@{t}"] = auc(h.mu[hold], truth[hold])
            if "partner" in pu.meta:
                zp = abs(float(h.z[space.names.index(pu.meta["partner"])]))
                for thr in THRESHOLDS:
                    out[f"{name}.partner@{thr}@{t}"] = float(zp >= thr)
    return out


def summarize_i(rows: list[dict[str, Any]]) -> dict[str, Any]:
    rng = np.random.default_rng(0)
    out: dict[str, Any] = {}
    for kind in sorted({r["kind"] for r in rows}):
        rs = [r for r in rows if r["kind"] == kind]
        e: dict[str, Any] = {"n": len(rs)}
        for t in I_CHECKS:
            et: dict[str, Any] = {"gp.auc": round(float(np.nanmean([r[f"gp.auc@{t}"] for r in rs])), 3)}
            for m in I_METHODS:
                em: dict[str, Any] = {
                    "auc": round(float(np.nanmean([r[f"{m}.auc@{t}"] for r in rs])), 3),
                    "rank_auc": round(float(np.nanmean([r[f"{m}.rank_auc@{t}"] for r in rs])), 3)
                    if rs[0]["truth"]
                    else None,
                    "recall_at_k": round(float(np.mean([r[f"{m}.recall_at_k@{t}"] for r in rs])), 3)
                    if rs[0]["truth"]
                    else None,
                }
                for thr in THRESHOLDS:
                    n = sum(r[f"{m}.n@{thr}@{t}"] for r in rs)
                    tp = sum(r[f"{m}.tp@{thr}@{t}"] for r in rs)
                    tr = sum(r[f"{m}.truth@{t}"] for r in rs)
                    em[f"@{thr}"] = {
                        "per_user": round(n / len(rs), 2),
                        "false_per_user": round((n - tp) / len(rs), 2),
                        "precision": round(tp / n, 3) if n else None,
                        "recall": round(tp / tr, 3) if tr else None,
                    }
                    if kind == "confound":
                        em[f"@{thr}"]["partner_rate"] = round(
                            float(np.mean([r[f"{m}.partner@{thr}@{t}"] for r in rs])), 3
                        )
                et[m] = em
            e[f"@{t}"] = et
        t = max(I_CHECKS)
        e[f"paired@{t}"] = {}
        for m in I_METHODS:
            if m == "base":
                continue
            d: dict[str, Any] = {
                "auc": paired_ci([r[f"{m}.auc@{t}"] for r in rs], [r[f"base.auc@{t}"] for r in rs], rng),
                "false@1.5": paired_ci(
                    [r[f"{m}.n@1.5@{t}"] - r[f"{m}.tp@1.5@{t}"] for r in rs],
                    [r[f"base.n@1.5@{t}"] - r[f"base.tp@1.5@{t}"] for r in rs],
                    rng,
                ),
            }
            if rs[0]["truth"]:
                d["rank_auc"] = paired_ci(
                    [r[f"{m}.rank_auc@{t}"] for r in rs], [r[f"base.rank_auc@{t}"] for r in rs], rng
                )
                d["tp@1.5"] = paired_ci(
                    [r[f"{m}.tp@1.5@{t}"] for r in rs], [r[f"base.tp@1.5@{t}"] for r in rs], rng
                )
            e[f"paired@{t}"][f"{m} - base"] = d
        out[kind] = e
    return out


# ---- 실험 T: 확정 기준과 설명 정확도 ------------------------------------------------------
KINDS_T: tuple[str, ...] = ("feat", "combo", "concept", "region", "hidden", "confound")
T_THRESHOLDS: tuple[float, ...] = (0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.2)
T_METHODS: tuple[str, ...] = ("base_r", "base_rp", "ard_r", "ard_rp", "ard_and_base_rp", "verified_rp")
UNDECIDED_SD = 0.8  # 사후 표준편차가 사전의 80% 이상이면 '판단 못 함'


def run_t(path: str, kind: str, seed: int) -> dict[str, Any] | None:
    """평가 30장 + 가설 검증 비교 12쌍 세션 하나에서, 여러 설명 방식의 근거 z를 모두 남긴다 (분석은 요약에서)."""
    from engine.hypothesis import fit_hypotheses_ard

    release = _release(path)
    config = DEFAULT_CONFIG
    pu = confound_user(release, seed) if kind == "confound" else make_prd_user(release, config, kind, seed)
    if not pu.user.regions or not any(pu.user.regions):
        return None
    hold = holdout_rows(release)
    space = feature_space(release, exclude=pu.exclude)
    responses = session_with_pairs(release, pu, config, hold, seed, "hyp12", space)
    rat = [r for r in responses if r.kind != "pair"]
    pairs = [r for r in responses if r.kind == "pair"]
    fits = {
        "base_r": fit_hypotheses(release, rat, config, space),
        "base_rp": fit_hypotheses(release, responses, config, space),
        "ard_r": fit_hypotheses_ard(release, rat, config, space),
        "ard_rp": fit_hypotheses_ard(release, responses, config, space),
        "pairs_only": fit_hypotheses(release, pairs, config, space),
    }
    prior_sd = np.sqrt(space.prior_var)
    out: dict[str, Any] = {"kind": kind, "seed": seed, "truth": pu.truth, **pu.meta}
    for name, h in fits.items():
        out[f"{name}.z"] = {n: round(float(v), 3) for n, v in zip(space.names, h.z, strict=True)}
    for name in ("base_r", "base_rp"):
        h = fits[name]
        out[f"{name}.sdr"] = {
            n: round(float(v), 3) for n, v in zip(space.names, h.w_sd / prior_sd, strict=True)
        }
    out["describe"] = describe_claims(release, rat, config)
    out["answers"] = {
        c: sum(1 for r in pairs if r.choice == c) for c in ("a", "b", "both", "neither", "unsure")
    }
    return out


def _claims_at(r: dict[str, Any], method: str, thr: float) -> list[tuple[str, str, float]]:
    """방식별 (특징, 극, 근거) 목록, 근거 큰 순."""
    if method in ("base_r", "base_rp", "ard_r", "ard_rp"):
        z = r[f"{method}.z"]
        c = [(n, "high" if v > 0 else "low", abs(v)) for n, v in z.items() if abs(v) >= thr]
    elif method == "ard_and_base_rp":
        za, zb = r["ard_rp.z"], r["base_rp.z"]
        c = [
            (n, "high" if v > 0 else "low", abs(v))
            for n, v in za.items()
            if abs(v) >= thr and np.sign(zb[n]) == np.sign(v) and abs(zb[n]) >= 1.0
        ]
    elif method == "verified_rp":  # 비교만으로 푼 근거가 같은 방향으로 |z|≥1일 때만
        zb, zp = r["base_rp.z"], r["pairs_only.z"]
        c = [
            (n, "high" if v > 0 else "low", abs(v))
            for n, v in zb.items()
            if abs(v) >= thr and np.sign(zp[n]) == np.sign(v) and abs(zp[n]) >= 1.0
        ]
    else:
        raise ValueError(method)
    return sorted(c, key=lambda x: -x[2])


def summarize_t(rows: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {"sweep": {}, "equal_count": {}, "undecided": {}, "agreement": {}, "answers": {}}
    kinds = sorted({r["kind"] for r in rows})
    for kind in kinds:
        rs = [r for r in rows if r["kind"] == kind]
        tr_n = sum(len(r["truth"]) for r in rs)
        sw: dict[str, Any] = {"n": len(rs)}
        for m in T_METHODS:
            for thr in T_THRESHOLDS:
                tp = fp = silent = 0
                for r in rs:
                    t = {tuple(x) for x in r["truth"]}
                    c = {(n, p) for n, p, _ in _claims_at(r, m, thr)}
                    tp += len(c & t)
                    fp += len(c - t)
                    silent += int(not c)
                sw[f"{m}@{thr}"] = {
                    "true_per_user": round(tp / len(rs), 3),
                    "false_per_user": round(fp / len(rs), 3),
                    "recall": round(tp / tr_n, 3) if tr_n else None,
                    "precision": round(tp / (tp + fp), 3) if tp + fp else None,
                    "abstain_rate": round(silent / len(rs), 3),
                }
        out["sweep"][kind] = sw
        # 같은 개수의 설명(상위 k개)에서 정확도
        eq: dict[str, Any] = {}
        for m in ("base_r", "base_rp", "ard_r", "ard_rp", "describe"):
            for k in (1, 2, 3):
                tp = n = 0
                for r in rs:
                    t = {tuple(x) for x in r["truth"]}
                    if m == "describe":
                        c = [tuple(x) for x in r["describe"]][:k]
                    else:
                        c = [(nn, p) for nn, p, _ in _claims_at(r, m, 0.0)][:k]
                    n += len(c)
                    tp += len(set(c) & t)
                eq[f"{m}@top{k}"] = round(tp / n, 3) if n else None
        eq["describe.claims_per_user"] = round(float(np.mean([len(r["describe"]) for r in rs])), 2)
        out["equal_count"][kind] = eq
        # 판단 못 함 / 상관없다고 판단 / 확정 (base, |z|≥1.5)
        und: dict[str, Any] = {}
        for m in ("base_r", "base_rp"):
            cnt = {
                "truth": {"confirmed": 0, "undecided": 0, "decided_none": 0, "weak": 0},
                "other": {"confirmed": 0, "undecided": 0, "decided_none": 0, "weak": 0},
            }
            for r in rs:
                tnames = {n for n, _ in r["truth"]}
                for n, z in r[f"{m}.z"].items():
                    sdr = r[f"{m}.sdr"][n]
                    if abs(z) >= 1.5:
                        cat = "confirmed"
                    elif sdr >= UNDECIDED_SD:
                        cat = "undecided"
                    elif abs(z) < 1.0:
                        cat = "decided_none"
                    else:
                        cat = "weak"
                    cnt["truth" if n in tnames else "other"][cat] += 1
            und[m] = {
                g: {k: round(v / max(1, sum(d.values())), 3) for k, v in d.items()} for g, d in cnt.items()
            }
        out["undecided"][kind] = und
        # 사용자 동의 시나리오: 상위 3개(|z|≥1)를 보여주고 동의를 받는다
        ag: dict[str, Any] = {}
        rng = np.random.default_rng(0)
        for label, p_true, p_false in (("honest", 0.85, 0.15), ("acquiescent", 0.85, 0.5)):
            shown = agreed = agreed_true = 0
            for r in rs:
                t = {tuple(x) for x in r["truth"]}
                for nn, p, _ in _claims_at(r, "base_rp", 1.0)[:3]:
                    shown += 1
                    ok = (nn, p) in t
                    if rng.random() < (p_true if ok else p_false):
                        agreed += 1
                        agreed_true += int(ok)
            ag[label] = {
                "shown_per_user": round(shown / len(rs), 2),
                "agree_rate": round(agreed / shown, 3) if shown else None,
                "agreed_precision": round(agreed_true / agreed, 3) if agreed else None,
            }
        out["agreement"][kind] = ag
        out["answers"][kind] = {
            c: round(float(np.mean([r["answers"][c] for r in rs])), 2)
            for c in ("a", "b", "both", "neither", "unsure")
        }
    # 전체: 정답이 있는 사용자의 진짜 확정 대 정답 없는 사용자(region, hidden)의 잘못된 확정
    curve: dict[str, Any] = {}
    with_t = [r for r in rows if r["truth"] and r["kind"] != "concept"]
    no_t = [r for r in rows if not r["truth"]]
    for m in T_METHODS:
        for thr in T_THRESHOLDS:
            tp = fp_t = fp_n = 0
            for r in with_t:
                t = {tuple(x) for x in r["truth"]}
                c = {(n, p) for n, p, _ in _claims_at(r, m, thr)}
                tp += len(c & t)
                fp_t += len(c - t)
            for r in no_t:
                fp_n += len(_claims_at(r, m, thr))
            curve[f"{m}@{thr}"] = {
                "true_per_user": round(tp / max(1, len(with_t)), 3),
                "false_per_user_truth_users": round(fp_t / max(1, len(with_t)), 3),
                "false_per_user_no_truth_users": round(fp_n / max(1, len(no_t)), 3),
            }
    out["curve"] = curve
    return out


# ---- 실험 J: 응답 해석 ---------------------------------------------------------------------
KINDS_J: tuple[str, ...] = ("feat", "combo", "confound", "hidden")
J_MECHS: tuple[str, ...] = ("small", "far", "fatigue", "random")
J_METHODS: tuple[str, ...] = ("lg_zero", "lg_drop", "pr_tie", "pr_mix", "pr_drop")
J_THRESHOLDS: tuple[float, ...] = (1.0, 1.2, 1.5)


def _answer_mech(pu: PrdUser, mech: str, n_pairs: int = 12) -> Any:
    """'잘 모르겠음'이 생기는 원인을 바꾼 비교 응답. small = 지금(두 쪽 차이가 작을 때, 모델 해석과 순환).
    far = 두 이미지가 너무 달라서(스타일 코사인 < 0이면 60%), fatigue = 지쳐서(진행에 따라 5%→55%),
    random = 기준을 몰라서(무작위 30%). small이 아니면 차이가 작아도 a/b 중 하나를 고른다."""
    user = pu.user
    base = user.choose_pair
    state = {"k": 0}

    def choose(release: Release, item: Any) -> str:
        if mech == "small":
            return str(base(release, item))
        p = item.pair
        ra, rb = release.ref_index[p.a], release.ref_index[p.b]
        state["k"] += 1
        prog = min(1.0, state["k"] / n_pairs)
        if mech == "far":
            p_u = 0.6 if release.cosine()[ra, rb] < 0.0 else 0.0
        elif mech == "fatigue":
            p_u = 0.05 + 0.5 * prog
        else:
            p_u = 0.3
        va = user._value(release, ra) + user.rng.normal(0.0, user.noise)  # noqa: SLF001
        vb = user._value(release, rb) + user.rng.normal(0.0, user.noise)  # noqa: SLF001
        if user.rng.random() < p_u:
            return "unsure"
        if min(va, vb) >= 1.0:
            return "both"
        if max(va, vb) <= -1.0:
            return "neither"
        return "a" if va >= vb else "b"

    return choose


def _response_info(
    release: Release,
    responses: list[Response],
    config: EngineConfig,
    space: Any,
    truth: list[tuple[str, str]],
) -> list[tuple[str, float, float]]:
    """응답 하나를 뺐을 때 특징 사후 표준편차(로그 합)가 얼마나 커지는지 = 그 응답의 모델 기준 정보량.
    정답 기준 값 = 그 응답이 정답 특징 근거(맞는 방향 z의 합)를 얼마나 올렸는지."""
    full = fit_hypotheses(release, responses, config, space)
    cols = {space.names.index(n): (1.0 if p == "high" else -1.0) for n, p in truth if n in space.names}

    def tz(h: Any) -> float:
        return float(sum(s * h.z[j] for j, s in cols.items()))

    out = []
    for i, r in enumerate(responses):
        if r.kind == "rating" and r.rating is not None:
            typ = f"rating{int(r.rating):+d}"
        elif r.kind == "pair" and r.choice is not None:
            typ = "pair_ab" if r.choice in ("a", "b") else f"pair_{r.choice}"
        else:
            typ = r.kind
        rest = responses[:i] + responses[i + 1 :]
        h = fit_hypotheses(release, rest, config, space)
        info = float(np.sum(np.log(h.w_sd)) - np.sum(np.log(full.w_sd)))
        out.append((typ, round(info, 4), round(tz(full) - tz(h), 4)))
    return out


def run_j(path: str, kind: str, seed: int) -> list[dict[str, Any]] | None:
    from engine.hypothesis import fit_hypotheses_laplace

    release = _release(path)
    config = DEFAULT_CONFIG
    hold = holdout_rows(release)
    rows_out = []
    for mech in J_MECHS:
        pu = (
            confound_user(release, seed) if kind == "confound" else make_prd_user(release, config, kind, seed)
        )
        if not pu.user.regions or not any(pu.user.regions):
            return None
        truth_l = np.zeros(len(release.references), dtype=bool)
        truth_l[list(pu.user.regions[0])] = True
        space = feature_space(release, exclude=pu.exclude)
        pu.user.choose_pair = _answer_mech(pu, mech)  # type: ignore[method-assign]
        responses = session_with_pairs(release, pu, config, hold, seed, "hyp12", space)
        fits = {
            "lg_zero": fit_hypotheses(release, responses, config, space),
            "lg_drop": fit_hypotheses(release, responses, config, space, use_unsure=False),
            "pr_tie": fit_hypotheses_laplace(release, responses, config, space, unsure="tie"),
            "pr_mix": fit_hypotheses_laplace(release, responses, config, space, unsure="mix"),
            "pr_drop": fit_hypotheses_laplace(release, responses, config, space, unsure="drop"),
        }
        out: dict[str, Any] = {"kind": kind, "seed": seed, "mech": mech, "truth": pu.truth}
        answers = [r.choice for r in responses if r.kind == "pair"]
        out["answers"] = {c: answers.count(c) for c in ("a", "b", "both", "neither", "unsure")}
        t = {tuple(x) for x in pu.truth}
        for name, h in fits.items():
            out[f"{name}.auc"] = auc(h.mu[hold], truth_l[hold])
            out[f"{name}.rank_auc"] = _rank_auc(h.z, space.names, pu.truth) if pu.truth else float("nan")
            ranked = h.ranked()
            for thr in J_THRESHOLDS:
                c = {(n, p) for n, p, z in ranked if abs(z) >= thr}
                out[f"{name}.tp@{thr}"] = float(len(c & t))
                out[f"{name}.fp@{thr}"] = float(len(c - t))
        if mech in ("small", "far") and seed % 2 == 0:
            out["info"] = _response_info(release, responses, config, space, pu.truth)
        rows_out.append(out)
    return rows_out


def summarize_j(rows: list[dict[str, Any]]) -> dict[str, Any]:
    rng = np.random.default_rng(0)
    out: dict[str, Any] = {}
    for kind in sorted({r["kind"] for r in rows}):
        ek: dict[str, Any] = {}
        for mech in J_MECHS:
            rs = [r for r in rows if r["kind"] == kind and r["mech"] == mech]
            if not rs:
                continue
            em: dict[str, Any] = {
                "n": len(rs),
                "answers": {
                    c: round(float(np.mean([r["answers"][c] for r in rs])), 2)
                    for c in ("a", "b", "both", "neither", "unsure")
                },
            }
            for m in J_METHODS:
                e: dict[str, Any] = {
                    "auc": round(float(np.nanmean([r[f"{m}.auc"] for r in rs])), 4),
                    "rank_auc": round(float(np.nanmean([r[f"{m}.rank_auc"] for r in rs])), 4)
                    if rs[0]["truth"]
                    else None,
                }
                for thr in J_THRESHOLDS:
                    e[f"tp@{thr}"] = round(float(np.mean([r[f"{m}.tp@{thr}"] for r in rs])), 3)
                    e[f"fp@{thr}"] = round(float(np.mean([r[f"{m}.fp@{thr}"] for r in rs])), 3)
                em[m] = e
            pc: dict[str, Any] = {}
            for a, b in (
                ("lg_drop", "lg_zero"),
                ("pr_tie", "lg_zero"),
                ("pr_mix", "lg_zero"),
                ("pr_drop", "lg_drop"),
                ("pr_mix", "pr_tie"),
            ):
                d = {
                    "auc": paired_ci([r[f"{a}.auc"] for r in rs], [r[f"{b}.auc"] for r in rs], rng),
                    "fp@1.2": paired_ci([r[f"{a}.fp@1.2"] for r in rs], [r[f"{b}.fp@1.2"] for r in rs], rng),
                }
                if rs[0]["truth"]:
                    d["rank_auc"] = paired_ci(
                        [r[f"{a}.rank_auc"] for r in rs], [r[f"{b}.rank_auc"] for r in rs], rng
                    )
                    d["tp@1.2"] = paired_ci(
                        [r[f"{a}.tp@1.2"] for r in rs], [r[f"{b}.tp@1.2"] for r in rs], rng
                    )
                pc[f"{a} - {b}"] = d
            em["paired"] = pc
            ek[mech] = em
        out[kind] = ek
    info: dict[str, Any] = {}
    for mech in ("small", "far"):
        acc: dict[str, list[tuple[float, float]]] = {}
        for r in rows:
            if r["mech"] != mech or "info" not in r or not r["truth"]:
                continue
            for typ, a, b in r["info"]:
                acc.setdefault(typ, []).append((a, b))
        info[mech] = {
            typ: {
                "n": len(v),
                "model_info": round(float(np.mean([a for a, _ in v])), 4),
                "truth_gain": round(float(np.mean([b for _, b in v])), 4),
            }
            for typ, v in sorted(acc.items())
        }
    out["info_per_response"] = info
    return out


# ---- 실험 L: 틀린 가설을 드러내는 질문 ------------------------------------------------
KINDS_L: tuple[str, ...] = ("feat", "combo", "confound", "hidden", "region")
L_POLICIES: tuple[str, ...] = (
    "rate",
    "random",
    "current",
    "uncert",
    "confirm",
    "refute",
    "discrim",
    "unexplored",
    "disagree",
)
L_BASE = 24  # 질문 정책을 바꾸기 전 평가 수 (모든 정책이 같은 24장에서 출발)
L_PAIRS = 12
L_CHECKS: tuple[int, ...] = (0, 3, 6, 9, 12)
L_POOL = 3000  # 사용자마다 같은 무작위 이미지 쌍 후보 (모든 정책 공통)
L_CAND = 0.8  # 후보 가설로 보는 z (스모크 테스트에서 1.0이면 평가 24장 뒤 후보가 거의 없어 0.8로 정함)
L_THRESHOLDS: tuple[float, ...] = (1.0, 1.2, 1.5)
L_TOP = 5


def _rate_more(
    release: Release,
    pu: PrdUser,
    cfg: EngineConfig,
    ctx: Any,
    responses: list[Response],
    n_more: int,
    tag: str,
) -> list[Response]:
    """지금 엔진이 고르는 평가를 n_more장 더 받는다 (비교 없음)."""
    from engine.session import compute_next

    out = list(responses)
    got, step = 0, 0
    while got < n_more and step < 10 * n_more + 20:
        step += 1
        item = compute_next(release, out, cfg, ctx, analyze(release, out, cfg))
        if item.kind != "reference" or item.reference_id is None:
            break
        rating = pu.user.rate(release, release.ref_index[item.reference_id])
        if rating is None:
            out.append(
                Response(id=f"{tag}{step}", kind="skip", reference_id=item.reference_id, slot=item.slot)  # type: ignore[arg-type]
            )
            continue
        reasons: tuple[tuple[str, str], ...] = ()
        if rating >= 2:
            chips = release.chips.get(item.reference_id, ())
            if chips:
                reasons = ((chips[0].attribute, chips[0].pole),)
        out.append(
            Response(
                id=f"{tag}{step}",
                kind="rating",
                reference_id=item.reference_id,
                rating=rating,
                reasons=reasons,
                slot=item.slot,
            )  # type: ignore[arg-type]
        )
        got += 1
    return out


def _l_pool(
    release: Release, hold: NDArray[np.int64], seed: int
) -> tuple[NDArray[np.int64], NDArray[np.int64], list[str | None]]:
    """후보 쌍: 릴리스 비교 쌍 + 무작위 이미지 쌍 L_POOL개. 검증 이미지는 뺀다."""
    held = set(hold.tolist())
    ok = np.array(
        [i for i in range(len(release.references)) if release.displayable[i] and i not in held],
        dtype=np.int64,
    )
    a_l: list[int] = []
    b_l: list[int] = []
    ids: list[str | None] = []
    seen: set[tuple[int, int]] = set()
    for p in release.pairs:
        ra, rb = release.ref_index.get(p.a), release.ref_index.get(p.b)
        if ra is None or rb is None or ra in held or rb in held:
            continue
        a_l.append(ra)
        b_l.append(rb)
        ids.append(p.id)
        seen.add((min(ra, rb), max(ra, rb)))
    rng = np.random.default_rng(seed + 4242)
    n_rand = 0
    while n_rand < L_POOL:
        x, y = (int(v) for v in rng.choice(ok, size=2, replace=False))
        key = (min(x, y), max(x, y))
        if key in seen:
            continue
        seen.add(key)
        a_l.append(x)
        b_l.append(y)
        ids.append(None)
        n_rand += 1
    return np.array(a_l, dtype=np.int64), np.array(b_l, dtype=np.int64), ids


def _pair_predict(
    release: Release,
    space: Any,
    responses: list[Response],
    config: EngineConfig,
    h: Any,
    a: NDArray[np.int64],
    b: NDArray[np.int64],
    image_var: float = 0.5,
) -> dict[str, Any]:
    """후보 쌍 d = f(a) − f(b)의 예측 평균·분산, 특징 가중치와의 사후 공분산, 가중치 사후 공분산."""
    from engine.hypothesis import observation_rows

    sc = space.cov()
    k0 = release.base_kernel(config.length_scale)
    d_phi = space.phi[a] - space.phi[b]
    cov_wd = sc @ d_phi.T
    var_d = np.sum((d_phi @ sc) * d_phi, axis=1) + image_var * (k0[a, a] + k0[b, b] - 2 * k0[a, b])
    cov_w = sc.copy()
    u, hm, y, noise = observation_rows(release, responses, config)
    if len(y):
        phi_u = space.phi[u]
        k_uu = phi_u @ sc @ phi_u.T + image_var * k0[np.ix_(u, u)]
        c = hm @ k_uu @ hm.T + np.diag(noise)
        chol = np.linalg.cholesky(c + 1e-9 * np.eye(len(y)))
        k_ud = phi_u @ sc @ d_phi.T + image_var * (k0[np.ix_(u, a)] - k0[np.ix_(u, b)])
        q = np.linalg.solve(chol, hm @ k_ud)
        g = np.linalg.solve(chol, hm @ phi_u @ sc)
        cov_wd = cov_wd - g.T @ q
        var_d = var_d - np.sum(q * q, axis=0)
        cov_w = cov_w - g.T @ g
    return {
        "m": h.mu[a] - h.mu[b],
        "var": np.maximum(var_d, 1e-9),
        "cov_wd": cov_wd,
        "cov_w": cov_w,
        "d_phi": d_phi,
    }


def _gain(pp: dict[str, Any], vecs: NDArray[np.float64], pair_noise: float) -> NDArray[np.float64]:
    """방향 v마다 Var(vᵀw)가 줄어드는 비율, 방향 합. vecs: (방향 수, 특징 수)."""
    num = (vecs @ pp["cov_wd"]) ** 2
    den = np.maximum(np.einsum("ij,jk,ik->i", vecs, pp["cov_w"], vecs), 1e-12)
    return np.asarray((num / den[:, None]).sum(axis=0) / (pp["var"] + pair_noise), dtype=np.float64)


def _l_choose(
    policy: str,
    t: int,
    release: Release,
    space: Any,
    responses: list[Response],
    config: EngineConfig,
    h: Any,
    pool: tuple[NDArray[np.int64], NDArray[np.int64], list[str | None]],
    avail: NDArray[np.bool_],
    rng: np.random.Generator,
    m0: NDArray[np.float64] | None = None,
    iv: float = 0.5,
) -> tuple[int, dict[str, Any]]:
    """정책대로 후보 쌍 하나 (번호, 기록)."""
    a, b, _ = pool
    idx = np.nonzero(avail)[0]
    if policy == "random":
        return int(rng.choice(idx)), {}
    pp = _pair_predict(release, space, responses, config, h, a[idx], b[idx], image_var=iv)
    p = len(space.names)
    z = h.z
    cand = [int(j) for j in np.argsort(-np.abs(z), kind="stable")[:L_TOP] if abs(z[j]) >= L_CAND]
    info: dict[str, Any] = {}
    score: NDArray[np.float64]
    if policy == "uncert" or (policy in ("refute", "discrim") and not cand):
        score = pp["var"]
    elif policy in ("confirm", "unexplored"):
        if policy == "confirm":
            sel = np.argsort(-np.abs(z), kind="stable")[:L_TOP]
        else:
            sel = np.argsort(-(h.w_sd / np.sqrt(space.prior_var)), kind="stable")[:L_TOP]
        score = _gain(pp, np.eye(p)[sel], config.pair_noise)
    elif policy == "refute":
        j = cand[t % len(cand)]
        c_j = h.w_mean[j] * pp["d_phi"][:, j]
        rest = pp["m"] - c_j
        score = np.where(c_j * rest < 0, np.minimum(np.abs(c_j), np.abs(rest)), 0.0)
        if not np.any(score > 0):
            score = np.abs(c_j)
        info["target"] = space.names[j]
    elif policy == "discrim":
        j = cand[t % len(cand)]
        sd = np.sqrt(np.diag(pp["cov_w"]))
        corr = pp["cov_w"][j] / (sd[j] * sd)
        corr[j] = 0.0
        k = int(np.argmax(np.abs(corr)))
        ps = np.sqrt(space.prior_var[[j, k]])
        sub = pp["cov_w"][np.ix_([j, k], [j, k])] / np.outer(ps, ps)
        _, vec = np.linalg.eigh(sub)
        v = np.zeros(p)
        v[[j, k]] = vec[:, -1] / ps
        score = _gain(pp, v[None, :], config.pair_noise)
        info["target"] = space.names[j]
        info["rival"] = space.names[k]
        info["corr"] = round(float(corr[k]), 3)
    elif policy in ("onto_disc", "onto_gen", "onto_gate"):
        # 온톨로지는 질문 만들기에만: 후보 가설의 온톨로지 짝(양식 ↔ 전형 속성)을 경쟁 가설로 세운다
        from engine.hypothesis import ontology_links

        partners: dict[int, list[int]] = {}
        for si, aj, _ in ontology_links(release, space):
            partners.setdefault(si, []).append(aj)
            partners.setdefault(aj, []).append(si)
        cj = [j for j in cand if j in partners]
        if policy == "onto_gate":
            # 응답이 연 관계만: 짝도 이미 후보(|z| ≥ L_CAND)일 때만 둘을 가르고, 아니면 confirm과 같다
            cj = [j for j in cj if any(abs(z[k]) >= L_CAND for k in partners[j])]
        if not cj:
            sel = np.argsort(-np.abs(z), kind="stable")[:L_TOP]
            score = _gain(pp, np.eye(p)[sel], config.pair_noise)
            info["fallback"] = True
        else:
            j = cj[t % len(cj)]
            ks = partners[j]
            if policy in ("onto_disc", "onto_gate"):
                # 짝 중 근거가 가장 큰 것과 j를 가르는 방향 (discrim과 같은 계산, 경쟁 상대만 온톨로지에서)
                k = max(ks, key=lambda x: abs(z[x]))
                ps = np.sqrt(space.prior_var[[j, k]])
                sub = pp["cov_w"][np.ix_([j, k], [j, k])] / np.outer(ps, ps)
                _, vec = np.linalg.eigh(sub)
                v = np.zeros(p)
                v[[j, k]] = vec[:, -1] / ps
                score = _gain(pp, v[None, :], config.pair_noise)
            else:
                # 데이터가 아직 밀지 않은 짝을 새 가설로 세우고 그것만 확인
                k = min(ks, key=lambda x: abs(z[x]))
                score = _gain(pp, np.eye(p)[[k]], config.pair_noise)
            info["target"] = space.names[j]
            info["rival"] = space.names[k]
    elif policy == "disagree":
        hf = fit_hypotheses(release, responses, config, space, image_var=0.0, prior_mean=m0)
        g = fit(release, responses, config)
        mf = hf.mu[a[idx]] - hf.mu[b[idx]]
        mg = g.mu[a[idx]] - g.mu[b[idx]]
        score = np.abs(np.tanh(mf / max(float(mf.std()), 1e-9)) - np.tanh(mg / max(float(mg.std()), 1e-9)))
    else:
        raise ValueError(policy)
    best = int(np.argmax(score))
    info["p_a"] = _phi(float(pp["m"][best] / np.sqrt(pp["var"][best] + config.pair_noise)))
    return int(idx[best]), info


def _phi(x: float) -> float:
    from math import erf, sqrt

    return 0.5 * (1.0 + erf(x / sqrt(2.0)))


def _l_measure(
    h: Any,
    space: Any,
    truth: list[tuple[str, str]],
    w0: set[tuple[str, str]],
    hold: NDArray[np.int64],
    lab: Any,
    related: set[str] | None = None,
) -> dict[str, float]:
    t = {tuple(x) for x in truth}
    ranked = h.ranked()
    out: dict[str, float] = {"auc": auc(h.mu[hold], lab[hold])}
    out["rank_auc"] = _rank_auc(h.z, space.names, truth) if truth else float("nan")
    for thr in L_THRESHOLDS:
        c = {(n, p) for n, p, z in ranked if abs(z) >= thr}
        out[f"tp@{thr}"] = float(len(c & t))
        out[f"fp@{thr}"] = float(len(c - t))
    if related is not None:
        # 온톨로지로 정답과 이어진 특징을 잘못 확정 (양식 ↔ 그 양식의 전형 속성 같은 대리 설명)
        for thr in L_THRESHOLDS:
            c = {(n, p) for n, p, z in ranked if abs(z) >= thr}
            out[f"proxy_fp@{thr}"] = float(sum(1 for n, p in c - t if n in related))
    cand = {(n, p) for n, p, z in ranked if abs(z) >= L_CAND}
    out["w0_alive"] = float(len(cand & w0))
    out["w_new"] = float(len((cand - t) - w0))
    return out


L_PLANT_Z = 2.0  # 심어 둔 틀린 가설의 사전 z


def _plant(release: Release, space: Any, pu: PrdUser, kind: str, seed: int) -> tuple[int, float]:
    """틀린 가설 하나를 고른다 (특징 열, 방향).
    feat·combo·region = 정답과 상관이 낮은(|r|<0.3) 계측 속성, confound = 상관된 짝 속성,
    hidden = 모델에서 뺀 진짜 원인과 가장 상관된 계측 속성 (가장 어려운 경우)."""
    rng = np.random.default_rng(seed + 555)
    names = list(space.names)
    meas = [a for a in _measured_ids(release) if a in names]
    zc = {a: _zcol(release, a) for a in set(meas) | {n for n, _ in pu.truth if n in _measured_ids(release)}}

    def corr(x: str, y: NDArray[np.float64]) -> float:
        return float(np.corrcoef(zc[x], y)[0, 1])

    if kind == "confound":
        a = str(pu.meta["partner"])
        s = (1.0 if pu.truth[0][1] == "high" else -1.0) * float(np.sign(pu.meta["corr"]))
        return names.index(a), s
    if kind == "hidden":
        hid, pole = pu.meta["hidden"]
        y = _zcol(release, hid) * (1.0 if pole == "high" else -1.0)
        cs = [(abs(corr(a, y)), a) for a in meas]
        a = max(cs)[1]
        return names.index(a), float(np.sign(corr(a, y)))
    tv = [_zcol(release, n) for n, _ in pu.truth if n in zc]
    ok = [a for a in meas if a not in {n for n, _ in pu.truth} and all(abs(corr(a, y)) < 0.3 for y in tv)]
    a = str(rng.choice(ok if ok else meas))
    return names.index(a), float(rng.choice([-1.0, 1.0]))


def run_l(path: str, kind: str, seed: int) -> dict[str, Any] | None:
    """평가 24장(모든 정책 공통) 뒤 비교 12쌍을 정책마다 따로 묻고, 틀린 후보 가설이 얼마나 빨리 지워지는지 본다."""
    return _run_l(path, kind, seed, plant=False)


def run_l2(path: str, kind: str, seed: int) -> dict[str, Any] | None:
    """L과 같되, 틀린 가설 하나를 사전 평균으로 심어 두고(사전 z 2.0) 질문이 그것을 얼마나 빨리 지우는지 본다."""
    return _run_l(path, kind, seed, plant=True)


def run_l3(path: str, kind: str, seed: int) -> dict[str, Any] | None:
    """L2와 같되 이미지 고유 항을 끈 특징 모델로 (모델이 틀린 예측을 이미지 항 탓으로 돌리는지 확인)."""
    return _run_l(path, kind, seed, plant=True, iv=0.0)


def _run_l(
    path: str,
    kind: str,
    seed: int,
    plant: bool,
    iv: float = 0.5,
    policies: tuple[str, ...] = L_POLICIES,
    user_fn: Any = None,
) -> dict[str, Any] | None:
    import dataclasses

    from engine.select import choose_pair as engine_choose_pair
    from engine.types import NextItem, Pair, SessionContext

    release = _release(path)
    config = DEFAULT_CONFIG
    if user_fn is not None:
        pu = user_fn(release, config, kind, seed)
    else:
        pu = (
            confound_user(release, seed) if kind == "confound" else make_prd_user(release, config, kind, seed)
        )
    if pu is None or not pu.user.regions or not any(pu.user.regions):
        return None
    related = set(pu.meta["related"]) if "related" in pu.meta else None
    hold = holdout_rows(release)
    lab = np.zeros(len(release.references), dtype=bool)
    for r in pu.user.regions:
        lab[list(r)] = True
    if lab[hold].sum() == 0:
        return None
    space = feature_space(release, exclude=pu.exclude)
    cfg = dataclasses.replace(config, pair_max=0)
    excl = frozenset(release.references[i].id for i in hold.tolist())
    ctx = SessionContext(
        session_id=f"l{seed}", seed_set=seed % max(1, len(release.seeds)), excluded_reference_ids=excl
    )
    base = _rate_more(release, pu, cfg, ctx, [], L_BASE, "r")
    n_base = sum(1 for r in base if r.kind == "rating")
    m0: NDArray[np.float64] | None = None
    planted: tuple[str, str] | None = None
    if plant:
        j, sgn = _plant(release, space, pu, kind, seed)
        m0 = np.zeros(len(space.names))
        m0[j] = sgn * L_PLANT_Z * float(np.sqrt(space.prior_var[j]))
        planted = (space.names[j], "high" if sgn > 0 else "low")
    h0 = fit_hypotheses(release, base, config, space, prior_mean=m0, image_var=iv)
    t = {tuple(x) for x in pu.truth}
    w0 = {(n, p) for n, p, z in h0.ranked() if abs(z) >= L_CAND} - t
    if planted is not None:
        w0 = {planted}
    out: dict[str, Any] = {"kind": kind, "seed": seed, "truth": pu.truth, "w0": sorted(w0), **pu.meta}
    if planted is not None:
        jp = space.names.index(planted[0])
        sp = 1.0 if planted[1] == "high" else -1.0
        out["planted"] = planted
        out["planted_z0"] = round(float(sp * h0.z[jp]), 3)
    out["k0"] = _l_measure(h0, space, pu.truth, w0, hold, lab, related)
    if planted is not None:
        out["k0"]["pz"] = out["planted_z0"]
    pool = _l_pool(release, hold, seed)
    state = pu.user.rng.bit_generator.state
    for policy in policies:
        pu.user.rng.bit_generator.state = state  # 정책마다 같은 잡음 순서
        rng = np.random.default_rng(seed + 99)
        responses = list(base)
        rec: dict[str, Any] = {}
        if policy == "rate":
            for k in L_CHECKS[1:]:
                done = sum(1 for r in responses if r.kind == "rating") - n_base
                responses = _rate_more(release, pu, cfg, ctx, responses, k - done, f"x{k}_")
                h = fit_hypotheses(release, responses, config, space, prior_mean=m0, image_var=iv)
                rec[f"k{k}"] = _l_measure(h, space, pu.truth, w0, hold, lab, related)
                if planted is not None:
                    rec[f"k{k}"]["pz"] = float(sp * h.z[jp])
            out[policy] = rec
            continue
        avail = np.ones(len(pool[2]), dtype=bool)
        h = h0
        log: list[dict[str, Any]] = []
        for q in range(L_PAIRS):
            pid: str | None = None
            info: dict[str, Any] = {}
            if policy == "current":
                p_eng = engine_choose_pair(release, responses, analyze(release, responses, cfg).liked, ctx)
                pid = p_eng.id if p_eng is not None else None
            if pid is None:
                i, info = _l_choose(
                    policy if policy != "current" else "random",
                    q,
                    release,
                    space,
                    responses,
                    config,
                    h,
                    pool,
                    avail,
                    rng,
                    m0,
                    iv,
                )
                avail[i] = False
                pid = pool[2][i]
                if pid is None:
                    ra, rb = int(pool[0][i]), int(pool[1][i])
                    pid = f"L:{ra}:{rb}"
                    cosab = float(release.cosine()[ra, rb])
                    release.pair_index.setdefault(
                        pid,
                        Pair(
                            pid,
                            release.references[ra].id,
                            release.references[rb].id,
                            "gen",
                            1.0,
                            1 - cosab,
                            "gen",
                        ),
                    )
            pair = release.pair_index[pid]
            if "p_a" not in info:
                ra_, rb_ = release.ref_index[pair.a], release.ref_index[pair.b]
                one = _pair_predict(release, space, responses, config, h, np.array([ra_]), np.array([rb_]))
                info["p_a"] = _phi(float(one["m"][0] / np.sqrt(one["var"][0] + config.pair_noise)))
            choice = pu.user.choose_pair(release, NextItem(kind="pair", slot="pair", pair=pair))
            responses.append(Response(id=f"q{q}", kind="pair", pair_id=pid, choice=choice, slot="pair"))  # type: ignore[arg-type]
            info["choice"] = choice
            log.append(info)
            h = fit_hypotheses(release, responses, config, space, prior_mean=m0, image_var=iv)
            if q + 1 in L_CHECKS:
                rec[f"k{q + 1}"] = _l_measure(h, space, pu.truth, w0, hold, lab, related)
                if planted is not None:
                    rec[f"k{q + 1}"]["pz"] = float(sp * h.z[jp])
        ab = [x for x in log if x["choice"] in ("a", "b") and "p_a" in x]
        rec["contradict"] = (
            float(np.mean([(x["p_a"] < 0.5) == (x["choice"] == "a") for x in ab])) if ab else float("nan")
        )
        rec["answers"] = {
            c: sum(1 for x in log if x["choice"] == c) for c in ("a", "b", "both", "neither", "unsure")
        }
        rec["targets"] = [(x.get("target"), x.get("rival"), x.get("corr")) for x in log if "target" in x]
        out[policy] = rec
    return out


def summarize_l(rows: list[dict[str, Any]]) -> dict[str, Any]:
    rng = np.random.default_rng(0)
    out: dict[str, Any] = {}

    def series(r: dict[str, Any], pol: str, key: str) -> list[float]:
        return [r["k0"][key]] + [r[pol][f"k{k}"][key] for k in L_CHECKS[1:]]

    def kill(r: dict[str, Any], pol: str) -> list[float]:
        n0 = len(r["w0"])
        return [1.0 - a / n0 for a in series(r, pol, "w0_alive")] if n0 else [float("nan")] * len(L_CHECKS)

    groups = {k: [r for r in rows if r["kind"] == k] for k in sorted({r["kind"] for r in rows})}
    groups["all"] = rows
    for kind, rs in groups.items():
        ek: dict[str, Any] = {"n": len(rs), "w0_mean": round(float(np.mean([len(r["w0"]) for r in rs])), 2)}
        ek["users_with_w0"] = sum(1 for r in rs if r["w0"])
        for pol in L_POLICIES:
            e: dict[str, Any] = {}
            ks = np.array([kill(r, pol) for r in rs])
            e["killed"] = [round(float(x), 3) if np.isfinite(x) else None for x in np.nanmean(ks, axis=0)]
            e["kill_area"] = round(float(np.nanmean(ks[:, 1:])), 3) if np.isfinite(ks).any() else None
            for key in ("fp@1.2", "tp@1.2", "fp@1.0", "tp@1.0", "w_new", "auc", "rank_auc"):
                arr = np.array([series(r, pol, key) for r in rs], dtype=float)
                if np.isfinite(arr).any():
                    e[key] = [round(float(x), 3) for x in np.nanmean(arr, axis=0)]
            if pol != "rate":
                e["contradict"] = round(float(np.nanmean([r[pol]["contradict"] for r in rs])), 3)
                e["answers"] = {
                    c: round(float(np.mean([r[pol]["answers"][c] for r in rs])), 2)
                    for c in ("a", "b", "both", "neither", "unsure")
                }
            ek[pol] = e
        pc: dict[str, Any] = {}
        for ref in ("random", "confirm"):
            for pol in L_POLICIES:
                if pol == ref:
                    continue
                d: dict[str, Any] = {}
                kx = [kill(r, pol)[-1] for r in rs]
                ky = [kill(r, ref)[-1] for r in rs]
                d["killed@12"] = paired_ci(kx, ky, rng)
                for key in ("fp@1.2", "tp@1.2", "auc", "w_new"):
                    d[f"{key}@12"] = paired_ci(
                        [r[pol]["k12"][key] for r in rs], [r[ref]["k12"][key] for r in rs], rng
                    )
                pc[f"{pol} - {ref}"] = d
        ek["paired"] = pc
        out[kind] = ek
    return out


# ---- 실험 R: 어휘 밖 취향 ------------------------------------------------------------
KINDS_R: tuple[str, ...] = ("feat0", "feat", "hid_attr", "hid_concept", "region", "random")
R_RATINGS = 30
R_VERIFY = 10
R_A = 0.10  # 일관된 취향이 있다고 볼 LOO R² (실행 전에 정함)
R_B = 0.05  # 이미지 항이 특징보다 이만큼 더 맞히면 '이름 없는 취향' (실행 전에 정함)
R_ALPHA = 0.05  # 확인 질문 단측 이항검정 기준


def random_user(release: Release, seed: int) -> PrdUser:
    """이미지마다 따로 노는 끌림만 있는 사용자 (찾을 구조가 없음)."""
    rng = np.random.default_rng(seed)
    return PrdUser(_from_utility(release, rng.normal(size=len(release.references)), seed), [])


def hid_concept_user(release: Release, seed: int) -> PrdUser:
    """기관 기록 양식 1~2개를 좋아하지만 그 양식을 모델 어휘에서 뺀 사용자."""
    pu = concept_user(release, seed)
    names = [n for n, _ in pu.truth]
    return PrdUser(pu.user, [], exclude=tuple(names), meta={"hidden_concepts": names})


def make_r_user(release: Release, config: EngineConfig, kind: str, seed: int) -> PrdUser:
    if kind == "feat0":
        return feature_user(release, seed, idio=0.0)
    if kind == "hid_attr":
        return hidden_user(release, seed)
    if kind == "hid_concept":
        return hid_concept_user(release, seed)
    if kind == "random":
        return random_user(release, seed)
    return make_prd_user(release, config, kind, seed)


def _empty_space(release: Release) -> Any:
    from engine.hypothesis import FeatureSpace

    n = len(release.references)
    return FeatureSpace(names=(), groups=(), phi=np.zeros((n, 0)), prior_var=np.zeros(0))


def _loo(
    release: Release, responses: list[Response], config: EngineConfig, space: Any, image_var: float
) -> tuple[NDArray[np.int64], NDArray[np.float64], NDArray[np.float64]]:
    """평가 관측의 (행, y, 하나 빼고 맞힌 잔차). 특징 + 이미지 항 선형 가우스 모델."""
    from engine.hypothesis import observation_rows

    u, hm, y, noise = observation_rows(release, responses, config, use_pairs=False)
    sc = space.cov()
    phi_u = space.phi[u]
    k = phi_u @ sc @ phi_u.T
    if image_var > 0:
        k = k + image_var * release.base_kernel(config.length_scale)[np.ix_(u, u)]
    c = hm @ k @ hm.T + np.diag(noise)
    ci = np.linalg.inv(c + 1e-9 * np.eye(len(y)))
    alpha = ci @ y
    rows = np.array([int(u[np.argmax(hm[i])]) for i in range(len(y))], dtype=np.int64)
    return rows, y, alpha / np.diag(ci)


def _ridge_dir(x: NDArray[np.float64], e: NDArray[np.float64]) -> NDArray[np.float64]:
    """잔차 e를 스타일 벡터 x로 설명하는 능형 회귀 방향 (λ는 GCV로 고름)."""
    best: tuple[float, NDArray[np.float64]] | None = None
    x = x - x.mean(axis=0)
    e = e - e.mean()
    n, p = x.shape
    for lam in (0.03, 0.1, 0.3, 1.0, 3.0, 10.0):
        a = x.T @ x + lam * np.eye(p)
        d = np.linalg.solve(a, x.T @ e)
        hat = np.trace(x @ np.linalg.solve(a, x.T))
        gcv = float(np.mean((e - x @ d) ** 2) / max(1e-9, (1 - hat / n) ** 2))
        if best is None or gcv < best[0]:
            best = (gcv, d)
    assert best is not None
    return best[1]


def run_r(path: str, kind: str, seed: int) -> dict[str, Any] | None:
    """평가 30장 뒤: (1) 일관된 취향이 있는지, 어휘로 설명되는지 판정 (2) 설명 안 된 부분을 스타일 공간
    방향으로 찾기 (3) 그 방향으로 확인 비교 10쌍을 물어 사용자 응답으로 검증."""
    import dataclasses

    from engine.types import NextItem, Pair, SessionContext

    release = _release(path)
    config = DEFAULT_CONFIG
    pu = make_r_user(release, config, kind, seed)
    if not pu.user.regions or not any(pu.user.regions):
        return None
    hold = holdout_rows(release)
    space = feature_space(release, exclude=pu.exclude)
    cfg = dataclasses.replace(config, pair_max=0)
    excl = frozenset(release.references[i].id for i in hold.tolist())
    ctx = SessionContext(
        session_id=f"r{seed}", seed_set=seed % max(1, len(release.seeds)), excluded_reference_ids=excl
    )
    responses = _rate_more(release, pu, cfg, ctx, [], R_RATINGS, "r")
    out: dict[str, Any] = {"kind": kind, "seed": seed, "truth": pu.truth}

    # (1) 판정: 하나 빼고 맞히기 R² (특징만 / 이미지 항만 / 둘 다)
    rows, y, e_feat = _loo(release, responses, config, space, 0.0)
    _, _, e_img = _loo(release, responses, config, _empty_space(release), 0.5)
    _, _, e_both = _loo(release, responses, config, space, 0.5)
    null = float(np.mean(y**2))
    r2 = {
        "feat": 1 - float(np.mean(e_feat**2)) / null,
        "img": 1 - float(np.mean(e_img**2)) / null,
        "both": 1 - float(np.mean(e_both**2)) / null,
    }
    out["r2"] = {k: round(v, 4) for k, v in r2.items()}
    if max(r2["feat"], r2["img"]) < R_A:
        verdict = "none"
    elif r2["img"] - r2["feat"] > R_B:
        verdict = "unnamed"
    else:
        verdict = "named"
    out["verdict"] = verdict
    h = fit_hypotheses(release, responses, config, space)
    t = {tuple(x) for x in pu.truth}
    claims = {(n, p) for n, p, z in h.ranked() if abs(z) >= 1.2}
    out["tp"] = float(len(claims & t))
    out["fp"] = float(len(claims - t))

    # (2) 찾기: 특징 모델의 LOO 잔차를 스타일 벡터로 설명하는 방향
    sty = release.style.astype(np.float64)
    sty = sty - sty.mean(axis=0)
    d = _ridge_dir(sty[rows], e_feat)
    s = sty @ d
    d1 = _ridge_dir(sty[rows[::2]], e_feat[::2])  # 짝수·홀수 번째 평가로 나눠 같은 방향이 다시 나오는지
    d2 = _ridge_dir(sty[rows[1::2]], e_feat[1::2])
    out["stability"] = round(float(np.corrcoef(sty @ d1, sty @ d2)[0, 1]), 4)
    disp = np.nonzero(release.displayable)[0]
    val = np.array([pu.user._value(release, i) for i in range(len(release.references))])  # noqa: SLF001
    xd = np.column_stack([np.ones(len(disp)), space.phi[disp]])
    beta, *_ = np.linalg.lstsq(xd, val[disp], rcond=None)
    v_res = val[disp] - xd @ beta  # 어휘로 선형 설명이 안 되는 진짜 취향 부분
    out["unexplained_share"] = round(float(np.var(v_res) / max(1e-12, np.var(val[disp]))), 4)
    out["align"] = round(float(np.corrcoef(s[disp], v_res)[0, 1]), 4)
    if kind == "hid_attr":
        a, pole = pu.meta["hidden"]
        zt = _zcol(release, a) * (1.0 if pole == "high" else -1.0)
        out["align_truth"] = round(float(np.corrcoef(s[disp], zt[disp])[0, 1]), 4)
        # 어휘 안에서 가장 닮은 속성(대리 변수)과 비교
        meas = [m for m in _measured_ids(release) if m in space.names]
        out["proxy_best"] = round(max(abs(float(np.corrcoef(_zcol(release, m), zt)[0, 1])) for m in meas), 4)
    elif kind == "hid_concept":
        mem = np.zeros(len(release.references), dtype=bool)
        fs = feature_space(release)
        for n in pu.meta["hidden_concepts"]:
            mem |= fs.phi[:, fs.names.index(n)] > 0
        out["align_truth"] = round(auc(s[disp], mem[disp]), 4)

    # (3) 확인: 어휘 모델 예측은 비슷하고 새 방향 점수는 크게 다른 쌍 10개
    hf = fit_hypotheses(release, responses, config, space, image_var=0.0)
    held = set(hold.tolist())
    rated = set(rows.tolist())
    pool = np.array([i for i in disp.tolist() if i not in held and i not in rated], dtype=np.int64)
    lo_q, hi_q = np.quantile(s[pool], [0.25, 0.75])
    hi = pool[s[pool] >= hi_q]
    lo = pool[s[pool] <= lo_q]
    rng = np.random.default_rng(seed + 777)
    ca = rng.choice(hi, size=3000)
    cb = rng.choice(lo, size=3000)
    gap = np.abs(hf.mu[ca] - hf.mu[cb])
    used: set[int] = set()
    picks: list[tuple[int, int]] = []
    for j in np.argsort(gap, kind="stable"):
        x, z_ = int(ca[j]), int(cb[j])
        if x in used or z_ in used:
            continue
        used |= {x, z_}
        picks.append((x, z_))
        if len(picks) >= R_VERIFY:
            break
    agree = 0
    n_ab = 0
    answers: list[str] = []
    for k, (x, z_) in enumerate(picks):
        a_first = bool(rng.random() < 0.5)
        ra, rb = (x, z_) if a_first else (z_, x)
        pid = f"R:{ra}:{rb}"
        release.pair_index.setdefault(
            pid,
            Pair(pid, release.references[ra].id, release.references[rb].id, "gen", 1.0, 0.0, "gen"),
        )
        ch = str(
            pu.user.choose_pair(release, NextItem(kind="pair", slot="pair", pair=release.pair_index[pid]))
        )
        answers.append(ch)
        if ch in ("a", "b"):
            n_ab += 1
            agree += int((ch == "a") == a_first)
        del k
    from scipy.stats import binomtest  # type: ignore[import-untyped]

    pval = float(binomtest(agree, n_ab, 0.5, alternative="greater").pvalue) if n_ab else 1.0
    out["verify"] = {
        "n_ab": n_ab,
        "agree": agree,
        "p": round(pval, 4),
        "ok": bool(n_ab >= 5 and pval < R_ALPHA),
        "answers": {c: answers.count(c) for c in ("a", "b", "both", "neither", "unsure")},
    }
    return out


def summarize_r(rows: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for kind in KINDS_R:
        rs = [r for r in rows if r["kind"] == kind]
        if not rs:
            continue
        e: dict[str, Any] = {"n": len(rs)}
        e["verdict"] = {
            v: round(sum(1 for r in rs if r["verdict"] == v) / len(rs), 3)
            for v in ("named", "unnamed", "none")
        }
        for k in ("feat", "img", "both"):
            e[f"r2_{k}"] = round(float(np.mean([r["r2"][k] for r in rs])), 3)
        for k in ("unexplained_share", "align", "stability", "tp", "fp"):
            e[k] = round(float(np.mean([r[k] for r in rs])), 3)
        if "align_truth" in rs[0]:
            e["align_truth"] = round(float(np.mean([r["align_truth"] for r in rs])), 3)
        if "proxy_best" in rs[0]:
            e["proxy_best"] = round(float(np.mean([r["proxy_best"] for r in rs])), 3)
        e["verify_ok"] = round(float(np.mean([r["verify"]["ok"] for r in rs])), 3)
        e["verify_agree"] = round(
            float(np.mean([r["verify"]["agree"] / r["verify"]["n_ab"] for r in rs if r["verify"]["n_ab"]])), 3
        )
        e["verify_n_ab"] = round(float(np.mean([r["verify"]["n_ab"] for r in rs])), 2)
        un = [r for r in rs if r["verdict"] == "unnamed"]
        e["unnamed_and_verified"] = round(sum(1 for r in un if r["verify"]["ok"]) / len(rs), 3)
        e["fp_named_only"] = round(
            float(np.mean([r["fp"] if r["verdict"] == "named" else 0.0 for r in rs])), 3
        )
        e["tp_named_only"] = round(
            float(np.mean([r["tp"] if r["verdict"] == "named" else 0.0 for r in rs])), 3
        )
        e["verdict_by_stability"] = {
            v: round(float(np.mean([r["stability"] for r in rs if r["verdict"] == v])), 3)
            for v in ("named", "unnamed", "none")
            if any(r["verdict"] == v for r in rs)
        }
        out[kind] = e
    # 점수로 가르기: 이름 없는 취향(hid_*, region) vs 어휘 안 취향(feat0, feat), 일관성(random vs 나머지)
    pos = [r for r in rows if r["kind"] in ("hid_attr", "hid_concept", "region")]
    neg = [r for r in rows if r["kind"] in ("feat0", "feat")]
    if pos and neg:
        sc = np.array([r["r2"]["img"] - r["r2"]["feat"] for r in pos + neg])
        lab = np.array([True] * len(pos) + [False] * len(neg))
        out["auc_unnamed_vs_named"] = round(auc(sc, lab), 4)
    rnd = [r for r in rows if r["kind"] == "random"]
    oth = [r for r in rows if r["kind"] != "random"]
    if rnd and oth:
        sc = np.array([max(r["r2"]["feat"], r["r2"]["img"]) for r in oth + rnd])
        lab = np.array([True] * len(oth) + [False] * len(rnd))
        out["auc_taste_vs_random"] = round(auc(sc, lab), 4)
        sc2 = np.array([r["stability"] for r in oth + rnd])
        out["auc_stability_taste_vs_random"] = round(auc(sc2, lab), 4)
    return out


# ---- 실험 K: 같은 사용자 부담에서 평가와 비교의 비율 ------------------------------------
KINDS_K: tuple[str, ...] = ("feat", "combo", "confound", "hidden", "region")
# (이름, 평가 수, 비교 수). 같은 개수(30) 줄과 같은 시간(비교 1개 = 평가 1.5개, 30단위) 줄을 함께 돌린다
K_MIXES: tuple[tuple[str, int, int], ...] = (
    ("r30", 30, 0),
    ("r24p6", 24, 6),
    ("r18p12", 18, 12),
    ("r12p18", 12, 18),
    ("r24p4", 24, 4),
    ("r18p8", 18, 8),
    ("r12p12", 12, 12),
    ("adapt", -1, -1),  # 평가 12장 뒤 남은 18개를 매번 평가/비교 중 모델 기준 정보가 큰 쪽으로
)
K_FIRST = 12  # 비교를 섞기 전 평가 수 (모든 조합 공통)
K_PAIR_POLICY = "confirm"


def _point_gain(
    release: Release,
    space: Any,
    responses: list[Response],
    config: EngineConfig,
    h: Any,
    row: int,
    top: NDArray[np.int64],
) -> float:
    """이미지 하나를 평가받을 때 상위 가설 가중치의 사후분산이 줄어드는 비율 합 (비교 쌍 점수와 같은 꼴)."""
    from engine.hypothesis import observation_rows

    sc = space.cov()
    k0 = release.base_kernel(config.length_scale)
    phi_r = space.phi[row]
    cov_wf = sc @ phi_r
    var_f = float(phi_r @ sc @ phi_r + 0.5 * k0[row, row])
    u, hm, y, noise = observation_rows(release, responses, config)
    cov_w = sc.copy()
    if len(y):
        phi_u = space.phi[u]
        c = hm @ (phi_u @ sc @ phi_u.T + 0.5 * k0[np.ix_(u, u)]) @ hm.T + np.diag(noise)
        chol = np.linalg.cholesky(c + 1e-9 * np.eye(len(y)))
        q = np.linalg.solve(chol, hm @ (phi_u @ sc @ phi_r + 0.5 * k0[u, row]))
        g = np.linalg.solve(chol, hm @ phi_u @ sc)
        cov_wf = cov_wf - g.T @ q
        var_f = var_f - float(q @ q)
        cov_w = cov_w - g.T @ g
    var_w = np.maximum(np.diag(cov_w)[top], 1e-12)
    return float(np.sum(cov_wf[top] ** 2 / var_w) / (max(var_f, 1e-9) + config.noise_var))


def run_k(path: str, kind: str, seed: int) -> dict[str, Any] | None:
    import dataclasses

    from engine.session import compute_next
    from engine.types import NextItem, Pair, SessionContext

    release = _release(path)
    config = DEFAULT_CONFIG
    pu = confound_user(release, seed) if kind == "confound" else make_prd_user(release, config, kind, seed)
    if not pu.user.regions or not any(pu.user.regions):
        return None
    hold = holdout_rows(release)
    lab = np.zeros(len(release.references), dtype=bool)
    for r in pu.user.regions:
        lab[list(r)] = True
    if lab[hold].sum() == 0:
        return None
    space = feature_space(release, exclude=pu.exclude)
    cfg = dataclasses.replace(config, pair_max=0)
    excl = frozenset(release.references[i].id for i in hold.tolist())
    ctx = SessionContext(
        session_id=f"k{seed}", seed_set=seed % max(1, len(release.seeds)), excluded_reference_ids=excl
    )
    base = _rate_more(release, pu, cfg, ctx, [], K_FIRST, "r")
    pool = _l_pool(release, hold, seed)
    state = pu.user.rng.bit_generator.state
    t = {tuple(x) for x in pu.truth}
    out: dict[str, Any] = {"kind": kind, "seed": seed, "truth": pu.truth}

    def ask_pair(responses: list[Response], h: Any, avail: NDArray[np.bool_], q: int) -> None:
        i, _ = _l_choose(K_PAIR_POLICY, q, release, space, responses, config, h, pool, avail, rng)
        avail[i] = False
        pid = pool[2][i]
        if pid is None:
            ra, rb = int(pool[0][i]), int(pool[1][i])
            pid = f"L:{ra}:{rb}"
            release.pair_index.setdefault(
                pid,
                Pair(pid, release.references[ra].id, release.references[rb].id, "gen", 1.0, 0.0, "gen"),
            )
        ch = pu.user.choose_pair(release, NextItem(kind="pair", slot="pair", pair=release.pair_index[pid]))
        responses.append(Response(id=f"q{q}", kind="pair", pair_id=pid, choice=ch, slot="pair"))  # type: ignore[arg-type]

    for name, n_r, n_p in K_MIXES:
        pu.user.rng.bit_generator.state = state
        rng = np.random.default_rng(seed + 99)
        responses = list(base)
        avail = np.ones(len(pool[2]), dtype=bool)
        types: list[str] = []
        if name == "adapt":
            for q in range(30 - K_FIRST):
                h = fit_hypotheses(release, responses, config, space)
                top = np.argsort(-np.abs(h.z), kind="stable")[:L_TOP]
                item = compute_next(release, responses, cfg, ctx, analyze(release, responses, cfg))
                g_r = (
                    _point_gain(
                        release, space, responses, config, h, release.ref_index[item.reference_id], top
                    )
                    if item.kind == "reference" and item.reference_id is not None
                    else -1.0
                )
                idx = np.nonzero(avail)[0]
                pp = _pair_predict(release, space, responses, config, h, pool[0][idx], pool[1][idx])
                g_p = float(np.max(_gain(pp, np.eye(len(space.names))[top], config.pair_noise)))
                if g_p > g_r:
                    ask_pair(responses, h, avail, q)
                    types.append("p")
                else:
                    responses = _rate_more(release, pu, cfg, ctx, responses, 1, f"a{q}_")
                    types.append("r")
        else:
            n_rr = n_r - K_FIRST
            keyed = [((k + 0.5) / n_rr, "r") for k in range(n_rr)] + [
                ((k + 0.5) / n_p, "p") for k in range(n_p)
            ]
            sched = [typ for _, typ in sorted(keyed)]  # 비교를 남은 자리에 고르게 흩는다
            q = 0
            for typ in sched:
                if typ == "p":
                    ask_pair(responses, fit_hypotheses(release, responses, config, space), avail, q)
                    q += 1
                else:
                    responses = _rate_more(release, pu, cfg, ctx, responses, 1, f"x{len(types)}_")
                types.append(typ)
        h = fit_hypotheses(release, responses, config, space)
        g = fit(release, responses, config)
        ranked = h.ranked()
        rec: dict[str, Any] = {
            "n_r": types.count("r") + K_FIRST,
            "n_p": types.count("p"),
            "auc": auc(h.mu[hold], lab[hold]),
            "gp_auc": auc(g.mu[hold], lab[hold]),
            "rank_auc": _rank_auc(h.z, space.names, pu.truth) if pu.truth else float("nan"),
        }
        for thr in (1.0, 1.2, 1.5):
            c = {(n, p) for n, p, z in ranked if abs(z) >= thr}
            rec[f"tp@{thr}"] = float(len(c & t))
            rec[f"fp@{thr}"] = float(len(c - t))
        answers = [r.choice for r in responses if r.kind == "pair"]
        rec["answers"] = {c: answers.count(c) for c in ("a", "b", "both", "neither", "unsure")}
        rec["ratings"] = {
            v: sum(1 for r in responses if r.kind == "rating" and r.rating == v) for v in (-2, -1, 0, 1, 2)
        }
        out[name] = rec
    return out


def summarize_k(rows: list[dict[str, Any]]) -> dict[str, Any]:
    rng = np.random.default_rng(0)
    out: dict[str, Any] = {}
    names = [m[0] for m in K_MIXES]
    keys = ("auc", "gp_auc", "rank_auc", "tp@1.0", "fp@1.0", "tp@1.2", "fp@1.2", "tp@1.5", "fp@1.5")
    groups = {k: [r for r in rows if r["kind"] == k] for k in sorted({r["kind"] for r in rows})}
    groups["all"] = rows
    for kind, rs in groups.items():
        ek: dict[str, Any] = {"n": len(rs)}
        for m in names:
            e = {}
            for k in keys:
                v = [r[m][k] for r in rs]
                if np.isfinite(v).any():
                    e[k] = round(float(np.nanmean(v)), 4)
            e["n_p"] = round(float(np.mean([r[m]["n_p"] for r in rs])), 2)
            ek[m] = e
        pc: dict[str, Any] = {}
        for m in names[1:]:
            pc[f"{m} - r30"] = {
                k: paired_ci([r[m][k] for r in rs], [r["r30"][k] for r in rs], rng)
                for k in ("auc", "gp_auc", "tp@1.2", "fp@1.2", "rank_auc")
            }
        ek["paired"] = pc
        out[kind] = ek
    return out


# ---- 실험 O/P: 결합·비선형 취향 (이상점, 반이상점, 곱, 거부, 최소 결합) ----------------
KINDS_O: tuple[str, ...] = ("lin", "ideal", "anti", "inter", "veto", "conj")
O_METHODS: tuple[str, ...] = ("gp", "lin", "quad", "hinge", "inter", "rule", "all", "sel")
O_SEL: tuple[str, ...] = ("lin", "quad", "hinge", "inter", "rule")  # sel = 사용자마다 LOO 오차가 가장 작은 꼴
O_CHECKS: tuple[int, ...] = (20, 40)
O_THR = 1.2
O_EXTRA_VAR = {"quad": 0.03, "hinge": 0.03, "inter": 0.01, "rule": 0.03}


def _o_terms(release: Release) -> dict[str, tuple[list[str], NDArray[np.float64]]]:
    """계측 속성으로 만든 비선형 항 묶음: 이름 목록과 (참조 수 × 항 수) 행렬 (열마다 평균 0, 표준편차 1)."""
    key = "o_terms"
    cache = release._cache  # noqa: SLF001
    if key in cache:
        return cache[key]  # type: ignore[no-any-return]
    ids = _measured_ids(release)
    z = np.stack([_zcol(release, a) for a in ids], axis=1)

    def norm(m: NDArray[np.float64]) -> NDArray[np.float64]:
        m = m - m.mean(axis=0)
        sd = m.std(axis=0)
        return np.asarray(m / np.where(sd > 0, sd, 1.0), dtype=np.float64)

    out: dict[str, tuple[list[str], NDArray[np.float64]]] = {}
    out["quad"] = ([f"sq:{a}" for a in ids], norm(z**2))
    hn, hc = [], []
    for j, a in enumerate(ids):
        for k in (-1.0, 0.0, 1.0):
            hn.append(f"hinge:{a}:{k:+.0f}")
            hc.append(np.maximum(z[:, j] - k, 0.0))
    out["hinge"] = (hn, norm(np.stack(hc, axis=1)))
    pn, pc = [], []
    for i in range(len(ids)):
        for j in range(i + 1, len(ids)):
            pn.append(f"x:{ids[i]}*{ids[j]}")
            pc.append(z[:, i] * z[:, j])
    out["inter"] = (pn, norm(np.stack(pc, axis=1)))
    rn, rc = [], []
    for j, a in enumerate(ids):
        q10, q90 = np.quantile(z[:, j], [0.1, 0.9])
        rn += [f"top:{a}", f"bottom:{a}"]
        rc += [(z[:, j] >= q90).astype(float), (z[:, j] <= q10).astype(float)]
    out["rule"] = (rn, norm(np.stack(rc, axis=1)))
    cache[key] = out
    return out


def _o_space(release: Release, base: Any, method: str) -> Any:
    from engine.hypothesis import FeatureSpace

    if method in ("lin", "gp"):
        return base
    terms = _o_terms(release)
    groups = ("quad", "hinge", "inter", "rule") if method == "all" else (method,)
    names = list(base.names)
    kinds = list(base.groups)
    cols = [base.phi]
    prior = [base.prior_var]
    for g in groups:
        n, m = terms[g]
        names += n
        kinds += [g] * len(n)
        cols.append(m)
        prior.append(np.full(len(n), O_EXTRA_VAR[g]))
    return FeatureSpace(
        names=tuple(names),
        groups=tuple(kinds),
        phi=np.concatenate(cols, axis=1),
        prior_var=np.concatenate(prior),
    )


def o_user(release: Release, kind: str, seed: int, idio: float = 0.3) -> PrdUser:
    """kind별 결합 규칙 사용자. truth = 선형 특징 정답, meta['form'] = 맞혀야 할 비선형 항 (이름, 부호)."""
    rng = np.random.default_rng(seed)
    ids = _measured_ids(release)
    a, b = (str(x) for x in rng.choice(ids, size=2, replace=False))
    za, zb = _zcol(release, a), _zcol(release, b)
    sa, sb = (float(x) for x in rng.choice([-1.0, 1.0], size=2))
    pole = {1.0: "high", -1.0: "low"}
    form: list[tuple[str, float]] = []
    truth: list[tuple[str, str]] = []
    if kind == "lin":
        lin = sa * za
        truth = [(a, pole[sa])]
    elif kind == "ideal":
        c = float(rng.uniform(-0.8, 0.8))
        lin = -((za - c) ** 2)
        form = [(f"sq:{a}", -1.0)]
    elif kind == "anti":
        c = float(rng.uniform(-0.5, 0.5))
        lin = (za - c) ** 2
        form = [(f"sq:{a}", 1.0)]
    elif kind == "inter":
        lin = sa * za * sb * zb
        i, j = sorted([ids.index(a), ids.index(b)])
        form = [(f"x:{ids[i]}*{ids[j]}", sa * sb)]
    elif kind == "veto":
        q = np.quantile(zb, 0.9) if sb > 0 else np.quantile(zb, 0.1)
        hit = zb >= q if sb > 0 else zb <= q
        lin = _std(sa * za) - 3.0 * hit.astype(float)
        truth = [(a, pole[sa])]
        form = [(f"{'top' if sb > 0 else 'bottom'}:{b}", -1.0)]
    elif kind == "conj":
        lin = np.minimum(sa * za, sb * zb)
        truth = [(a, pole[sa]), (b, pole[sb])]
    else:
        raise ValueError(kind)
    u = np.sqrt(1 - idio) * _std(lin) + np.sqrt(idio) * _idio(release, rng)
    pu = PrdUser(_from_utility(release, u, seed), truth)
    pu.meta["form"] = form
    pu.meta["attrs"] = [a, b]
    return pu


def run_o(path: str, kind: str, seed: int) -> dict[str, Any] | None:
    """평가 40장(지금 엔진 선택)에 여러 모델 꼴을 맞춰, 선호 정확도와 결합 규칙 자체를 맞히는지 본다."""
    release = _release(path)
    config = DEFAULT_CONFIG
    pu = o_user(release, kind, seed)
    if not pu.user.regions or not any(pu.user.regions):
        return None
    hold = holdout_rows(release)
    lab = np.zeros(len(release.references), dtype=bool)
    lab[list(pu.user.regions[0])] = True
    if lab[hold].sum() == 0:
        return None
    import dataclasses

    from engine.types import SessionContext

    cfg = dataclasses.replace(config, pair_max=0)
    excl = frozenset(release.references[i].id for i in hold.tolist())
    ctx = SessionContext(
        session_id=f"o{seed}", seed_set=seed % max(1, len(release.seeds)), excluded_reference_ids=excl
    )
    responses = _rate_more(release, pu, cfg, ctx, [], max(O_CHECKS), "r")
    base = feature_space(release)
    t = {tuple(x) for x in pu.truth}
    form = {(n, s) for n, s in pu.meta["form"]}
    form_names = {n for n, _ in form}
    out: dict[str, Any] = {"kind": kind, "seed": seed, "truth": pu.truth, "form": sorted(form)}
    for n_r in O_CHECKS:
        pre = prefix(responses, n_r)
        for m in O_METHODS:
            key = f"{m}@{n_r}"
            if m == "gp":
                out[f"{key}.auc"] = auc(fit(release, pre, config).mu[hold], lab[hold])
                continue
            if m == "sel":
                fits = {c: (_o_space(release, base, c), None) for c in O_SEL}
                fits = {c: (sp_, fit_hypotheses(release, pre, config, sp_)) for c, (sp_, _) in fits.items()}
                pick = min(O_SEL, key=lambda c: fits[c][1].loo_mse)  # type: ignore[union-attr]
                out[f"{key}.pick"] = pick
                sp, h = fits[pick]
            else:
                sp = _o_space(release, base, m)
                h = fit_hypotheses(release, pre, config, sp)
            out[f"{key}.auc"] = auc(h.mu[hold], lab[hold])
            z = h.z
            lin_n = len(base.names)
            claims = {
                (sp.names[i], "high" if z[i] > 0 else "low") for i in range(lin_n) if abs(z[i]) >= O_THR
            }
            out[f"{key}.lin_tp"] = float(len(claims & t))
            out[f"{key}.lin_fp"] = float(len(claims - t))
            if len(sp.names) > lin_n:
                extra = [(sp.names[i], float(z[i])) for i in range(lin_n, len(sp.names))]
                conf = {(n, float(np.sign(v))) for n, v in extra if abs(v) >= O_THR}
                out[f"{key}.form_tp"] = float(len(conf & form))
                out[f"{key}.form_fp"] = float(len({c for c in conf if c not in form}))
                cand = [(n, v) for n, v in extra if n in form_names]
                if cand:
                    others = [abs(v) for n, v in extra if n not in form_names]
                    n0, v0 = cand[0]
                    s0 = next(s for n, s in form if n == n0)
                    out[f"{key}.form_rank"] = float(np.mean([s0 * v0 > o for o in others])) if others else 1.0
    return out


def summarize_o(rows: list[dict[str, Any]]) -> dict[str, Any]:
    rng = np.random.default_rng(0)
    out: dict[str, Any] = {}
    for kind in KINDS_O:
        rs = [r for r in rows if r["kind"] == kind]
        if not rs:
            continue
        ek: dict[str, Any] = {"n": len(rs)}
        for n_r in O_CHECKS:
            for m in O_METHODS:
                key = f"{m}@{n_r}"
                e: dict[str, Any] = {}
                for k in ("auc", "lin_tp", "lin_fp", "form_tp", "form_fp", "form_rank"):
                    v = [r.get(f"{key}.{k}") for r in rs]
                    v = [x for x in v if x is not None]
                    if v:
                        e[k] = round(float(np.nanmean(v)), 4)
                if m == "sel":
                    picks = [r.get(f"{key}.pick") for r in rs]
                    e["pick"] = {c: round(picks.count(c) / len(rs), 3) for c in O_SEL}
                ek[key] = e
            pc = {}
            for m in O_METHODS:
                if m == "lin":
                    continue
                pc[f"{m} - lin"] = paired_ci(
                    [r[f"{m}@{n_r}.auc"] for r in rs], [r[f"lin@{n_r}.auc"] for r in rs], rng
                )
            ek[f"paired_auc@{n_r}"] = pc
        out[kind] = ek
    return out


# ---- 실험 N: 개인화 군집 재검증 (유사도 공간과 CSLS를 따로 바꿈) ------------------------
KINDS_N: tuple[str, ...] = ("two_regions", "mix_kinds", "two_attr", "concept_attr")
N_ALPHAS: tuple[float, ...] = (1.0, 0.75, 0.5, 0.0)  # 스타일 비중 (1.0 = 스타일만, 0.0 = 배운 특징만)
N_PCTS: tuple[float, ...] = (80.0, 85.0, 90.0, 95.0)


def n_user(
    release: Release, config: EngineConfig, kind: str, seed: int
) -> tuple[VirtualUser, list[set[int]]]:
    """복수 취향 사용자. two_regions·mix_kinds는 G와 같음(스타일 CSLS 공간으로 정의, 순환 주의),
    two_attr = 두 계측 속성 상위 10%, concept_attr = 기관 기록 양식 하나 + 계측 속성 상위 10% (임베딩과 무관)."""
    if kind in ("two_regions", "mix_kinds"):
        return multi_taste_user(release, config, kind, seed)
    rng = np.random.default_rng(seed)
    disp = np.nonzero(release.displayable)[0]

    def attr_top(exclude: set[int]) -> set[int]:
        a = str(rng.choice(_measured_ids(release)))
        z = float(rng.choice([-1.0, 1.0])) * _zcol(release, a)
        cut = np.quantile(z[disp], 0.9)
        return {int(i) for i in disp if z[i] >= cut} - exclude

    tastes: list[set[int]] = []
    if kind == "two_attr":
        t1 = attr_top(set())
        tastes = [t1, attr_top(t1)]
    else:
        fs = feature_space(release)
        styles = [
            n
            for n, g in zip(fs.names, fs.groups, strict=True)
            if g == "style" and 15 <= int((fs.phi[:, fs.names.index(n)] > 0).sum()) <= 250
        ]
        c = str(rng.choice(styles))
        t1 = {int(i) for i in np.nonzero(fs.phi[:, fs.names.index(c)] > 0)[0] if release.displayable[i]}
        tastes = [t1, attr_top(t1)]
    tastes = [t for t in tastes if len(t) >= 10]
    util = np.zeros(len(release.references))
    for t in tastes:
        util[list(t)] = 2.0
    return VirtualUser(centers=[], regions=tastes, dislike_attrs=[], seed=seed, utility=util), tastes


def _n_sim(
    release: Release, space: Any, w: NDArray[np.float64], alpha: float, use_csls: bool
) -> tuple[NDArray[np.float64], dict[float, float]]:
    from pipeline.style_space import csls

    style = release.style.astype(np.float64)
    style = style / (np.linalg.norm(style, axis=1, keepdims=True) + 1e-12)
    if alpha < 1.0:
        f = space.phi * np.sqrt(np.abs(w) / (np.abs(w).sum() + 1e-12))[None, :]
        f = f / (np.linalg.norm(f, axis=1, keepdims=True) + 1e-12)
        x = np.concatenate([np.sqrt(alpha) * style, np.sqrt(1 - alpha) * f], axis=1)
    else:
        x = style
    sim = csls(x)[0] if use_csls else x @ x.T
    iu = np.triu_indices(len(sim), 1)
    vals = np.percentile(sim[iu], list(N_PCTS))
    return sim, {p: float(v) for p, v in zip(N_PCTS, vals, strict=True)}


def _n_score(
    sim: NDArray[np.float64], thr: float, rows: list[int], label: dict[int, int], n_t: int, min_size: int
) -> dict[str, float]:
    from engine.cluster import _groups_from_items
    from eval.simulator.core import adjusted_rand

    groups = _groups_from_items(sim, rows, [1] * len(rows), thr)
    big = [g for g in groups if len(g) >= min_size]
    lab_c = {r: gi for gi, g in enumerate(groups) for r in g}
    tr = [r for r in rows if label[r] >= 0]
    ari = (
        adjusted_rand(np.array([lab_c[r] for r in tr]), np.array([label[r] for r in tr]))
        if tr
        else float("nan")
    )
    mixed = 0
    majority: set[int] = set()
    for g in big:
        cnt = np.bincount([label[r] + 1 for r in g], minlength=n_t + 1)  # 0 = 정답 밖 좋아요
        share = cnt.max() / cnt.sum()
        mixed += int(share < 0.75)
        if share >= 0.75 and cnt.argmax() > 0:
            majority.add(int(cnt.argmax()) - 1)
    eligible = {t for t in range(n_t) if sum(1 for r in rows if label[r] == t) >= min_size}
    return {
        "ari": ari,
        "clusters": float(len(big)),
        "mixed": mixed / len(big) if big else float("nan"),
        "recovered": len(majority & eligible) / len(eligible) if eligible else float("nan"),
    }


def run_n(path: str, kind: str, seed: int) -> dict[str, Any] | None:
    from engine.session import like_thresholds

    release = _release(path)
    config = DEFAULT_CONFIG
    user, tastes = n_user(release, config, kind, seed)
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
    label: dict[int, int] = {}
    for r in liked:
        owners = [i for i, t in enumerate(tastes) if r in t]
        label[r] = owners[0] if len(owners) == 1 else (-1 if not owners else -2)
    liked = [r for r in liked if label[r] != -2]  # 두 취향에 다 속한 이미지는 뺀다
    clean = [r for r in liked if label[r] >= 0]
    if len(clean) < 4:
        return None
    space = feature_space(release)
    h = fit_hypotheses(release, res.responses, config, space, image_var=0.5)
    out: dict[str, Any] = {
        "kind": kind,
        "seed": seed,
        "liked": len(liked),
        "liked_clean": len(clean),
        "tastes_liked": int(len({label[r] for r in clean})),
    }
    # auto: R의 판정처럼 특징 모델과 이미지 항의 하나 빼고 맞히기를 비교해 공간을 사용자마다 고른다
    _, y_l, e_f = _loo(release, res.responses, config, space, 0.0)
    _, _, e_i = _loo(release, res.responses, config, _empty_space(release), 0.5)
    null = float(np.mean(y_l**2))
    gap = (float(np.mean(e_f**2)) - float(np.mean(e_i**2))) / null  # = r2_img − r2_feat
    out["auto_pick"] = "style" if gap > R_B else "feature"
    a_alpha, a_csls = (1.0, True) if gap > R_B else (0.0, False)
    sim_a, thr_a = _n_sim(release, space, h.w_mean, a_alpha, a_csls)
    for mode, rows in (("clean", clean), ("all", liked)):
        for k, v in _n_score(sim_a, thr_a[85.0], rows, label, len(tastes), config.cluster_min_size).items():
            out[f"auto.p85.{mode}.{k}"] = v
    for alpha in N_ALPHAS:
        for use_csls in (True, False):
            sim, thr = _n_sim(release, space, h.w_mean, alpha, use_csls)
            for pct in N_PCTS:
                for mode, rows in (("clean", clean), ("all", liked)):
                    sc = _n_score(sim, thr[pct], rows, label, len(tastes), config.cluster_min_size)
                    key = f"a{alpha}.{'csls' if use_csls else 'cos'}.p{int(pct)}.{mode}"
                    for k, v in sc.items():
                        out[f"{key}.{k}"] = v
    return out


def summarize_n(rows: list[dict[str, Any]]) -> dict[str, Any]:
    rng = np.random.default_rng(0)
    out: dict[str, Any] = {}
    groups = {k: [r for r in rows if r["kind"] == k] for k in KINDS_N}
    for kind, rs in groups.items():
        if not rs:
            continue
        ek: dict[str, Any] = {"n": len(rs), "liked": round(float(np.mean([r["liked"] for r in rs])), 1)}
        ek["liked_clean"] = round(float(np.mean([r["liked_clean"] for r in rs])), 1)
        for alpha in N_ALPHAS:
            for sp in ("csls", "cos"):
                for pct in N_PCTS:
                    for mode in ("clean", "all"):
                        key = f"a{alpha}.{sp}.p{int(pct)}.{mode}"
                        ek[key] = {
                            k: round(float(np.nanmean([r[f"{key}.{k}"] for r in rs])), 3)
                            for k in ("ari", "clusters", "mixed", "recovered")
                        }
        for mode in ("clean", "all"):
            ek[f"auto.p85.{mode}"] = {
                k: round(float(np.nanmean([r[f"auto.p85.{mode}.{k}"] for r in rs])), 3)
                for k in ("ari", "clusters", "mixed", "recovered")
            }
        ek["auto_pick_style"] = round(sum(1 for r in rs if r["auto_pick"] == "style") / len(rs), 3)
        pc: dict[str, Any] = {}
        ref = "a1.0.csls.p85"
        for mode in ("clean", "all"):
            pc[f"auto.p85.{mode} - {ref}.{mode}"] = {
                k: paired_ci(
                    [r[f"auto.p85.{mode}.{k}"] for r in rs], [r[f"{ref}.{mode}.{k}"] for r in rs], rng
                )
                for k in ("ari", "mixed", "recovered")
            }
        for alpha in N_ALPHAS:
            for sp in ("csls", "cos"):
                key = f"a{alpha}.{sp}.p85"
                if key == ref:
                    continue
                for mode in ("clean", "all"):
                    pc[f"{key}.{mode} - {ref}.{mode}"] = {
                        k: paired_ci(
                            [r[f"{key}.{mode}.{k}"] for r in rs], [r[f"{ref}.{mode}.{k}"] for r in rs], rng
                        )
                        for k in ("ari", "mixed", "recovered")
                    }
        ek["paired"] = pc
        out[kind] = ek
    return out


# ---- 실험 Q: 새 취향 발견 전용 탐색 (품질-다양성, 새로움, 놀람, 계층 밴딧) --------------------
# 같은 평가 40장, 같은 사용자, 같은 검증 집합. 탐색 칸 하나만 바꾼다: ("fit", X)를 번갈아.
KINDS_Q: tuple[str, ...] = ("multi_region", "multi_concept", "multi_attr", "grow_concept", "grow_attr")
Q_POLICIES: dict[str, tuple[str, ...]] = {
    "current": D_POLICIES["current"],
    "prd4cf": D_POLICIES["prd4cf"],
    "exploit": ("fit",),
    "random": ("fit", "random"),
    "novel": ("fit", "novel"),
    "maxmin": ("fit", "maxmin"),
    "qd_style": ("fit", "qd_style"),
    "qd_attr": ("fit", "qd_attr"),
    "qd_style_r": ("fit", "qd_style_r"),  # 같은 칸 고르기, 칸 안에서는 무작위 (엘리트 선택의 몫을 떼어 봄)
    "qd_attr_r": ("fit", "qd_attr_r"),
    "hband": ("fit", "hband"),
    "maxmin_sf": ("fit", "maxmin"),  # 같은 칸 + 놀람 뒤 이웃 두 장 이어보기
}
Q_CHECKS: tuple[int, ...] = (20, 40)
Q_CELLS = 16
Q_BAND_BETA = 1.0
Q_GROW: tuple[float, ...] = (0.25, 0.6, 1.0)  # 잠든 취향: 1, 2, 3번째 노출에서 끌림 배율
Q_FOLLOW = 2
_Q_CACHE: dict[str, Any] = {}


@dataclass
class QUser:
    du: DiscoveryUser
    grow: bool
    exposures: list[int] = field(default_factory=lambda: [0, 0])

    def reset(self, seed: int) -> None:
        self.du.user.rng = np.random.default_rng(seed + 7919)
        self.exposures = [0] * len(self.du.latent)

    def latent_of(self, row: int) -> int | None:
        for i, s in enumerate(self.du.latent):
            if row in s:
                return i
        return None

    def rate(self, release: Release, row: int) -> int | None:
        i = self.latent_of(row)
        u = self.du.user
        if i is None or not self.grow:
            if i is not None:
                self.exposures[i] += 1
            return u.rate(release, row)
        if u.skip_prob > 0 and u.rng.random() < u.skip_prob:
            return None
        e = self.exposures[i]
        self.exposures[i] += 1
        base = 2.0 * Q_GROW[min(e, len(Q_GROW) - 1)]
        return int(np.clip(np.round(base + u.rng.normal(0.0, u.noise)), -2, 2))


def attr_discovery_user(release: Release, config: EngineConfig, seed: int) -> DiscoveryUser | None:
    """익숙한 취향(첫 12장 근처) + 몰랐던 취향 둘: 계측 속성 두 개가 함께 상위 20%인 이미지 (CSLS와 무관한 정답)."""
    rng = np.random.default_rng(seed)
    sim = release.sim64()
    thr = release.cluster_threshold(config.cluster_percentile)
    seeds = [release.ref_index[r] for r in release.seeds[seed % len(release.seeds)] if r in release.ref_index]
    c0 = int(rng.choice(seeds))
    familiar = set(np.nonzero(sim[c0] >= thr)[0].tolist()) | {c0}
    near_seed = sim[:, seeds].max(axis=1) >= thr
    cols = release.measured_columns()
    z = {c: _zcol(release, release.attribute_infos[c].id) for c in cols}
    latent: list[set[int]] = []
    used: set[int] = set()
    for _ in range(200):
        if len(latent) >= 2:
            break
        a, b = (int(x) for x in rng.choice(cols, size=2, replace=False))
        if a in used or b in used:
            continue
        sa, sb = (float(x) for x in rng.choice([-1.0, 1.0], size=2))
        va, vb = sa * z[a], sb * z[b]
        m = (va >= np.quantile(va, 0.8)) & (vb >= np.quantile(vb, 0.8)) & release.displayable & ~near_seed
        members = {int(r) for r in np.nonzero(m)[0]} - familiar
        if len(members) < 6 or any(members & x for x in latent):
            continue
        latent.append(members)
        used |= {a, b}
    if len(latent) < 2:
        return None
    util = np.zeros(len(release.references))
    for r in [familiar, *latent]:
        util[list(r)] = 2.0
    user = VirtualUser(centers=[c0], regions=[familiar, *latent], dislike_attrs=[], seed=seed, utility=util)
    return DiscoveryUser(user, familiar, latent)


def make_q_user(release: Release, config: EngineConfig, kind: str, seed: int) -> QUser | None:
    if kind in ("multi_region", "multi_concept"):
        du = discovery_user(release, config, kind, seed)
    elif kind == "grow_concept":
        du = discovery_user(release, config, "multi_concept", seed)
    else:
        du = attr_discovery_user(release, config, seed)
    return None if du is None else QUser(du, grow=kind.startswith("grow"))


def _kmeans(x: NDArray[np.float64], k: int, seed: int = 0, iters: int = 60) -> NDArray[np.int64]:
    rng = np.random.default_rng(seed)
    c = [x[int(rng.integers(len(x)))]]
    for _ in range(k - 1):
        d = np.min(((x[:, None, :] - np.array(c)[None]) ** 2).sum(-1), axis=1)
        c.append(x[int(rng.choice(len(x), p=d / d.sum()))])
    cent = np.array(c)
    lab = np.zeros(len(x), dtype=np.int64)
    for _ in range(iters):
        lab = np.argmin(((x[:, None, :] - cent[None]) ** 2).sum(-1), axis=1)
        new = np.array([x[lab == j].mean(0) if (lab == j).any() else cent[j] for j in range(k)])
        if np.allclose(new, cent):
            break
        cent = new
    return lab


def _q_cells(release: Release, kind: str) -> NDArray[np.int64]:
    key = f"{id(release)}:{kind}"
    if key not in _Q_CACHE:
        if kind == "style":
            _Q_CACHE[key] = _kmeans(release.style.astype(np.float64), Q_CELLS)
        else:
            # 속성 기술자: 계측 속성 12개를 표준화해 주성분 두 개 → 4×4 분위 칸
            a = np.stack(
                [_zcol(release, release.attribute_infos[c].id) for c in release.measured_columns()], 1
            )
            a = a - a.mean(0)
            _, _, vt = np.linalg.svd(a, full_matrices=False)
            pc = a @ vt[:2].T
            q = [np.searchsorted(np.quantile(pc[:, j], [0.25, 0.5, 0.75]), pc[:, j]) for j in range(2)]
            _Q_CACHE[key] = (q[0] * 4 + q[1]).astype(np.int64)
    return _Q_CACHE[key]


def _q_pick(
    release: Release,
    slot: str,
    a: Any,
    responses: list[Response],
    mask: NDArray[np.bool_],
    rng: np.random.Generator,
    anchor: int | None,
) -> int:
    style = release.style.astype(np.float64)
    seen = sorted(seen_rows_q(release, responses))
    mu = a.gp.mu
    if slot == "random":
        return int(rng.choice(np.nonzero(mask)[0]))
    if slot == "maxmin":
        # 새로움 탐색: 이미 본 모든 이미지와의 최소 거리가 가장 큰 이미지
        d = 1.0 - style @ style[seen].T if seen else np.ones((len(style), 1))
        return int(np.argmax(np.where(mask, d.min(axis=1), -np.inf)))
    if slot == "near":
        # 놀람 이어보기: 놀란 이미지와 가장 가까운 안 본 이미지
        assert anchor is not None
        return int(np.argmax(np.where(mask, style @ style[anchor], -np.inf)))
    if slot in ("qd_style", "qd_attr", "qd_style_r", "qd_attr_r", "hband"):
        cells = _q_cells(release, "attr" if slot.startswith("qd_attr") else "style")
        ok = np.unique(cells[mask])
        if slot == "hband":
            # 계층 밴딧: 칸 단위 평균 평가의 사후 상한 → 칸 안에서 예상 점수 최고
            score = {}
            for c in ok.tolist():
                ys = [v / 2.0 for row, (v, _) in a.ratings.items() if cells[row] == c]
                n = len(ys)
                score[c] = sum(ys) / (n + 1.0) + Q_BAND_BETA / np.sqrt(n + 1.0)
            best = max(score.values())
            pick = [c for c, s in score.items() if s >= best - 1e-12]
        else:
            # 품질-다양성(MAP-Elites식): 가장 덜 본 칸들 → 그 칸의 최고 예상 이미지(엘리트)
            cnt = np.bincount(cells[seen], minlength=cells.max() + 1) if seen else np.zeros(cells.max() + 1)
            low = min(cnt[c] for c in ok.tolist())
            pick = [c for c in ok.tolist() if cnt[c] == low]
        m2 = mask & np.isin(cells, pick)
        if slot.endswith("_r"):
            return int(rng.choice(np.nonzero(m2)[0]))
        return int(np.argmax(np.where(m2, mu, -np.inf)))
    raise ValueError(slot)


def seen_rows_q(release: Release, responses: list[Response]) -> set[int]:
    from engine.select import seen_rows

    return seen_rows(release, responses)


def q_session(
    release: Release, qu: QUser, config: EngineConfig, hold: NDArray[np.int64], seed: int, policy: str
) -> tuple[list[Response], list[dict[str, Any]]]:
    import dataclasses

    from engine.select import eligible_mask, next_item
    from engine.types import SessionContext

    cycle = Q_POLICIES[policy]
    sf = policy.endswith("_sf")
    cfg = dataclasses.replace(config, pair_max=0)
    excl = frozenset(release.references[i].id for i in hold.tolist())
    ctx = SessionContext(
        session_id=f"q{seed}", seed_set=seed % max(1, len(release.seeds)), excluded_reference_ids=excl
    )
    rng = np.random.default_rng(seed + 4242)
    fs = feature_space(release)
    member = fs.phi[:, [i for i, g in enumerate(fs.groups) if g == "style"]] > 0
    responses: list[Response] = []
    events: list[dict[str, Any]] = []
    follow: list[int] = []
    ratings, step, pos = 0, 0, 0
    while ratings < max(Q_CHECKS) and step < 150:
        step += 1
        a = analyze(release, responses, cfg)
        items = sum(1 for r in responses if r.kind in ("rating", "skip"))
        slot = cycle[pos % len(cycle)] if items >= cfg.seed_count else "seed"
        if sf and slot not in ("seed", "fit") and follow:
            slot = "near"
        seen_now = seen_rows_q(release, responses)
        mask = eligible_mask(release, ctx, seen_now)
        if not mask.any():
            break
        row: int | None = None
        if slot in ("random", "maxmin", "near", "qd_style", "qd_attr", "qd_style_r", "qd_attr_r", "hband"):
            anchor = follow.pop(0) if slot == "near" else None
            row = _q_pick(release, slot, a, responses, mask, rng, anchor)
        elif slot in ("concept", "follow"):
            if slot == "follow" and a.liked:
                cand = mask & member[:, member[list(a.liked)].any(axis=0)].any(axis=1)
                use = cand if cand.any() else mask
                row = int(np.argmax(np.where(use, a.gp.mu, -np.inf)))
            elif slot == "follow":
                row = int(np.argmax(np.where(mask, a.gp.mu, -np.inf)))
            else:
                seen_any = (
                    member[sorted(seen_now)].any(axis=0) if seen_now else np.zeros(member.shape[1], bool)
                )
                cand = mask & member[:, ~seen_any].any(axis=1)
                use = cand if cand.any() else mask
                row = int(
                    np.argmax(np.where(use, a.gp.mu + 0.5 * np.sqrt(np.maximum(a.gp.var, 0.0)), -np.inf))
                )
        else:
            c2 = dataclasses.replace(cfg, slot_cycle=(slot,) if slot != "seed" else cfg.slot_cycle)
            item = next_item(release, responses, c2, ctx, a.gp, a.like_groups, a.liked)
            if item.kind != "reference" or item.reference_id is None:
                break
            row = release.ref_index[item.reference_id]
        if items >= cfg.seed_count and slot != "near":
            pos += 1
        mu_at = float(a.gp.mu[row])
        pct = float(np.mean(a.gp.mu[mask] < mu_at))
        rid = release.references[row].id
        r = qu.rate(release, row)
        if r is None:
            responses.append(Response(id=f"r{step}", kind="skip", reference_id=rid, slot="fit"))  # type: ignore[arg-type]
            continue
        responses.append(Response(id=f"r{step}", kind="rating", reference_id=rid, rating=r, slot="fit"))  # type: ignore[arg-type]
        ratings += 1
        events.append(
            {"row": row, "rating": r, "mu": mu_at, "pct": pct, "slot": slot, "explore": slot != "fit"}
        )
        if sf and slot not in ("seed",) and r >= 1 and pct < 0.5:
            follow = [row] * Q_FOLLOW
    return responses, events


def run_q(path: str, kind: str, seed: int) -> list[dict[str, Any]] | None:
    release = _release(path)
    config = DEFAULT_CONFIG
    qu = make_q_user(release, config, kind, seed)
    if qu is None:
        return None
    hold = holdout_rows(release)
    du = qu.du
    truth = np.zeros(len(release.references), dtype=bool)
    for r in du.user.regions:
        truth[list(r)] = True
    lat = np.zeros(len(release.references), dtype=bool)
    for x in du.latent:
        lat[list(x)] = True
    keep = hold[~np.isin(hold, list(du.familiar))]
    fs = feature_space(release)
    rows = []
    for policy in Q_POLICIES:
        qu.reset(seed)
        responses, events = q_session(release, qu, config, hold, seed, policy)
        out: dict[str, Any] = {
            "kind": kind,
            "seed": seed,
            "policy": policy,
            "latent_sizes": [len(x) for x in du.latent],
        }
        for t in Q_CHECKS:
            ev = events[:t]
            shown = [e["row"] for e in ev]
            liked = [e["row"] for e in ev if e["rating"] >= 1]
            post = [e["row"] for e in ev[config.seed_count :]]
            out[f"exposed@{t}"] = float(np.mean([any(x in s for x in shown) for s in du.latent]))
            out[f"activated@{t}"] = float(np.mean([sum(1 for x in shown if x in s) >= 3 for s in du.latent]))
            out[f"touched@{t}"] = float(np.mean([any(x in s for x in liked) for s in du.latent]))
            out[f"found@{t}"] = float(np.mean([sum(1 for x in liked if x in s) >= 2 for s in du.latent]))
            out[f"both@{t}"] = float(all(sum(1 for x in liked if x in s) >= 2 for s in du.latent))
            out[f"hits@{t}"] = float(len(liked))
            out[f"familiar_share@{t}"] = float(np.mean([x in du.familiar for x in post])) if post else 0.0
            g = fit(release, prefix(responses, t), config)
            out[f"auc@{t}"] = auc(g.mu[hold], truth[hold]) if truth[hold].any() else float("nan")
            out[f"latent_auc@{t}"] = auc(g.mu[keep], lat[keep]) if lat[keep].any() else float("nan")
            # 같은 응답을 특징 모델(+이미지 항)로 읽으면 찾은 취향을 넓혀 맞히나 (세션은 그대로, 읽는 모델만 바꿈)
            h = fit_hypotheses(release, prefix(responses, t), config, fs, image_var=0.5)
            out[f"auc_feat@{t}"] = auc(h.mu[hold], truth[hold]) if truth[hold].any() else float("nan")
            out[f"latent_auc_feat@{t}"] = auc(h.mu[keep], lat[keep]) if lat[keep].any() else float("nan")
        # 놀람 신호: 모델이 낮게 본(안 본 후보 중 하위 절반) 이미지에 좋아요 / 엄격: mu<0 인데 +2
        ex = [e for e in events[config.seed_count :]]
        loose = [e for e in ex if e["rating"] >= 1 and e["pct"] < 0.5]
        strict = [e for e in ex if e["rating"] >= 2 and e["mu"] < 0]
        likes = [e for e in ex if e["rating"] >= 1]
        out["surprise_n"] = float(len(loose))
        out["surprise_latent"] = float(sum(lat[e["row"]] for e in loose))
        out["strict_n"] = float(len(strict))
        out["strict_latent"] = float(sum(lat[e["row"]] for e in strict))
        out["likes_n"] = float(len(likes))
        out["likes_latent"] = float(sum(lat[e["row"]] for e in likes))
        out["explore_n"] = float(sum(e["explore"] for e in ex))
        out["explore_latent_likes"] = float(
            sum(e["explore"] and e["rating"] >= 1 and lat[e["row"]] for e in ex)
        )
        rows.append(out)
    return rows


def summarize_q(rows: list[dict[str, Any]]) -> dict[str, Any]:
    rng = np.random.default_rng(0)
    out: dict[str, Any] = {}
    mets = (
        "exposed",
        "activated",
        "touched",
        "found",
        "both",
        "hits",
        "familiar_share",
        "auc",
        "latent_auc",
        "auc_feat",
        "latent_auc_feat",
    )
    for kind in sorted({r["kind"] for r in rows}):
        idx = {(r["seed"], r["policy"]): r for r in rows if r["kind"] == kind}
        seeds = sorted({s for s, _ in idx})
        ek: dict[str, Any] = {"n": len(seeds)}
        for policy in Q_POLICIES:
            rs = [idx[(s, policy)] for s in seeds if (s, policy) in idx]
            e: dict[str, Any] = {}
            for t in Q_CHECKS:
                e[f"@{t}"] = {m: round(float(np.nanmean([r[f"{m}@{t}"] for r in rs])), 3) for m in mets}
            sn = sum(r["surprise_n"] for r in rs)
            st = sum(r["strict_n"] for r in rs)
            ln = sum(r["likes_n"] for r in rs)
            e["surprise"] = {
                "per_user": round(sn / max(1, len(rs)), 2),
                "precision": round(sum(r["surprise_latent"] for r in rs) / sn, 3) if sn else None,
                "strict_per_user": round(st / max(1, len(rs)), 2),
                "strict_precision": round(sum(r["strict_latent"] for r in rs) / st, 3) if st else None,
                "base_like_precision": round(sum(r["likes_latent"] for r in rs) / ln, 3) if ln else None,
                "explore_latent_like_rate": round(
                    sum(r["explore_latent_likes"] for r in rs) / max(1.0, sum(r["explore_n"] for r in rs)), 3
                ),
            }
            for base in ("current", "random"):
                if policy == base:
                    continue
                e[f"paired@40_vs_{base}"] = {
                    m: paired_ci(
                        [idx[(s, policy)][f"{m}@40"] for s in seeds],
                        [idx[(s, base)][f"{m}@40"] for s in seeds],
                        rng,
                    )
                    for m in ("found", "touched", "hits", "auc", "latent_auc", "latent_auc_feat")
                }
            ek[policy] = e
        e2 = ek["maxmin_sf"]
        e2["paired@40_vs_maxmin"] = {
            m: paired_ci(
                [idx[(s, "maxmin_sf")][f"{m}@40"] for s in seeds],
                [idx[(s, "maxmin")][f"{m}@40"] for s in seeds],
                rng,
            )
            for m in ("found", "activated", "hits", "auc")
        }
        out[kind] = ek
    return out


# ---- 실험 M: 인상 경유 전이 다시 보기 (목표 분야 정답을 모델 입력에서 떼고, 결측 처리를 하나씩) ------
# 인상(perception) 값은 SigLIP2와 CLIP이 둘 다 상위 30% 또는 하위 30%라고 할 때만 있다 (나머지 약 60%는 결측).
# 그래서 결측은 대부분 "중간이거나 두 모델이 엇갈림"이다. 목표 분야 이미지의 인상 값은 정답으로만 쓰고
# 모델에는 주지 않는다 (oracle만 예외: E와 같은 순환 설정을 상한으로 남김).
KINDS_M: tuple[str, ...] = ("perc_u", "perc_n", "attr", "region")
M_TARGETS: tuple[str, ...] = E_TARGETS
M_METHODS: tuple[str, ...] = (
    "oracle",  # 목표 분야 실제 인상 값을 그대로 씀 (E의 설정, 순환 상한)
    "neutral",  # 목표 분야 인상 = 결측 취급(0). 다리 없음
    "exclude",  # neutral과 같고, 인상이 하나도 없는 이미지의 응답은 학습에서 뺌
    "meas_src",  # 목표 분야 인상 = 계측 속성 릿지 (출발 분야의 아는 값으로만 학습)
    "meas_imp",  # meas_src + 출발 분야 결측도 릿지로 채움 (결측 = 중립 대신 추정)
    "style_src",  # 목표 분야 인상 = 스타일 임베딩 릿지 (출발 분야로만 학습)
    "meas_leak",  # meas_src와 같되 릿지를 목표 분야 아는 값까지 넣어 학습 (E의 누출 설정)
)
M_THR = 1.2
M_RIDGE = 1.0


def _m_ridge(x: NDArray[np.float64], y: NDArray[np.float64], train: NDArray[np.bool_]) -> NDArray[np.float64]:
    xs = (x - x[train].mean(0)) / (x[train].std(0) + 1e-9)
    xs = np.concatenate([xs, np.ones((len(xs), 1))], axis=1)
    w = np.linalg.solve(xs[train].T @ xs[train] + M_RIDGE * np.eye(xs.shape[1]), xs[train].T @ y[train])
    return np.asarray(xs @ w, dtype=np.float64)


def _m_perception(release: Release, target: str, method: str) -> NDArray[np.float64]:
    key = f"m_perc:{target}:{method}"
    cache = release._cache  # noqa: SLF001
    if key in cache:
        return cache[key]  # type: ignore[no-any-return]
    src = release.strata != target
    meas = np.stack([_zcol(release, release.attribute_infos[c].id) for c in release.measured_columns()], 1)
    cols = []
    for pid in _perc_ids(release):
        v = release.attributes[:, release.attribute_column[pid]].astype(np.float64) - 0.5
        known = ~np.isnan(v)
        out = np.where(known & src, v, 0.0)
        if method == "oracle":
            out = np.where(known, v, 0.0)
        elif method in ("meas_src", "meas_imp", "meas_leak", "style_src"):
            train = known & src if method != "meas_leak" else known
            x = release.style.astype(np.float64) if method == "style_src" else meas
            pred = _m_ridge(x, np.nan_to_num(v), train)
            out[~src] = pred[~src]
            if method == "meas_imp":
                out[src & ~known] = pred[src & ~known]
        cols.append(out)
    arr = np.stack(cols, axis=1)
    cache[key] = arr
    return arr


def m_user(release: Release, config: EngineConfig, kind: str, seed: int, idio: float = 0.3) -> PrdUser:
    if kind == "attr":
        return feature_user(release, seed, k=int(np.random.default_rng(seed).integers(1, 3)))
    if kind == "region":
        pu = region_user(release, config, seed)
        u = np.zeros(len(release.references))
        for r in pu.user.regions:
            u[list(r)] = 2.0
        pu.user.utility = u
        return pu
    rng = np.random.default_rng(seed)
    pid = str(rng.choice(_perc_ids(release)))
    sign = float(rng.choice([-1.0, 1.0]))
    v = release.attributes[:, release.attribute_column[pid]].astype(np.float64) - 0.5
    known = ~np.isnan(v)
    # 결측 이미지의 속마음 인상: perc_n은 정확히 중간, perc_u는 중간 구간(백분위 0.3~0.7) 안의 무작위 값
    fill = np.zeros(len(v)) if kind == "perc_n" else rng.uniform(-0.2, 0.2, size=len(v))
    p = np.where(known, v, fill)
    u = np.sqrt(1 - idio) * sign * _std(p) + np.sqrt(idio) * _idio(release, rng)
    pu = PrdUser(_from_utility(release, u, seed), [(pid, "high" if sign > 0 else "low")])
    pu.meta["known"] = known.tolist()
    pu.meta["pid"] = pid
    pu.meta["sign"] = sign
    return pu


def run_m(path: str, kind: str, seed: int) -> list[dict[str, Any]] | None:
    """출발 분야에서만 평가 30장. 목표 분야 이미지는 보여주지도, 그 인상 값을 모델에 주지도 않는다 (oracle 제외)."""
    from engine.hypothesis import FeatureSpace
    from eval.simulator.fair import spearman

    release = _release(path)
    config = DEFAULT_CONFIG
    pu = m_user(release, config, kind, seed)
    known = np.array(pu.meta.get("known", [True] * len(release.references)))
    util = np.asarray(pu.user.utility, dtype=np.float64)
    liked = np.zeros(len(release.references), dtype=bool)
    for r in pu.user.regions:
        liked[list(r)] = True
    base = feature_space(release, ("attribute", "style"))
    pnames = [f"{p}~" for p in _perc_ids(release)]
    any_perc = np.zeros(len(release.references), dtype=bool)
    for pid in _perc_ids(release):
        any_perc |= ~np.isnan(release.attributes[:, release.attribute_column[pid]])
    n_ref = len(release.references)
    rows = []
    for target in M_TARGETS:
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
        mus: dict[str, NDArray[np.float64]] = {"gp": fit(release, res.responses, config).mu}
        h0 = fit_hypotheses(
            release,
            res.responses,
            config,
            FeatureSpace((), (), np.zeros((n_ref, 0)), np.zeros(0)),
            image_var=1.0,
        )
        mus["image_only"] = h0.mu
        hb = fit_hypotheses(release, res.responses, config, base, image_var=0.5)
        mus["no_perc"] = hb.mu
        for method in M_METHODS:
            sp = _space_with(release, _m_perception(release, target, method), pnames, ("attribute", "style"))
            resp = res.responses
            if method == "exclude":
                resp = [
                    r
                    for r in resp
                    if r.reference_id is None
                    or r.kind != "rating"
                    or any_perc[release.ref_index[r.reference_id]]
                ]
            h = fit_hypotheses(release, resp, config, sp, image_var=0.5)
            mus[method] = h.mu
            z = dict(zip(h.names, h.z.tolist(), strict=True))
            pid = pu.meta.get("pid")
            if pid is not None:
                zt = z[f"{pid}~"] * pu.meta["sign"]
                out[f"{method}.right"] = float(zt >= M_THR)
                out[f"{method}.wrong_sign"] = float(zt <= -M_THR)
                out[f"{method}.z"] = float(zt)
            out[f"{method}.false_perc"] = float(
                sum(1 for nm in pnames if nm != f"{pid}~" and abs(z[nm]) >= M_THR)
            )
        for name, mu in mus.items():
            out[f"{name}.auc"] = auc(mu[rows_t], liked[rows_t])
            out[f"{name}.rho"] = spearman(mu[rows_t], util[rows_t])
        rows.append(out)
    return rows


def summarize_m(rows: list[dict[str, Any]]) -> dict[str, Any]:
    rng = np.random.default_rng(0)
    models = ("gp", "image_only", "no_perc", *M_METHODS)
    out: dict[str, Any] = {}
    for kind in sorted({r["kind"] for r in rows}):
        for target in (*M_TARGETS, "all"):
            rs = [r for r in rows if r["kind"] == kind and (target == "all" or r["target"] == target)]
            if not rs:
                continue
            e: dict[str, Any] = {
                "n": len(rs),
                "base_rate": round(float(np.mean([r["base_rate"] for r in rs])), 3),
            }
            e["auc"] = {m: round(float(np.nanmean([r[f"{m}.auc"] for r in rs])), 4) for m in models}
            e["rho"] = {m: round(float(np.nanmean([r[f"{m}.rho"] for r in rs])), 4) for m in models}
            e["false_perc"] = {
                m: round(float(np.mean([r[f"{m}.false_perc"] for r in rs])), 3) for m in M_METHODS
            }
            if "oracle.right" in rs[0]:
                e["right"] = {m: round(float(np.mean([r[f"{m}.right"] for r in rs])), 3) for m in M_METHODS}
                e["wrong_sign"] = {
                    m: round(float(np.mean([r[f"{m}.wrong_sign"] for r in rs])), 3) for m in M_METHODS
                }
            if target == "all":
                e["paired_auc_vs_neutral"] = {
                    m: paired_ci([r[f"{m}.auc"] for r in rs], [r["neutral.auc"] for r in rs], rng)
                    for m in models
                    if m != "neutral"
                }
                e["paired_auc_vs_gp"] = {
                    m: paired_ci([r[f"{m}.auc"] for r in rs], [r["gp.auc"] for r in rs], rng)
                    for m in models
                    if m != "gp"
                }
                e["paired_auc_meas_imp_vs_meas_src"] = paired_ci(
                    [r["meas_imp.auc"] for r in rs], [r["meas_src.auc"] for r in rs], rng
                )
                e["paired_auc_meas_leak_vs_meas_src"] = paired_ci(
                    [r["meas_leak.auc"] for r in rs], [r["meas_src.auc"] for r in rs], rng
                )
            out[f"{kind}|{target}"] = e
    return out


# ---- 실험 F2: 분야별 취향 다시 보기 (부분 공유 방식과 새 사용자 유형) ------------------------
# 같은 세션(평가 40장)을 모델만 바꿔 읽는다. 모델 차이는 분야별 편차의 사전분포 하나씩.
KINDS_F2: tuple[str, ...] = ("shared", "flip_half", "exception", "importance", "indifferent")
F2_MODELS: tuple[str, ...] = (
    "gp",
    "shared",
    "hier",
    "hier_big",
    "zerosum",
    "simkernel",
    "sparse",
    "shared_ard",
    "sel",
)
F2_TAU = 0.02
F2_CLAIM = 1.5


def f2_user(release: Release, kind: str, seed: int, idio: float = 0.3) -> PrdUser:
    """속성 a의 분야별 가중치가 사용자 유형마다 다르고, 속성 b는 모든 분야 공통."""
    rng = np.random.default_rng(seed)
    a, b = (str(x) for x in rng.choice(_measured_ids(release), size=2, replace=False))
    strata = sorted(set(release.strata.tolist()))
    sa = float(rng.choice([-1.0, 1.0]))
    w = {st: sa for st in strata}
    if kind == "flip_half":
        for st in rng.choice(strata, size=len(strata) // 2, replace=False).tolist():
            w[str(st)] = -sa
    elif kind == "exception":
        w[str(rng.choice(strata))] = -sa
    elif kind == "importance":
        strong = set(str(x) for x in rng.choice(strata, size=len(strata) // 2, replace=False))
        w = {st: sa * (1.0 if st in strong else 0.25) for st in strata}
    elif kind == "indifferent":
        w[str(rng.choice(strata))] = 0.0
    wd = np.array([w[st] for st in release.strata])
    sb = float(rng.choice([-1.0, 1.0]))
    lin = _std(0.8 * wd * _zcol(release, a) + 0.5 * sb * _zcol(release, b))
    u = np.sqrt(1 - idio) * lin + np.sqrt(idio) * _idio(release, rng)
    pu = PrdUser(_from_utility(release, u, seed), [(b, "high" if sb > 0 else "low")])
    pu.meta.update({"a": a, "b": b, "w": w})
    return pu


def _domain_sim(release: Release, length: float = 0.5) -> NDArray[np.float64]:
    strata = sorted(set(release.strata.tolist()))
    m = np.stack([release.style[release.strata == st].mean(0) for st in strata]).astype(np.float64)
    m = m / np.linalg.norm(m, axis=1, keepdims=True)
    return np.asarray(np.exp(-(1.0 - m @ m.T) / length), dtype=np.float64)


def f2_space(release: Release, mode: str) -> Any:
    """공통 특징 + (계측 속성 × 분야) 편차. mode에 따라 편차의 사전 공분산만 바꾼다."""
    from engine.hypothesis import FeatureSpace

    key = f"f2_space:{mode}"
    cache = release._cache  # noqa: SLF001
    if key in cache:
        return cache[key]
    base = domain_space(release, F2_TAU)
    nb = len(feature_space(release).names)
    strata = sorted(set(release.strata.tolist()))
    k = len(strata)
    tau = {"hier": F2_TAU, "hier_big": 0.1}.get(mode, F2_TAU)
    p = len(base.names)
    cov = np.zeros((p, p))
    cov[:nb, :nb] = np.diag(base.prior_var[:nb])
    if mode == "zerosum":
        blk = tau * (np.eye(k) - np.ones((k, k)) / k) * k / (k - 1)
    elif mode == "simkernel":
        blk = tau * _domain_sim(release)
    else:
        blk = tau * np.eye(k)
    for j in range(len(_measured_ids(release))):
        s = nb + j * k
        cov[s : s + k, s : s + k] = blk
    fs = FeatureSpace(base.names, base.groups, base.phi, np.diag(cov).copy(), prior_cov=cov)
    cache[key] = fs
    return fs


def run_f2(path: str, kind: str, seed: int) -> dict[str, Any] | None:
    from engine.hypothesis import fit_hypotheses_ard
    from eval.simulator.fair import spearman

    release = _release(path)
    config = DEFAULT_CONFIG
    pu = f2_user(release, kind, seed)
    hold = holdout_rows(release)
    truth = np.zeros(len(release.references), dtype=bool)
    for r in pu.user.regions:
        truth[list(r)] = True
    excl = tuple(release.references[i].id for i in hold.tolist())
    res = run_session(
        release, pu.user, config, policy="engine", max_ratings=40, seed=seed, track_found=False, exclude=excl
    )
    pre = res.responses
    shown = {release.ref_index[r.reference_id] for r in pre if r.reference_id}
    eval_rows = np.array(
        [i for i in range(len(release.references)) if i not in shown and release.displayable[i]]
    )
    w = pu.meta["w"]
    out: dict[str, Any] = {"kind": kind, "seed": seed, "a": pu.meta["a"]}
    hs = fit_hypotheses(release, pre, config, feature_space(release), image_var=0.5)
    mus: dict[str, NDArray[np.float64]] = {"gp": fit(release, pre, config).mu, "shared": hs.mu}
    loo = {"shared": hs.loo_mse}
    claims: dict[str, list[tuple[str, float]]] = {}
    for mode in ("hier", "hier_big", "zerosum", "simkernel"):
        h = fit_hypotheses(release, pre, config, f2_space(release, mode), image_var=0.5)
        mus[mode] = h.mu
        loo[mode] = h.loo_mse
        claims[mode] = [(n, z) for n, z in zip(h.names, h.z, strict=True) if "@" in n and abs(z) >= F2_CLAIM]
    # 사용자마다 LOO로 공유 정도를 고름 (공통만 / 작은 편차 / 큰 편차)
    pick = min(("shared", "hier", "hier_big"), key=lambda m: loo[m])
    mus["sel"] = mus[pick]
    out["sel_pick"] = pick
    # 편차 없이 특징 사전분산만 ARD로 다시 정함 (sparse와 한 변수만 다르게)
    mus["shared_ard"] = fit_hypotheses_ard(release, pre, config, feature_space(release), image_var=0.5).mu
    ha = fit_hypotheses_ard(release, pre, config, domain_space(release, F2_TAU), image_var=0.5)
    mus["sparse"] = ha.mu
    claims["sparse"] = [
        (n, z) for n, z in zip(ha.names, ha.z, strict=True) if "@" in n and abs(z) >= F2_CLAIM
    ]
    za = _zcol(release, pu.meta["a"])
    for name, mu in mus.items():
        out[f"{name}.auc"] = auc(mu[hold], truth[hold])
        slopes: dict[str, float] = {}
        for st in w:
            r = eval_rows[release.strata[eval_rows] == st]
            if len(r) >= 10:
                slopes[st] = spearman(mu[r], za[r])
        sign_ok = [np.sign(v) == np.sign(w[st]) and abs(v) >= 0.1 for st, v in slopes.items() if w[st] != 0]
        out[f"{name}.domain_sign"] = float(np.mean(sign_ok)) if sign_ok else float("nan")
        zero = [abs(v) < 0.1 for st, v in slopes.items() if w[st] == 0]
        out[f"{name}.indiff"] = float(np.mean(zero)) if zero else float("nan")
        mins = [st for st in slopes if np.sign(w[st]) != np.sign(np.median(list(w.values())))]
        exc = [np.sign(slopes[st]) == np.sign(w[st]) and abs(slopes[st]) >= 0.1 for st in mins if w[st] != 0]
        out[f"{name}.minority_sign"] = float(np.mean(exc)) if exc else float("nan")
        st_list = [st for st in slopes]
        out[f"{name}.slope_rank"] = (
            spearman(np.array([abs(slopes[s]) for s in st_list]), np.array([abs(w[s]) for s in st_list]))
            if len({abs(w[s]) for s in st_list}) > 1
            else float("nan")
        )
    for mode, cl in claims.items():
        good = 0
        for n, z in cl:
            aid, st = n.split("@")
            dev = w.get(st, 0.0) - float(np.mean(list(w.values())))
            if aid == pu.meta["a"] and abs(dev) > 1e-9 and np.sign(z) == np.sign(dev):
                good += 1
        out[f"{mode}.claims"] = float(len(cl))
        out[f"{mode}.good_claims"] = float(good)
    return out


def summarize_f2(rows: list[dict[str, Any]]) -> dict[str, Any]:
    rng = np.random.default_rng(0)
    out: dict[str, Any] = {}
    mets = ("auc", "domain_sign", "indiff", "minority_sign", "slope_rank")
    for kind in sorted({r["kind"] for r in rows}):
        rs = [r for r in rows if r["kind"] == kind]
        e: dict[str, Any] = {"n": len(rs)}
        for m in F2_MODELS:
            e[m] = {k: round(float(np.nanmean([r[f"{m}.{k}"] for r in rs])), 3) for k in mets}
            if f"{m}.claims" in rs[0]:
                e[m]["claims"] = round(float(np.mean([r[f"{m}.claims"] for r in rs])), 2)
                e[m]["good_claims"] = round(float(np.mean([r[f"{m}.good_claims"] for r in rs])), 2)
        e["paired_vs_shared"] = {
            m: {
                k: paired_ci([r[f"{m}.{k}"] for r in rs], [r[f"shared.{k}"] for r in rs], rng)
                for k in ("auc", "domain_sign", "minority_sign")
            }
            for m in F2_MODELS
            if m != "shared"
        }
        e["paired_vs_hier"] = {
            m: {
                k: paired_ci([r[f"{m}.{k}"] for r in rs], [r[f"hier.{k}"] for r in rs], rng)
                for k in ("auc", "domain_sign", "minority_sign")
            }
            for m in ("hier_big", "zerosum", "simkernel", "sparse", "sel")
        }
        e["sparse_vs_shared_ard"] = {
            k: paired_ci([r[f"sparse.{k}"] for r in rs], [r[f"shared_ard.{k}"] for r in rs], rng)
            for k in ("auc", "domain_sign", "minority_sign")
        }
        picks = [r["sel_pick"] for r in rs]
        e["sel_picks"] = {p: picks.count(p) for p in sorted(set(picks))}
        out[kind] = e
    return out


# ---- 실험 C2: 온톨로지를 질문 만들기에만 쓰기 (경쟁 가설, 새 가설) ------------------------
# L과 같은 틀: 평가 24장(공통) 뒤 비교 12쌍. 정책만 바꾼다. 온톨로지는 사전분포나 전파에 쓰지 않는다.
KINDS_C2: tuple[str, ...] = ("concept", "typattr", "both_sa", "anti_rel", "feat")
C2_POLICIES: tuple[str, ...] = ("rate", "random", "confirm", "discrim", "onto_disc", "onto_gen", "onto_gate")


def _c2_related(release: Release, truth: list[tuple[str, str]]) -> set[str]:
    from engine.hypothesis import ontology_links

    fs = feature_space(release)
    names = {n for n, _ in truth}
    rel: set[str] = set()
    for si, aj, _ in ontology_links(release, fs):
        s_n, a_n = fs.names[si], fs.names[aj]
        if s_n in names:
            rel.add(a_n)
        if a_n in names:
            rel.add(s_n)
    return rel - names


def c2_user(
    release: Release, config: EngineConfig, kind: str, seed: int, idio: float = 0.3
) -> PrdUser | None:
    from engine.hypothesis import ontology_links

    if kind in ("concept", "typattr", "feat"):
        pu = make_prd_user(release, config, kind, seed)
    else:
        rng = np.random.default_rng(seed)
        fs = feature_space(release)
        links = ontology_links(release, fs)
        si, aj, sign = links[int(rng.integers(len(links)))]
        s_n, a_n = fs.names[si], fs.names[aj]
        member = _std((fs.phi[:, si] > 0).astype(np.float64))
        za = _std(sign * _zcol(release, a_n))
        if kind == "both_sa":
            # 관계대로 좋아함: 양식 S도, S의 전형 속성 A도
            lin = _std(member + za)
            truth = [(s_n, "high"), (a_n, "high" if sign > 0 else "low")]
        else:
            # 관계를 거스름: S는 좋아하지만 S의 전형 속성 A는 싫어함 (S 안의 비전형 이미지를 좋아함)
            lin = _std(member - za)
            truth = [(s_n, "high"), (a_n, "low" if sign > 0 else "high")]
        u = np.sqrt(1 - idio) * lin + np.sqrt(idio) * _idio(release, rng)
        pu = PrdUser(_from_utility(release, u, seed), truth)
        pu.meta["style"] = s_n
    pu.meta["related"] = sorted(_c2_related(release, pu.truth))
    return pu


def run_c2(path: str, kind: str, seed: int) -> dict[str, Any] | None:
    return _run_l(path, kind, seed, plant=False, policies=C2_POLICIES, user_fn=c2_user)


def summarize_c2(rows: list[dict[str, Any]]) -> dict[str, Any]:
    rng = np.random.default_rng(0)
    out: dict[str, Any] = {}
    keys = ("tp@1.2", "fp@1.2", "proxy_fp@1.2", "tp@1.0", "fp@1.0", "proxy_fp@1.0", "auc", "w_new")
    groups = {k: [r for r in rows if r["kind"] == k] for k in sorted({r["kind"] for r in rows})}
    for kind, rs in groups.items():
        ek: dict[str, Any] = {
            "n": len(rs),
            "related_mean": round(float(np.mean([len(r.get("related", ())) for r in rs])), 2),
            "k0": {k: round(float(np.nanmean([r["k0"][k] for r in rs])), 3) for k in keys},
        }
        for pol in C2_POLICIES:
            e = {k: round(float(np.nanmean([r[pol]["k12"][k] for r in rs])), 3) for k in keys}
            if pol != "rate":
                tg = [x for r in rs for x in r[pol]["targets"]]
                e["onto_used"] = round(len([x for x in tg if x[1] is not None]) / max(1, 12 * len(rs)), 3)
            ek[pol] = e
        pc: dict[str, Any] = {}
        for pol in ("onto_disc", "onto_gen", "onto_gate", "discrim"):
            for ref in ("confirm", "random"):
                pc[f"{pol} - {ref}"] = {
                    k: paired_ci([r[pol]["k12"][k] for r in rs], [r[ref]["k12"][k] for r in rs], rng)
                    for k in ("tp@1.2", "fp@1.2", "proxy_fp@1.2", "auc")
                }
        pc["onto_disc - discrim"] = {
            k: paired_ci([r["onto_disc"]["k12"][k] for r in rs], [r["discrim"]["k12"][k] for r in rs], rng)
            for k in ("tp@1.2", "fp@1.2", "proxy_fp@1.2", "auc")
        }
        ek["paired"] = pc
        out[kind] = ek
    return out


EXPERIMENTS = {
    "A": (run_a, summarize_a, KINDS_A),
    "B": (run_b, summarize_b, KINDS_A),
    "C": (run_c, summarize_c, KINDS_C),
    "D": (run_d, summarize_d, KINDS_D),
    "E": (run_e, summarize_e, KINDS_E),
    "F": (run_f, summarize_f, KINDS_F),
    "G": (run_g, summarize_g, KINDS_G),
    "H": (run_h, summarize_h, KINDS_H),
    "H2": (run_h2, summarize_h2, KINDS_H),
    "I": (run_i, summarize_i, KINDS_I),
    "T": (run_t, summarize_t, KINDS_T),
    "J": (run_j, summarize_j, KINDS_J),
    "L": (run_l, summarize_l, KINDS_L),
    "L2": (run_l2, summarize_l, KINDS_L),
    "L3": (run_l3, summarize_l, KINDS_L),
    "R": (run_r, summarize_r, KINDS_R),
    "K": (run_k, summarize_k, KINDS_K),
    "O": (run_o, summarize_o, KINDS_O),
    "N": (run_n, summarize_n, KINDS_N),
    "Q": (run_q, summarize_q, KINDS_Q),
    "M": (run_m, summarize_m, KINDS_M),
    "F2": (run_f2, summarize_f2, KINDS_F2),
    "C2": (run_c2, summarize_c2, KINDS_C2),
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
