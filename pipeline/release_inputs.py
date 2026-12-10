"""진짜 릴리스의 입력 모으기 (python -m pipeline release, 구현 명세 W3~W4).

data/manifests/의 수집 목록과 권리 장부, data/images/의 원본, data/cache/의 계측값과 임베딩,
kb/의 개념과 양식 YAML에서 pipeline.release.ReleaseInputs를 만든다.
eval.checks release의 재현 검사(조건 7)는 manifest의 build.args로 rebuild_release를 부른다.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from pipeline.attributes import percentile_column
from pipeline.collect import IMAGES_DIR, image_path
from pipeline.embed import (
    CACHE,
    MODEL_IDS,
    MODELS_FILE,
    agreement_prompts,
    has_vectors,
    load_text_vectors,
    load_vectors,
    measure_cached,
    sha256_path,
)
from pipeline.kb import KB_DIR, load_kb
from pipeline.ledger import MANIFESTS, read_jsonl
from pipeline.release import ReleaseInputs, build_release
from pipeline.styles import load_styles, style_relations

STYLE_SPACES = ("csd+siglip2", "siglip2-only")
REFERENCE_FIELDS = (
    "id",
    "source",
    "source_url",
    "title",
    "creator",
    "date_start",
    "date_end",
    "stratum",
    "image",
    "rights",
    "institution_terms",
)


class InputError(RuntimeError):
    pass


def resolve_style_space(choice: str, shas: Sequence[str], cache: Path = CACHE) -> str:
    if choice in STYLE_SPACES:
        return choice
    if choice != "auto":
        raise InputError(f"알 수 없는 스타일 공간 {choice}")
    return "csd+siglip2" if has_vectors("csd", shas, cache) else "siglip2-only"


def _unit_rows(x: NDArray[np.float64]) -> NDArray[np.float64]:
    n = np.linalg.norm(x, axis=1, keepdims=True)
    n[n == 0] = 1.0
    return x / n


def prompt_scores(
    images: NDArray[np.float64], low: NDArray[np.float64], high: NDArray[np.float64]
) -> NDArray[np.float64]:
    """평균 유사도(high 문장) − 평균 유사도(low 문장). 모두 길이 1로 맞춘 코사인."""
    im = _unit_rows(images)
    return (im @ _unit_rows(high).T).mean(axis=1) - (im @ _unit_rows(low).T).mean(axis=1)


def agreement_inputs(
    kb: Any, shas: Sequence[str], cache: Path = CACHE
) -> dict[str, tuple[NDArray[np.float64], NDArray[np.float64]]]:
    """A 등급 속성과 감상 개념마다 (SigLIP 2 백분위, CLIP 백분위)."""
    if not (has_vectors("siglip2", shas, cache) and has_vectors("clip", shas, cache)):
        return {}
    prompts = agreement_prompts(kb)
    imgs = {m: load_vectors(m, shas, cache) for m in ("siglip2", "clip")}
    out = {}
    for cid, p in prompts.items():
        cols = []
        for m in ("siglip2", "clip"):
            lo = load_text_vectors(m, p["low"], cache)
            hi = load_text_vectors(m, p["high"], cache)
            cols.append(percentile_column(prompt_scores(imgs[m], lo, hi)))
        out[cid] = (cols[0], cols[1])
    return out


def _models_used(style_space: str, with_agreement: bool, models_file: Path) -> list[dict[str, Any]]:
    import json

    saved = json.loads(models_file.read_text(encoding="utf-8")) if models_file.exists() else {}
    names = (
        (["csd"] if style_space == "csd+siglip2" else []) + ["siglip2"] + (["clip"] if with_agreement else [])
    )
    out = []
    for n in names:
        info = saved.get(n) or {}
        out.append(
            {
                "name": MODEL_IDS[n],
                "role": {"csd": "style", "siglip2": "style+agreement", "clip": "agreement"}[n],
                "revision": info.get("revision"),
                "weights_file": info.get("weights_file"),
                "weights_sha256": info.get("weights_sha256"),
            }
        )
    return out


def assemble(
    args: dict[str, Any],
    *,
    manifests: Path | None = None,
    images_dir: Path | None = None,
    cache: Path | None = None,
    kb_dir: Path | None = None,
    models_file: Path | None = None,
    check_files: bool = True,
) -> ReleaseInputs:
    # 기본 경로는 부를 때 모듈 값에서 읽는다(검사에서 바꿔 끼울 수 있게)
    manifests = manifests or MANIFESTS
    images_dir = images_dir or IMAGES_DIR
    cache = cache or CACHE
    kb_dir = kb_dir or KB_DIR
    models_file = models_file or MODELS_FILE
    refs = read_jsonl(manifests / "collection.jsonl")
    ledger = {r["id"]: r for r in read_jsonl(manifests / "ledger.jsonl")}
    if not refs:
        raise InputError("수집 목록이 비었습니다. python -m pipeline collect를 먼저 실행하세요")
    problems = []
    references: list[dict[str, Any]] = []
    images: dict[str, Path] = {}
    for r in sorted(refs, key=lambda r: r["id"]):
        row = ledger.get(r["id"])
        if row is None:
            problems.append(f"{r['id']}: 권리 장부에 없음")
            continue
        if row["sha256"] != r["image"]["sha256"]:
            problems.append(f"{r['id']}: 장부와 수집 목록의 sha256이 다름")
            continue
        path = image_path(r["id"], images_dir)
        if not path.exists():
            problems.append(f"{r['id']}: 이미지 파일 없음 {path}")
            continue
        if check_files and sha256_path(path) != row["sha256"]:
            problems.append(f"{r['id']}: 이미지 파일 sha256이 장부와 다름")
            continue
        ref = {k: r[k] for k in REFERENCE_FIELDS}
        for k in ("ai_generated", "provenance"):  # KB 0.5.0 AI 생성 이미지 표시
            if k in r:
                ref[k] = r[k]
        ref["rights"] = {
            "license": row["license"],
            "storable": bool(row["storable"]),
            "displayable": bool(row["displayable"]),
            "ai_analyzable": bool(row["ai_analyzable"]),
            "evidence_url": row["evidence_url"],
            "checked_at": row["checked_at"],
        }
        # CC BY, CC BY-SA는 화면 표기가 필요하므로 작가와 표기 문구를 참조에 함께 싣는다(엔진은 읽지 않음)
        for k in ("author", "attribution", "license_url"):
            if row.get(k):
                ref["rights"][k] = row[k]
        if not ref["rights"]["ai_analyzable"]:
            continue  # AI 분석 권리가 없으면 임베딩과 계측에 쓰지 않는다
        references.append(ref)
        images[r["id"]] = path
    if problems:
        raise InputError("입력 문제 " + str(len(problems)) + "건:\n" + "\n".join(problems[:20]))

    shas = [r["image"]["sha256"] for r in references]
    mp = [measure_cached(images[r["id"]], r["image"]["sha256"], cache) for r in references]
    measured = np.stack([m[0] for m in mp])
    palettes = np.stack([m[1] for m in mp])

    style_space = resolve_style_space(args.get("style_space", "auto"), shas, cache)
    if style_space == "csd+siglip2":
        blocks = [(load_vectors("csd", shas, cache), 1.0), (load_vectors("siglip2", shas, cache), 0.5)]
    else:
        blocks = [(load_vectors("siglip2", shas, cache), 1.0)]

    kb_all = load_kb(kb_dir)
    styles = load_styles(kb_dir / "concepts" / "styles")
    kb = replace(kb_all, concepts=[c for c in kb_all.concepts if c.get("kind") != "style"])
    agreement = agreement_inputs(kb, shas, cache)

    resolved = dict(args) | {"style_space": style_space}
    return ReleaseInputs(
        version=str(args["version"]),
        references=references,
        images=dict(images),  # type: ignore[arg-type]
        measured=measured,
        palettes=palettes,
        embedding_blocks=blocks,
        style_space_name=style_space,
        kb=kb,
        agreement=agreement,
        agreement_models=[MODEL_IDS["siglip2"], MODEL_IDS["clip"]] if agreement else [],
        style_concepts=styles,
        extra_relations=style_relations(styles),
        ledger_rows=[ledger[r["id"]] for r in references],
        models=_models_used(style_space, bool(agreement), models_file),
        build={"command": "release", "args": resolved},
        created_at="",
    )


def rebuild_release(args: dict[str, Any], out_dir: Path) -> dict[str, Any]:
    """manifest의 build.args로 같은 릴리스를 다시 만든다(재현 검사용, 검사는 돌리지 않음)."""
    return build_release(assemble(args, check_files=False), out_dir, run_check=False)
