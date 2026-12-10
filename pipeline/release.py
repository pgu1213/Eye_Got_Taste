"""릴리스 만들기 (구현 명세 4장과 W4의 7단계).

입력(참조 레코드, 이미지, 계측값, 임베딩, 모델 합의 점수)을 받아
data/release/<버전>/ 폴더 하나를 만든다. 같은 입력이면 같은 파일 해시가 나온다.
"""

from __future__ import annotations

import io
import json
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray
from PIL import Image

from engine.release import RELEASE_FILES, image_key, sha256_file
from pipeline.attributes import (
    AGREE_MIN_SPEARMAN,
    attribute_directions,
    effect_size,
    neighbour_test,
    percentiles,
)
from pipeline.attributes import agreement as agree
from pipeline.kb import KnowledgeBase, rule_inputs
from pipeline.measure import MEASURED_ATTRIBUTES, METHODS
from pipeline.pairs import make_chips, make_pairs, make_seeds
from pipeline.style_space import build_style_space, combine

ROOT = Path(__file__).resolve().parent.parent
STYLE_MIN_REFS = 8
TYPICAL_MIN_EFFECT = 0.8
IMAGE_WIDTHS = (480, 960)


@dataclass
class ReleaseInputs:
    version: str
    references: list[dict[str, Any]]  # row 없는 참조 레코드
    images: dict[str, Image.Image | Path]
    measured: NDArray[np.float64]  # N × 12 (MEASURED_ATTRIBUTES 순서)
    palettes: NDArray[np.float64]  # N × 8 × 4
    embedding_blocks: list[tuple[NDArray[np.float64], float]]
    style_space_name: str
    kb: KnowledgeBase
    agreement: dict[str, tuple[NDArray[np.float64], NDArray[np.float64]]] = field(default_factory=dict)
    agreement_models: list[str] = field(default_factory=list)
    style_concepts: list[dict[str, Any]] = field(default_factory=list)
    extra_relations: list[dict[str, Any]] = field(default_factory=list)
    ledger_rows: list[dict[str, Any]] = field(default_factory=list)
    models: list[dict[str, Any]] = field(default_factory=list)
    build: dict[str, Any] = field(default_factory=dict)
    created_at: str = ""


def _dump_json(path: Path, obj: Any) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=1) + "\n", encoding="utf-8")


def _round(x: Any, nd: int = 6) -> Any:
    if isinstance(x, float):
        return round(x, nd)
    if isinstance(x, dict):
        return {k: _round(v, nd) for k, v in x.items()}
    if isinstance(x, list):
        return [_round(v, nd) for v in x]
    return x


def _git_commit() -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout.strip()
    except Exception:
        return "unknown"


def _save_webp(img: Image.Image, path: Path, width: int) -> None:
    im = img.convert("RGB")
    w, h = im.size
    scale = width / max(w, h)
    if scale < 1:
        im = im.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="WEBP", quality=82, method=4)
    path.write_bytes(buf.getvalue())


# KB 0.5.0: AI 생성 이미지의 비교 쌍. 바뀐 축마다 그 축에 해당하는 측정 특징 후보
GENERATED_PAIRS = Path(__file__).resolve().parent.parent / "data" / "manifests" / "generated_refs_pairs.json"
AXIS_ATTRIBUTES: dict[str, tuple[str, ...]] = {
    "palette": ("attr.color.lightness", "attr.color.chroma", "attr.color.warmth", "attr.color.hue_spread", "attr.color.contrast", "attr.color.palette_size"),
    "composition": ("attr.space.emptiness", "attr.composition.symmetry", "attr.form.density"),
    "light": ("attr.color.lightness", "attr.color.contrast"),
    "material": ("attr.texture.grain", "attr.form.coarseness"),
    "form": ("attr.form.straightness", "attr.form.coarseness", "attr.form.density"),
    "mood": ("attr.color.warmth", "attr.color.chroma", "attr.color.lightness"),
    "rendering": ("attr.texture.grain", "attr.form.coarseness", "attr.color.contrast"),
}


def generated_pairs(
    ids: list[str],
    measured: Any,
    attrs: Any,
    attr_ids: list[str],
    style: Any,
    directions: Any,
    eligible: list[str],
    path: Path = GENERATED_PAIRS,
) -> list[dict[str, Any]]:
    """생성 쌍(a, b)마다 바뀐 축의 측정 특징 중 표준화 차이(|a−b|/전체 표준편차)가 가장 큰 것을 속성으로 붙인다."""
    if not path.exists():
        return []
    pos = {rid: i for i, rid in enumerate(ids)}
    sd = np.nanstd(measured, axis=0)
    sd[sd == 0] = 1.0
    out: list[dict[str, Any]] = []
    for g in json.loads(path.read_text(encoding="utf-8")):
        a, b = f"generated:{g['a']}", f"generated:{g['b']}"
        if a not in pos or b not in pos:
            continue
        ia, ib = pos[a], pos[b]
        cands = [x for ax in g["diff_axes"] for x in AXIS_ATTRIBUTES.get(ax, ()) if x in eligible]
        cands = [x for x in dict.fromkeys(cands) if x in MEASURED_ATTRIBUTES]
        if not cands:
            continue
        z = {x: abs(measured[ia, MEASURED_ATTRIBUTES.index(x)] - measured[ib, MEASURED_ATTRIBUTES.index(x)]) / sd[MEASURED_ATTRIBUTES.index(x)] for x in cands}
        attr = max(cands, key=lambda x: (z[x], x))
        k = attr_ids.index(attr)
        d = directions[k]
        s = style[[ia, ib]].copy()
        nd = np.linalg.norm(d)
        if nd > 0:
            u = d / nd
            s = s - np.outer(s @ u, u)
        s = s / np.maximum(np.linalg.norm(s, axis=1, keepdims=True), 1e-12)
        out.append(
            {
                "id": f"pair:generated:{g['group_id']}",
                "a": a,
                "b": b,
                "attribute": attr,
                "delta": round(float(abs(attrs[ia, k] - attrs[ib, k])), 6),
                "style_distance": round(float(1.0 - s[0] @ s[1]), 6),
                "tier": "M",
                "level": "generated",
                "z": round(float(z[attr]), 6),
                "diff_axes": list(g["diff_axes"]),
            }
        )
    return out


def attribute_columns(kb: KnowledgeBase) -> list[dict[str, Any]]:
    """attributes.npy의 열: 계측 12개, 모델 합의 속성, 감상 개념 순서."""
    cmap = kb.concept_map()
    cols = [cmap[a] for a in MEASURED_ATTRIBUTES]
    cols += sorted(
        (c for c in kb.concepts if c["kind"] == "attribute" and c["tier"] == "A"), key=lambda c: c["id"]
    )
    cols += sorted((c for c in kb.concepts if c["kind"] == "perception"), key=lambda c: c["id"])
    return cols


def build_release(inputs: ReleaseInputs, out_dir: Path, *, run_check: bool = True) -> dict[str, Any]:
    kb = inputs.kb
    excluded = {e["id"] for e in kb.exclusions}
    keep = [
        i
        for i, r in enumerate(inputs.references)
        if r["id"] not in excluded and r["rights"]["displayable"] and r["rights"]["storable"]
    ]
    order = sorted(keep, key=lambda i: inputs.references[i]["id"])
    refs = [dict(inputs.references[i]) for i in order]
    measured = np.asarray(inputs.measured, dtype=np.float64)[order]
    palettes = np.asarray(inputs.palettes, dtype=np.float64)[order]
    blocks = [(np.asarray(b, dtype=np.float64)[order], w) for b, w in inputs.embedding_blocks]
    ids = [r["id"] for r in refs]
    n = len(ids)
    strata = np.array([r["stratum"] for r in refs])

    # ---- 개념과 속성 열 ------------------------------------------------
    cols = attribute_columns(kb)
    attr_ids = [c["id"] for c in cols]
    attrs = np.full((n, len(cols)), np.nan)
    attrs[:, : len(MEASURED_ATTRIBUTES)] = percentiles(measured)
    tiers_out: list[dict[str, Any]] = []
    concept_status: dict[str, str] = {}
    spearman: dict[str, float] = {}
    for j, c in enumerate(cols):
        if c["tier"] == "M":
            status = c.get("status", "reviewed")
            method = METHODS.get(c["id"], "")
        else:
            method = "model_agreement"
            status = "held"
            if c["id"] in inputs.agreement:
                p1, p2 = inputs.agreement[c["id"]]
                vals, rho = agree(np.asarray(p1)[order], np.asarray(p2)[order])
                spearman[c["id"]] = rho
                attrs[:, j] = vals
                if rho >= AGREE_MIN_SPEARMAN and int(np.sum(~np.isnan(vals))) >= 3:
                    status = "reviewed"
                else:
                    attrs[:, j] = np.nan
        concept_status[c["id"]] = status
        tiers_out.append(
            {
                "id": c["id"],
                "column": j,
                "tier": c["tier"],
                "method": method,
                "status": status,
                "kind": c["kind"],
            }
        )

    # ---- 스타일 공간 ---------------------------------------------------
    style_terms = [tuple(r.get("institution_terms", {}).get("style", [])) for r in refs]
    domain_rounds = (inputs.build.get("args") or {}).get("domain_rounds")
    space = build_style_space(combine(blocks), strata, style_terms, domain_rounds=domain_rounds)
    style = space.style
    sim = space.sim
    directions, r2s = attribute_directions(style, attrs)
    for t, r2 in zip(tiers_out, r2s, strict=True):
        t["r2"] = None if r2 is None else round(r2, 6)

    # ---- 양식 개념과 참조의 개념 연결 ----------------------------------
    # 대표 용어와 다른 표기(aliases) 모두 같은 개념으로 잇는다. 한 참조는 개념마다 한 번만
    term_to_style = {t: s for s in inputs.style_concepts for t in [s["term"], *(s.get("aliases") or [])]}
    style_counts: dict[str, int] = {}
    for r, terms in zip(refs, style_terms, strict=True):
        links = []
        linked: set[str] = set()
        for t in terms:
            s = term_to_style.get(t)
            if s and s["id"] not in linked:
                linked.add(s["id"])
                links.append(
                    {
                        "id": s["id"],
                        "relation": "EXEMPLIFIES",
                        "tier": "C",
                        "source": f"{r['source']}.style_titles",
                    }
                )
                style_counts[s["id"]] = style_counts.get(s["id"], 0) + 1
        r["concepts"] = links
    concepts_out: list[dict[str, Any]] = []
    for c in kb.concepts:
        d = {k: v for k, v in c.items() if not k.startswith("_")}
        if d["id"] in concept_status:
            d["status"] = concept_status[d["id"]]
        concepts_out.append(d)
    for s in inputs.style_concepts:
        count = style_counts.get(s["id"], 0)
        status = "reviewed" if (s.get("aat_id") and count >= STYLE_MIN_REFS) else "held"
        concepts_out.append(
            {
                "id": s["id"],
                "kind": "style",
                "label": s["label"],
                "definition": s["definition"],
                "status": status,
                "tier": "C",
                "aat_id": s.get("aat_id"),
                "wikidata_id": s.get("wikidata_id"),
                "sources": s.get("sources") or [{"type": "institution", "term": s["term"], "count": count}],
                "institution_term": s["term"],
                "institution_aliases": list(s.get("aliases") or []),
                "reference_count": count,
            }
        )
    concepts_out.sort(key=lambda c: c["id"])
    status_by_id = {c["id"]: c["status"] for c in concepts_out}

    # ---- 관계 ----------------------------------------------------------
    relations: list[dict[str, Any]] = []

    def add_rel(
        rtype: str,
        src: str,
        dst: str,
        tier: str,
        sources: list[dict[str, Any]],
        params: dict[str, Any] | None = None,
    ) -> None:
        rid = f"rel:{rtype.lower()}:{src}:{dst}"
        rel: dict[str, Any] = {
            "id": rid,
            "type": rtype,
            "from": src,
            "to": dst,
            "tier": tier,
            "sources": sources,
        }
        if params is not None:
            rel["params"] = _round(params)
        relations.append(rel)

    for rel in list(kb.relations) + list(inputs.extra_relations):
        add_rel(
            rel["type"],
            rel["from"],
            rel["to"],
            rel.get("tier", "C"),
            rel.get("sources", []),
            rel.get("params"),
        )
    typical: dict[str, dict[str, str]] = {}
    for s in inputs.style_concepts:
        members = [i for i, r in enumerate(refs) if any(cc["id"] == s["id"] for cc in r["concepts"])]
        if len(members) < STYLE_MIN_REFS:
            continue
        for j, aid in enumerate(attr_ids):
            if status_by_id.get(aid) != "reviewed":
                continue
            es = effect_size(attrs[members, j], attrs[:, j])
            n_vals = int(np.sum(~np.isnan(attrs[members, j])))
            if abs(es) >= TYPICAL_MIN_EFFECT and n_vals >= STYLE_MIN_REFS:
                pole = "high" if es > 0 else "low"
                typical.setdefault(s["id"], {})[aid] = pole
                rtype = "MAY_EVOKE" if aid.startswith("perception.") else "TYPICALLY_HAS"
                tier = "A" if cols[j]["tier"] == "A" else "M"
                add_rel(
                    rtype,
                    s["id"],
                    aid,
                    tier,
                    [{"type": "computed", "method": "cohen_d_vs_pool"}],
                    {"effect_size": es, "n": n_vals, "pole": pole},
                )
    style_ids = sorted(typical)
    for a_i, sa in enumerate(style_ids):
        for sb in style_ids[a_i + 1 :]:
            opp = [k for k in typical[sa] if k in typical[sb] and typical[sa][k] != typical[sb][k]]
            if len(opp) >= 2:
                add_rel(
                    "CONTRASTS_WITH",
                    sa,
                    sb,
                    "M",
                    [{"type": "computed", "method": "opposite_typically_has"}],
                    {"attributes": sorted(opp)},
                )
    for rule in kb.web.get("rules") or []:
        for inp in rule_inputs(rule):
            add_rel(
                "REALIZED_BY",
                inp,
                rule["id"],
                "draft",
                [{"type": "authored", "file": "kb/applications/web.yaml"}],
            )
    relations.sort(key=lambda r: r["id"])

    # ---- 쌍, 선택지, 첫 묶음 --------------------------------------------
    chip_texts = {
        c["id"]: c["chips"]
        for c in kb.concepts
        if c["kind"] == "attribute" and c.get("chips") and status_by_id.get(c["id"]) == "reviewed"
    }
    eligible = [a for a in attr_ids if a.startswith("attr.") and status_by_id.get(a) == "reviewed"]
    attr_tiers = {c["id"]: c["tier"] for c in cols}
    measured_cols = list(range(len(MEASURED_ATTRIBUTES)))
    pairs, pair_report = make_pairs(
        ids, attrs, attr_ids, attr_tiers, measured_cols, style, directions, eligible
    )
    gen = generated_pairs(ids, measured, attrs, attr_ids, style, directions, eligible)
    pairs.extend(gen)
    chips = make_chips(ids, attrs, attr_ids, chip_texts)
    seeds = make_seeds(ids, list(strata), sim)

    # ---- 지표 ----------------------------------------------------------
    metrics: dict[str, Any] = dict(space.metrics)
    color_tests = {}
    for j, aid in enumerate(attr_ids[:6]):
        color_tests[aid] = neighbour_test(sim, attrs[:, j], seed=j)
    metrics["color_neighbour_tests"] = color_tests
    metrics["attribute_r2"] = {t["id"]: t["r2"] for t in tiers_out}
    metrics["model_spearman"] = spearman
    metrics["pairs_by_attribute"] = pair_report
    metrics["generated_pairs"] = len(gen)
    metrics["counts"] = {
        "references": n,
        "reviewed_styles": sum(1 for c in concepts_out if c["kind"] == "style" and c["status"] == "reviewed"),
        "reviewed_attributes": sum(
            1 for c in concepts_out if c["kind"] == "attribute" and c["status"] == "reviewed"
        ),
        "attributes_with_pairs": sum(1 for v in pair_report.values() if v["count"] > 0),
        "pairs": len(pairs),
        "strata": {s: int(np.sum(strata == s)) for s in sorted(set(strata.tolist()))},
    }

    # ---- 쓰기 ----------------------------------------------------------
    if out_dir.exists():
        shutil.rmtree(out_dir)
    (out_dir / "images").mkdir(parents=True)
    for row, r in enumerate(refs):
        r["row"] = row
    with (out_dir / "references.jsonl").open("w", encoding="utf-8") as f:
        for r in refs:
            f.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")
    _dump_json(out_dir / "concepts.json", concepts_out)
    _dump_json(out_dir / "relations.json", relations)
    _dump_json(out_dir / "attribute_tiers.json", {"attributes": tiers_out, "exceptions": {}})
    np.save(out_dir / "attributes.npy", attrs.astype(np.float32))
    np.save(out_dir / "style.npy", style.astype(np.float32))
    np.save(out_dir / "sim.npy", sim.astype(np.float32))
    np.save(out_dir / "attr_directions.npy", directions.astype(np.float32))
    np.save(out_dir / "palettes.npy", palettes.astype(np.float32))
    _dump_json(out_dir / "pairs.json", pairs)
    _dump_json(out_dir / "chips.json", chips)
    _dump_json(out_dir / "seeds.json", seeds)
    _dump_json(
        out_dir / "applications.web.json",
        {"rules": kb.web.get("rules", []), "version": kb.web.get("version"), "fonts": kb.fonts},
    )
    ledger_ids = set(ids)
    with (out_dir / "ledger.jsonl").open("w", encoding="utf-8") as f:
        for row in sorted(inputs.ledger_rows, key=lambda x: x["id"]):
            if row["id"] in ledger_ids:
                f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
    for rid in ids:
        src = inputs.images[rid]
        img = Image.open(src) if isinstance(src, Path) else src
        for w in IMAGE_WIDTHS:
            _save_webp(img, out_dir / "images" / f"{image_key(rid)}_{w}.webp", w)

    files: dict[str, str] = {}
    for name in [*RELEASE_FILES, "ledger.jsonl"]:
        files[name] = sha256_file(out_dir / name)
    for p in sorted((out_dir / "images").iterdir()):
        files[f"images/{p.name}"] = sha256_file(p)
    manifest = {
        "version": inputs.version,
        "created_at": inputs.created_at,
        "pipeline_commit": _git_commit(),
        "models": inputs.models,
        "style_space": inputs.style_space_name,
        "agreement_models": inputs.agreement_models,
        "files": files,
        "metrics": _round(metrics),
        "build": inputs.build,
    }
    _dump_json(out_dir / "manifest.json", manifest)

    if run_check:
        from eval.checks.release import check_release

        problems = check_release(out_dir, rebuild=False)
        if problems:
            raise RuntimeError("릴리스 검사 실패:\n" + "\n".join(problems))
    return manifest
