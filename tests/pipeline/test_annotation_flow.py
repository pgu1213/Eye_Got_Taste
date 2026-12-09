"""주석 파이프라인 끝까지: 가짜 주석자 3명 → 표본 고정 → 일치도 → 승격 → 프로브. 그리고 알려진 알파 값 재현."""

from __future__ import annotations

import numpy as np
import pytest

from engine.release import Release
from pipeline import annotation as ann
from tests.conftest import ROOT


def test_known_alpha_values_from_krippendorff_2011() -> None:
    """Krippendorff (2011) 'Computing Krippendorff's Alpha-Reliability'의 4명 12단위 예제."""
    nan = np.nan
    d = np.array(
        [
            [1, 2, 3, 3, 2, 1, 4, 1, 2, nan, nan, nan],
            [1, 2, 3, 3, 2, 2, 4, 1, 2, 5, nan, 3],
            [nan, 3, 3, 3, 2, 3, 4, 2, 2, 5, 1, nan],
            [1, 2, 3, 3, 2, 4, 4, 1, 2, 5, 1, nan],
        ]
    )
    assert round(ann.alpha(d, "nominal"), 3) == 0.743
    assert round(ann.alpha(d, "ordinal"), 3) == 0.815
    assert round(ann.alpha(d, "interval"), 3) == 0.849
    assert round(ann.alpha(d, "ratio"), 3) == 0.797


def test_sample_is_fixed_and_covers_extremes(fixture_release: Release) -> None:
    a = ann.sample(fixture_release, n=60, seed=1)
    b = ann.sample(fixture_release, n=60, seed=1)
    assert a == b and len(a) == 60 and len(set(a)) == 60
    c = ann.sample(fixture_release, n=60, seed=2)
    assert a != c


def _fake_rows(
    release: Release, ids: list[str], atts: list[str], noise: dict[str, float], seed: int = 0
) -> list[ann.AnnotationRow]:
    rng = np.random.default_rng(seed)
    rows = []
    for who in ("h1", "h2", "h3"):
        for rid in ann.order_for(who, ids):
            row = release.ref_index[rid]
            for att in atts:
                col = release.attribute_column[att]
                true = float(release.attributes[row, col])
                true = 0.5 if np.isnan(true) else true
                v = int(np.clip(np.round(1 + 4 * true + rng.normal(0, noise[att])), 1, 5))
                if rng.random() < 0.03:
                    rows.append(ann.AnnotationRow(who, rid, att, None, 1, 1))
                else:
                    rows.append(ann.AnnotationRow(who, rid, att, v, 1, 1))
    return rows


def test_full_flow(fixture_release: Release, tmp_path, monkeypatch) -> None:
    atts = ["attr.color.chroma", "attr.form.ornament", "attr.texture.grain"]
    noise = {"attr.color.chroma": 0.25, "attr.form.ornament": 0.9, "attr.texture.grain": 3.0}
    ids = ann.sample(fixture_release, n=80, seed=1)
    rows = _fake_rows(fixture_release, ids, atts, noise)
    rep = ann.agreement(rows, atts, round_=1, current=ann.current_values(fixture_release), n_boot=100)
    assert rep["status"] == "ok"
    by = {a["id"]: a for a in rep["attributes"]}
    assert by["attr.color.chroma"]["alpha"] >= 0.8 and by["attr.color.chroma"]["decision"] == "confirmed"
    assert by["attr.texture.grain"]["decision"] == "not_promoted"
    assert (
        by["attr.color.chroma"]["ci_low"]
        <= by["attr.color.chroma"]["alpha"]
        <= by["attr.color.chroma"]["ci_high"]
    )
    assert (by["attr.color.chroma"]["human_vs_current"] or 0) > 0.8
    assert set(by["attr.color.chroma"]["annotator_rho"]) == {"h1", "h2", "h3"}
    # 승격: kb/를 고치지 않고 변경 목록만 만든다
    before = {p: p.read_bytes() for p in (ROOT / "kb").rglob("*.yaml")}
    ch = ann.promotion_changes(rep, {}, {c.id: c.tier for c in fixture_release.concepts.values()})
    acts = {c["concept"]: c for c in ch["changes"]}
    assert acts["attr.color.chroma"]["action"] == "set_tier" and acts["attr.color.chroma"]["to"] == "H"
    assert acts["attr.color.chroma"]["measured_check"]["keep_formula"] is True
    assert acts["attr.texture.grain"]["action"] == "keep"
    assert {p: p.read_bytes() for p in (ROOT / "kb").rglob("*.yaml")} == before
    # 프로브: H 주석 중앙값으로 학습
    latest = ann.latest_rows(rows)
    labels = {}
    for att in atts:
        m, _, items = ann.matrix({k: v for k, v in latest.items() if k[2] == att}, att)
        with np.errstate(all="ignore"):
            med = np.nanmedian(m, axis=0)
        labels[att] = {
            fixture_release.ref_index[x]: float(v) for x, v in zip(items, med, strict=True) if not np.isnan(v)
        }
    res = ann.probes(np.asarray(fixture_release.style, dtype=np.float64), labels)
    assert set(res) == set(atts)
    assert all((r["n"] or 0) > 0 for r in res.values())


def test_mixed_guideline_versions_are_not_mixed(fixture_release: Release) -> None:
    ids = ann.sample(fixture_release, n=30, seed=1)
    rows = _fake_rows(fixture_release, ids, ["attr.color.chroma"], {"attr.color.chroma": 0.2})
    rows = [
        ann.AnnotationRow(
            r.annotator_id, r.reference_id, r.attribute_id, r.value, 2 if r.annotator_id == "h3" else 1, 1
        )
        for r in rows
    ]
    rep = ann.agreement(rows, ["attr.color.chroma"], round_=1, n_boot=50)
    a = rep["attributes"][0]
    assert a["guideline_version"] == 2 and a["n_annotators"] == 1 and a["decision"] == "insufficient"


@pytest.mark.parametrize("cid", ["attr.color.chroma", "perception.calm_energetic"])
def test_guideline_templates_exist(cid: str) -> None:
    p = ROOT / "kb" / "guidelines" / f"{cid}.md"
    text = p.read_text(encoding="utf-8")
    assert "version: 1" in text and "## 정의" in text and "## 판정 기준" in text
