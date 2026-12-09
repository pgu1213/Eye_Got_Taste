"""견본 릴리스 (python -m pipeline fixture).

네트워크 없이 합성 이미지 120장으로 진짜 릴리스와 같은 형식의 폴더를 만든다.
스타일 공간은 모델 대신 손 특징(handcrafted)으로 만든다.
모델 합의 속성 두 개(기하학성, 장식성)는 정답에 잡음을 더한 '가상 판정자' 둘로 흉내 낸다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from pipeline.attributes import percentile_column
from pipeline.kb import load_kb
from pipeline.measure import MEASURED_ATTRIBUTES, measure_image
from pipeline.release import ReleaseInputs, build_release
from pipeline.sources.synthetic import FIXTURE_SEED, FIXTURE_STYLES, generate
from pipeline.style_space import handcrafted_features

ROOT = Path(__file__).resolve().parent.parent
FIXTURE_DIR = ROOT / "data" / "release" / "fixture"


def fixture_inputs() -> ReleaseInputs:
    items = generate()
    records = [it["record"] for it in items]
    images = {it["record"]["id"]: it["image"] for it in items}
    ms = [measure_image(it["image"]) for it in items]
    measured = np.array([[m.values[a] for a in MEASURED_ATTRIBUTES] for m in ms])
    palettes = np.stack([m.palette for m in ms])
    feats = np.stack([handcrafted_features(it["image"]) for it in items])

    rng = np.random.default_rng(FIXTURE_SEED + 1)
    agreement: dict[str, tuple[Any, Any]] = {}
    for aid, key in (("attr.form.geometry", "geometry"), ("attr.form.ornament", "ornament")):
        truth = np.array([it["truth"][key] for it in items])
        j1 = percentile_column(truth + rng.normal(0, 0.08, len(truth)))
        j2 = percentile_column(truth + rng.normal(0, 0.08, len(truth)))
        agreement[aid] = (j1, j2)

    ledger = [
        {
            "id": r["id"],
            "source": r["source"],
            "source_id": r["id"].split(":", 1)[1],
            "license": r["rights"]["license"],
            "evidence_url": r["rights"]["evidence_url"],
            "checked_at": r["rights"]["checked_at"],
            "sha256": None,
            "storable": True,
            "displayable": True,
            "ai_analyzable": True,
        }
        for r in records
    ]
    return ReleaseInputs(
        version="fixture",
        references=records,
        images=images,  # type: ignore[arg-type]
        measured=measured,
        palettes=palettes,
        embedding_blocks=[(feats, 1.0)],
        style_space_name="handcrafted",
        kb=load_kb(),
        agreement=agreement,  # type: ignore[arg-type]
        agreement_models=["fixture_judge_a", "fixture_judge_b"],
        style_concepts=list(FIXTURE_STYLES),
        ledger_rows=ledger,
        models=[{"name": "handcrafted-features", "weights_sha256": None}],
        build={"command": "fixture", "args": {}},
        created_at="",
    )


def build_fixture(out_dir: Path = FIXTURE_DIR, *, run_check: bool = True) -> dict[str, Any]:
    return build_release(fixture_inputs(), out_dir, run_check=run_check)
