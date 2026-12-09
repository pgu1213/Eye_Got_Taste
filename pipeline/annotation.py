"""주석 파이프라인 (docs/annotation-pipeline.md).

명령 네 개: annotation-sample(표본 고정), agreement(일치도), promote(승격 변경 파일), probes(프로브 재학습).
관리자 API도 같은 함수를 쓴다. 이 모듈은 kb/를 직접 고치지 않는다.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import warnings
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import numpy as np
from numpy.typing import NDArray

Level = Literal["nominal", "ordinal", "interval", "ratio"]

ROOT = Path(__file__).resolve().parent.parent
MANIFESTS = ROOT / "data" / "manifests"
REPORTS = ROOT / "eval" / "reports"
CHANGES = ROOT / "data" / "kb-changes"

ALPHA_CONFIRMED = 0.800
ALPHA_TENTATIVE = 0.667
MEASURED_RHO_MIN = 0.6
MISSING_MAX = 0.20
PROBE_SHARE = 0.90


@dataclass(frozen=True)
class AnnotationRow:
    annotator_id: str
    reference_id: str
    attribute_id: str
    value: int | None
    guideline_version: int
    round: int
    created_at: str = ""


# ---- 표본 ----------------------------------------------------------------
def annotation_attributes(release: Any) -> list[str]:
    """주석 대상: 속성(계측과 모델)과 감상. 상태가 reviewed나 held인 것."""
    out = []
    for c in release.concepts.values():
        if c.kind in {"attribute", "perception"} and c.status in {"reviewed", "held"}:
            out.append(c.id)
    return sorted(out)


def sample(release: Any, n: int = 150, seed: int = 1) -> list[str]:
    """갈래 비율을 풀과 같게 하고, 갈래 안에서는 스타일 공간 k-center로 고른다. 속성별 양 끝 구간을 채운다."""
    refs = [r for r in release.references if r.rights.displayable]
    idx = np.array([r.row for r in refs])
    n = min(n, len(refs))
    rng = np.random.default_rng(seed)
    strata = [r.stratum for r in refs]
    uniq = sorted(set(strata))
    counts = {s: strata.count(s) for s in uniq}
    quota = {s: max(1, round(n * counts[s] / len(refs))) for s in uniq}
    while sum(quota.values()) > n:
        quota[max(quota, key=lambda s: quota[s])] -= 1
    while sum(quota.values()) < n:
        quota[max(uniq, key=lambda s: counts[s] - quota[s])] += 1
    sim = np.asarray(release.sim, dtype=np.float64)
    chosen: list[int] = []
    for s in uniq:
        pool = [int(i) for i, st in zip(idx, strata, strict=True) if st == s]
        if not pool:
            continue
        start = pool[int(rng.integers(len(pool)))]
        pick = [start]
        best = sim[start, pool].copy()
        while len(pick) < min(quota[s], len(pool)):
            order = np.lexsort((np.array(pool), best))
            nxt = next(pool[int(j)] for j in order if pool[int(j)] not in pick)
            pick.append(nxt)
            best = np.maximum(best, sim[nxt, pool])
        chosen.extend(pick)
    # 속성별 하위 20%, 상위 20%가 각각 표본의 10% 이상(150장이면 15장) 들어가도록 바꿔 넣는다
    need = max(1, int(math.ceil(n * 0.1)))
    attrs = np.asarray(release.attributes, dtype=np.float64)
    for col in range(attrs.shape[1]):
        v = attrs[idx, col]
        if np.isnan(v).all():
            continue
        lo_cut, hi_cut = np.nanpercentile(v, 20), np.nanpercentile(v, 80)
        for side in ("lo", "hi"):

            def inside(
                i: int, side: str = side, col: int = col, lo: float = lo_cut, hi: float = hi_cut
            ) -> bool:
                x = attrs[i, col]
                return bool(x <= lo) if side == "lo" else bool(x >= hi)

            have = [i for i in chosen if inside(i)]
            spare = [int(i) for i in idx if int(i) not in chosen and inside(int(i))]
            rng.shuffle(spare)
            while len(have) < need and spare:
                out_i = next((i for i in reversed(chosen) if not inside(i)), None)
                if out_i is None:
                    break
                chosen.remove(out_i)
                new_i = spare.pop()
                chosen.append(new_i)
                have.append(new_i)
    ids = [release.references[i].id for i in chosen]
    return sorted(ids)


def order_for(annotator_id: str, reference_ids: Sequence[str]) -> list[str]:
    """주석자마다 다른 고정 순서."""
    return sorted(reference_ids, key=lambda r: hashlib.sha256(f"{annotator_id}|{r}".encode()).hexdigest())


def sample_path(round_: int) -> Path:
    return MANIFESTS / f"annotation_sample_r{round_}.json"


def load_sample(round_: int) -> list[str] | None:
    p = sample_path(round_)
    if not p.exists():
        return None
    return list(json.loads(p.read_text(encoding="utf-8"))["reference_ids"])


# ---- 일치도 ---------------------------------------------------------------
def latest_rows(rows: Iterable[AnnotationRow]) -> dict[tuple[str, str, str], AnnotationRow]:
    """고치면 새 행을 만들므로 (주석자, 참조, 속성)마다 마지막 행만 쓴다. 입력은 시간 순서."""
    out: dict[tuple[str, str, str], AnnotationRow] = {}
    for r in rows:
        out[(r.annotator_id, r.reference_id, r.attribute_id)] = r
    return out


def matrix(
    rows: dict[tuple[str, str, str], AnnotationRow], attribute_id: str
) -> tuple[NDArray[np.float64], list[str], list[str]]:
    annotators = sorted({k[0] for k in rows if k[2] == attribute_id})
    items = sorted({k[1] for k in rows if k[2] == attribute_id})
    m = np.full((len(annotators), len(items)), np.nan)
    ai = {a: i for i, a in enumerate(annotators)}
    ii = {x: i for i, x in enumerate(items)}
    for (a, ref, att), r in rows.items():
        if att == attribute_id and r.value is not None:
            m[ai[a], ii[ref]] = float(r.value)
    return m, annotators, items


def alpha(data: NDArray[np.float64], level: Level = "ordinal") -> float:
    import krippendorff

    usable = (~np.isnan(data)).sum(axis=0) >= 2
    if usable.sum() < 2:
        return float("nan")
    vals = data[:, usable]
    if len(np.unique(vals[~np.isnan(vals)])) < 2:
        return 1.0
    return float(krippendorff.alpha(reliability_data=vals, level_of_measurement=level))


def alpha_ci(
    data: NDArray[np.float64], *, n_boot: int = 1000, seed: int = 0, level: Level = "ordinal"
) -> tuple[float, float]:
    rng = np.random.default_rng(seed)
    k = data.shape[1]
    if k < 2:
        return (float("nan"), float("nan"))
    vals = []
    for _ in range(n_boot):
        cols = rng.integers(0, k, size=k)
        a = alpha(data[:, cols], level)
        if not math.isnan(a):
            vals.append(a)
    if not vals:
        return (float("nan"), float("nan"))
    return (float(np.percentile(vals, 2.5)), float(np.percentile(vals, 97.5)))


def _rank(x: NDArray[np.float64]) -> NDArray[np.float64]:
    order = np.argsort(x, kind="mergesort")
    r = np.empty(len(x))
    r[order] = np.arange(len(x), dtype=np.float64)
    for v in np.unique(x):
        m = x == v
        if m.sum() > 1:
            r[m] = r[m].mean()
    return r


def spearman(a: NDArray[np.float64], b: NDArray[np.float64]) -> float:
    ok = ~(np.isnan(a) | np.isnan(b))
    if ok.sum() < 3:
        return float("nan")
    ra, rb = _rank(a[ok]), _rank(b[ok])
    if ra.std() == 0 or rb.std() == 0:
        return float("nan")
    return float(np.corrcoef(ra, rb)[0, 1])


def decision_for(a: float) -> str:
    if math.isnan(a):
        return "insufficient"
    if a >= ALPHA_CONFIRMED:
        return "confirmed"
    if a >= ALPHA_TENTATIVE:
        return "tentative"
    return "not_promoted"


def agreement(
    rows: Iterable[AnnotationRow],
    attributes: Sequence[str],
    *,
    round_: int,
    current: dict[str, dict[str, float]] | None = None,
    n_boot: int = 1000,
    seed: int = 0,
) -> dict[str, Any]:
    """속성별 {alpha, ci_low, ci_high, n_items, n_annotators, missing_rate, human_vs_current, annotator_rho, decision}."""
    rows_r = [r for r in rows if r.round == round_]
    if not rows_r:
        return {"status": "no_annotations", "round": round_, "attributes": []}
    latest = latest_rows(rows_r)
    out = []
    enough = False
    for att in attributes:
        versions = {r.guideline_version for k, r in latest.items() if k[2] == att}
        if not versions:
            continue
        gv = max(versions)  # 버전이 다른 주석은 섞지 않는다: 가장 최신 지침서 버전만
        sub = {k: r for k, r in latest.items() if k[2] == att and r.guideline_version == gv}
        m, annotators, items = matrix(sub, att)
        total_cells = len(sub)
        missing = sum(1 for r in sub.values() if r.value is None)
        a = alpha(m) if len(annotators) >= 2 else float("nan")
        lo, hi = (
            alpha_ci(m, n_boot=n_boot, seed=seed) if len(annotators) >= 2 else (float("nan"), float("nan"))
        )
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            med = np.nanmedian(m, axis=0) if m.size and not np.isnan(m).all() else np.full(len(items), np.nan)
        per_annotator = {}
        for i, who in enumerate(annotators):
            others = np.delete(m, i, axis=0)
            if others.shape[0] == 0 or np.isnan(others).all():
                continue
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                om = np.nanmedian(others, axis=0)
            per_annotator[who] = _round(spearman(m[i], om))
        hv = float("nan")
        if current and att in current:
            cur = np.array([current[att].get(x, np.nan) for x in items], dtype=np.float64)
            hv = spearman(med, cur)
        if len(annotators) >= 2:
            enough = True
        out.append(
            {
                "id": att,
                "guideline_version": gv,
                "alpha": _round(a),
                "ci_low": _round(lo),
                "ci_high": _round(hi),
                "n_items": len(items),
                "n_annotators": len(annotators),
                "missing_rate": _round(missing / total_cells if total_cells else 0.0),
                "missing_over_limit": bool(total_cells and missing / total_cells > MISSING_MAX),
                "human_vs_current": _round(hv),
                "annotator_rho": per_annotator,
                "decision": decision_for(a) if len(annotators) >= 2 else "insufficient",
            }
        )
    return {"status": "ok" if enough else "insufficient", "round": round_, "attributes": out}


def _round(x: float) -> float | None:
    return None if x is None or (isinstance(x, float) and math.isnan(x)) else round(float(x), 4)


# ---- 승격 -----------------------------------------------------------------
def promotion_changes(
    report: dict[str, Any], kind_of: dict[str, str], tier_of: dict[str, str]
) -> dict[str, Any]:
    """승격 규칙을 적용한 변경 목록. kb/를 직접 고치지 않고 사람이 확인할 파일 내용만 만든다."""
    changes = []
    for a in report.get("attributes", []):
        d = a["decision"]
        if d not in {"confirmed", "tentative"}:
            changes.append(
                {"concept": a["id"], "action": "keep", "reason": f"alpha {a['alpha']} < {ALPHA_TENTATIVE}"}
            )
            continue
        item: dict[str, Any] = {
            "concept": a["id"],
            "action": "set_tier",
            "from": tier_of.get(a["id"]),
            "to": "H",
            "tentative": d == "tentative",
            "alpha": a["alpha"],
            "ci": [a["ci_low"], a["ci_high"]],
            "round": report["round"],
        }
        if tier_of.get(a["id"]) == "M":
            rho = a.get("human_vs_current")
            item["measured_check"] = {"rho": rho, "keep_formula": rho is not None and rho >= MEASURED_RHO_MIN}
        if d == "tentative":
            item["next"] = "지침서를 고쳐 다음 라운드에서 다시 잰다"
        changes.append(item)
    return {
        "round": report["round"],
        "thresholds": {"confirmed": ALPHA_CONFIRMED, "tentative": ALPHA_TENTATIVE},
        "changes": changes,
    }


# ---- 프로브 ---------------------------------------------------------------
def probes(
    features: NDArray[np.float64], labels: dict[str, dict[int, float]], *, folds: int = 5, seed: int = 0
) -> dict[str, dict[str, float | int | None]]:
    """H 주석 중앙값(1~5)을 높음(>=4)/낮음(<=2)으로 나눠, 임베딩 위 로지스틱 프로브의 교차검증 F1을 잰다."""
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import f1_score
    from sklearn.model_selection import StratifiedKFold

    out: dict[str, dict[str, float | int | None]] = {}
    for att, vals in sorted(labels.items()):
        rows = [(i, v) for i, v in vals.items() if v <= 2 or v >= 4]
        y = np.array([1 if v >= 4 else 0 for _, v in rows])
        if len(rows) < folds * 2 or y.min() == y.max() or min(y.sum(), len(y) - y.sum()) < folds:
            out[att] = {"f1": None, "n": len(rows)}
            continue
        x = features[[i for i, _ in rows]]
        pred = np.zeros_like(y)
        for tr, te in StratifiedKFold(n_splits=folds, shuffle=True, random_state=seed).split(x, y):
            clf = LogisticRegression(max_iter=2000, C=1.0)
            clf.fit(x[tr], y[tr])
            pred[te] = clf.predict(x[te])
        out[att] = {"f1": round(float(f1_score(y, pred, average="macro")), 4), "n": len(rows)}
    return out


# ---- 명령 -----------------------------------------------------------------
def _read_rows(path: str | None) -> list[AnnotationRow]:
    if path:
        out = []
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            if line.strip():
                d = json.loads(line)
                out.append(
                    AnnotationRow(
                        d["annotator_id"],
                        d["reference_id"],
                        d["attribute_id"],
                        d.get("value"),
                        int(d.get("guideline_version", 1)),
                        int(d.get("round", 1)),
                        str(d.get("created_at", "")),
                    )
                )
        return out
    from sqlalchemy import select

    from api.db import make_engine, session_factory
    from api.models import Annotation
    from api.settings import get_settings

    sf = session_factory(make_engine(get_settings().db_url))
    with sf() as db:
        rs = db.execute(select(Annotation).order_by(Annotation.created_at, Annotation.id)).scalars()
        return [
            AnnotationRow(
                r.annotator_id,
                r.reference_id,
                r.attribute_id,
                r.value,
                r.guideline_version,
                r.round,
                r.created_at.isoformat(),
            )
            for r in rs
        ]


def current_values(release: Any) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for att, col in release.attribute_column.items():
        v = release.attributes[:, col]
        out[att] = {r.id: float(v[r.row]) for r in release.references if not math.isnan(float(v[r.row]))}
    return out


def cli(args: argparse.Namespace) -> int:
    from engine.release import load_release

    if args.cmd == "annotation-sample":
        rel = load_release(args.release)
        ids = sample(rel, n=args.n, seed=args.seed)
        MANIFESTS.mkdir(parents=True, exist_ok=True)
        p = sample_path(args.round_)
        p.write_text(
            json.dumps(
                {
                    "round": args.round_,
                    "seed": args.seed,
                    "n": len(ids),
                    "kb_version": rel.version,
                    "reference_ids": ids,
                },
                ensure_ascii=False,
                indent=1,
            )
            + "\n",
            encoding="utf-8",
        )
        print(f"표본 {len(ids)}장을 {p.relative_to(ROOT)}에 고정했습니다")
        return 0
    if args.cmd == "agreement":
        rel = load_release(getattr(args, "release", "data/release/fixture"))
        rows = _read_rows(args.annotations)
        rep = agreement(rows, annotation_attributes(rel), round_=args.round_, current=current_values(rel))
        REPORTS.mkdir(parents=True, exist_ok=True)
        p = REPORTS / f"agreement-r{args.round_}.json"
        p.write_text(json.dumps(rep, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"일치도 {rep['status']}: 속성 {len(rep['attributes'])}개 -> {p.relative_to(ROOT)}")
        return 0
    if args.cmd == "promote":
        rel = load_release(getattr(args, "release", "data/release/fixture"))
        p = REPORTS / f"agreement-r{args.round_}.json"
        if not p.exists():
            print(f"{p.relative_to(ROOT)}가 없습니다. 먼저 agreement를 실행하세요")
            return 1
        rep = json.loads(p.read_text(encoding="utf-8"))
        ch = promotion_changes(
            rep, {c.id: c.kind for c in rel.concepts.values()}, {c.id: c.tier for c in rel.concepts.values()}
        )
        CHANGES.mkdir(parents=True, exist_ok=True)
        out = CHANGES / f"promote-r{args.round_}.json"
        out.write_text(json.dumps(ch, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        n = sum(1 for c in ch["changes"] if c["action"] == "set_tier")
        print(f"승격 후보 {n}개. 변경 파일 {out.relative_to(ROOT)}를 확인한 뒤 kb/에 사람이 반영하세요")
        return 0
    if args.cmd == "probes":
        rel = load_release(args.release)
        round_ = int(str(args.labels).lstrip("r") or 1)
        rows = _read_rows(getattr(args, "annotations", None))
        latest = latest_rows(r for r in rows if r.round == round_)
        labels: dict[str, dict[int, float]] = {}
        for att in annotation_attributes(rel):
            m, _, items = matrix({k: v for k, v in latest.items() if k[2] == att}, att)
            if not items:
                continue
            with np.errstate(all="ignore"):
                med = np.nanmedian(m, axis=0)
            ri = rel.ref_index
            labels[att] = {
                ri[x]: float(v) for x, v in zip(items, med, strict=True) if x in ri and not math.isnan(v)
            }
        res = probes(np.asarray(rel.style, dtype=np.float64), labels)
        REPORTS.mkdir(parents=True, exist_ok=True)
        p = REPORTS / f"probes-r{round_}.json"
        p.write_text(json.dumps(res, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"프로브 {len(res)}개 -> {p.relative_to(ROOT)}")
        return 0
    return 2
