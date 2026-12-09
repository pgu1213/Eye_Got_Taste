"""가이드 컴파일러: 검증기마다 통과와 막는 사례, 가상 프로필 50개 통과율, 토큰 다양성, 실제 브라우저 대비."""

from __future__ import annotations

import copy
import itertools
import json
import shutil
import statistics
import subprocess
from pathlib import Path
from typing import Any

import pytest

from engine.color import contrast_ratio
from engine.config import DEFAULT_CONFIG
from engine.guide.compile import GuideResult, compile_guide
from engine.guide.tokens import iter_tokens
from engine.guide.validate import run_all, v1_evidence, v2_terms, v3_contrast, v4_format, v6_honesty
from engine.release import Release
from tests.guide.conftest import virtual_snapshot


@pytest.fixture(scope="module")
def profiles(fixture_release: Release) -> list[tuple[dict[str, Any], GuideResult]]:
    out = []
    seed = 0
    while len(out) < 50 and seed < 400:
        snap = virtual_snapshot(fixture_release, seed)
        seed += 1
        if not snap["clusters"]:
            continue
        sec = snap["clusters"][1]["key"] if len(snap["clusters"]) > 1 and seed % 2 == 0 else None
        out.append(
            (snap, compile_guide(fixture_release, snap, snap["clusters"][0]["key"], sec, DEFAULT_CONFIG))
        )
    assert len(out) == 50
    return out


def test_fifty_virtual_profiles_pass_all_validators(profiles) -> None:
    failed = [
        (i, v["id"], v["problems"][:2])
        for i, (_, g) in enumerate(profiles)
        for v in g.validation
        if not v["passed"]
    ]
    assert failed == []


def test_tokens_differ_between_profiles(profiles) -> None:
    def leaves(g: GuideResult) -> dict[str, str]:
        return {p: json.dumps(n["$value"], sort_keys=True) for p, n, _ in iter_tokens(g.tokens)}

    vals = [leaves(g) for _, g in profiles]
    shares = []
    for a, b in itertools.combinations(range(len(vals)), 2):
        keys = vals[a].keys() | vals[b].keys()
        shares.append(sum(vals[a].get(k) != vals[b].get(k) for k in keys) / len(keys))
    assert statistics.median(shares) >= 0.40, statistics.median(shares)


def test_secondary_only_changes_accent(fixture_release: Release) -> None:
    for seed in range(60):
        snap = virtual_snapshot(fixture_release, seed)
        if len(snap["clusters"]) >= 2:
            break
    else:
        pytest.skip("묶음 두 개가 나오는 가상 프로필이 없습니다")
    a = compile_guide(fixture_release, snap, snap["clusters"][0]["key"], None, DEFAULT_CONFIG, validate=False)
    b = compile_guide(
        fixture_release,
        snap,
        snap["clusters"][0]["key"],
        snap["clusters"][1]["key"],
        DEFAULT_CONFIG,
        validate=False,
    )
    for path in (
        "color.background",
        "color.text",
        "radius.base",
        "space.section",
        "font.family-display",
        "layout.columns",
    ):
        node_a = dict([(p, n) for p, n, _ in iter_tokens(a.tokens)])[path]
        node_b = dict([(p, n) for p, n, _ in iter_tokens(b.tokens)])[path]
        assert node_a["$value"] == node_b["$value"], path
    acc = dict([(p, n) for p, n, _ in iter_tokens(b.tokens)])["color.accent"]
    assert acc["$extensions"]["taste.eyegot"]["cluster"] == snap["clusters"][1]["key"]


@pytest.fixture(scope="module")
def one(profiles) -> tuple[dict[str, Any], GuideResult]:
    return profiles[0]


def _texts(g: GuideResult) -> dict[str, str]:
    t = {"guide": g.guide_md}
    for target, langs in g.briefs.items():
        for lang, text in langs.items():
            t[f"brief.{target}.{lang}"] = text
    return t


def test_v1_evidence(fixture_release: Release, one) -> None:
    snap, g = one
    assert v1_evidence(fixture_release, snap, g.tokens) == []
    bad = copy.deepcopy(g.tokens)
    bad["radius"]["base"]["$extensions"]["taste.eyegot"]["rule"] = ""
    bad["color"]["accent"]["$extensions"]["taste.eyegot"]["references"] = ["nope:1"]
    probs = v1_evidence(fixture_release, snap, bad)
    assert any("radius.base" in p for p in probs) and any("nope:1" in p for p in probs)


def test_v2_terms(fixture_release: Release, one) -> None:
    snap, g = one
    assert v2_terms(fixture_release, snap, _texts(g)) == []
    held = next(c for c in fixture_release.concepts.values() if c.status != "reviewed")
    probs = v2_terms(fixture_release, snap, {"brief": f"이 화면은 {held.label.ko} 쪽입니다"})
    assert probs and held.id in probs[0]
    a_attr = next((a for c in snap["clusters"] for a in c["attributes"] if a["tier"] == "A"), None)
    if a_attr is not None:
        probs = v2_terms(fixture_release, snap, {"brief": f"- {a_attr['label']['ko']}: 확실히 그렇습니다"})
        assert any("AI 추정" in p for p in probs)


def test_v3_contrast(one) -> None:
    _, g = one
    assert v3_contrast(g.tokens) == []
    bad = copy.deepcopy(g.tokens)
    bad["color"]["text"]["$value"] = dict(bad["color"]["background"]["$value"])
    assert any("글자와 배경" in p for p in v3_contrast(bad))


def test_v4_format(one) -> None:
    _, g = one
    assert v4_format(g.tokens) == []
    bad = copy.deepcopy(g.tokens)
    bad["space"]["bad.name"] = bad["space"].pop("gap")
    bad["radius"]["base"]["$value"] = {"value": 2, "unit": "em"}
    probs = v4_format(bad)
    assert probs and any("radius" in p for p in probs)


def test_v5_reproducible(fixture_release: Release, one) -> None:
    snap, g = one
    res = run_all(fixture_release, snap, g, lambda: g)
    assert next(v for v in res if v["id"] == "V5")["passed"]
    other = copy.copy(g)
    other.content_hash = "different"
    res = run_all(fixture_release, snap, g, lambda: other)
    assert not next(v for v in res if v["id"] == "V5")["passed"]


def test_v6_honesty(one) -> None:
    _, g = one
    texts = _texts(g)
    assert v6_honesty(g.tokens, texts) == []
    default = next(
        p for p, n, _ in iter_tokens(g.tokens) if not n["$extensions"]["taste.eyegot"]["from_taste"]
    )
    probs = v6_honesty(g.tokens, {"brief": f"- `{default}` 4px · 취향 근거: 여백이 넓은"})
    assert probs
    draft = next(
        (
            p
            for p, n, _ in iter_tokens(g.tokens)
            if n["$extensions"]["taste.eyegot"].get("rule_status") == "draft"
            and n["$extensions"]["taste.eyegot"]["from_taste"]
        ),
        None,
    )
    if draft:
        assert v6_honesty(g.tokens, {"brief": f"- `{draft}` 1 · 취향 근거: 무엇"})


def test_browser_contrast_matches_v3(one, tmp_path: Path) -> None:
    """CSS 변수 파일을 견본 HTML에 적용해 실제 브라우저에서 계산된 색의 대비가 V3 기준을 만족한다."""
    if shutil.which("node") is None:
        pytest.skip("node 없음")
    _, g = one
    html = tmp_path / "sample.html"
    html.write_text(
        "<!doctype html><html><head><meta charset='utf-8'><style>"
        + g.css
        + "body{margin:0;background:var(--egt-color-background);color:var(--egt-color-text);font-family:var(--egt-font-family-body)}"
        ".muted{color:var(--egt-color-text-muted)}.btn{background:var(--egt-color-accent);color:var(--egt-color-on-accent)}"
        "</style></head><body><p id='t'>본문</p><p id='m' class='muted'>옅은 글</p><button id='b' class='btn'>버튼</button></body></html>",
        encoding="utf-8",
    )
    script = tmp_path / "probe.js"
    script.write_text(
        """
const { chromium } = require('playwright');
(async () => {
  const b = await chromium.launch();
  const p = await b.newPage();
  await p.goto('file://' + process.argv[2]);
  const out = await p.evaluate(() => {
    const cs = (id, k) => getComputedStyle(document.getElementById(id))[k];
    return { bg: getComputedStyle(document.body).backgroundColor, text: cs('t', 'color'), muted: cs('m', 'color'),
             accent: cs('b', 'backgroundColor'), onAccent: cs('b', 'color') };
  });
  console.log(JSON.stringify(out));
  await b.close();
})();
""",
        encoding="utf-8",
    )
    r = subprocess.run(
        ["node", str(script), str(html)], capture_output=True, text=True, timeout=120, cwd="/tmp"
    )
    if r.returncode != 0 and "Cannot find module" in r.stderr:
        pytest.skip("playwright 없음")
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout.strip().splitlines()[-1])

    def rgb(s: str):
        import numpy as np

        nums = [float(x) for x in s[s.index("(") + 1 : s.index(")")].replace(",", " ").split()[:3]]
        return np.array(nums) / 255.0

    assert contrast_ratio(rgb(got["text"]), rgb(got["bg"])) >= 4.5
    assert contrast_ratio(rgb(got["muted"]), rgb(got["bg"])) >= 4.5
    assert contrast_ratio(rgb(got["accent"]), rgb(got["bg"])) >= 3.0
    assert contrast_ratio(rgb(got["onAccent"]), rgb(got["accent"])) >= 4.5


def test_v2_names_are_not_claims(fixture_release: Release) -> None:
    """방향 이름에 속성 이름이 들어 있어도(예: 손맛 → 손맛이 나는) 묶음 이름 줄은 막지 않고, 주장 줄은 막는다."""
    attr = next(
        c for c in fixture_release.concepts.values() if c.kind == "attribute" and c.status == "reviewed"
    )
    ko = attr.label.ko
    pole = {"ko": f"{ko}이 나는", "en": "made by hand"}
    snap = {
        "clusters": [
            {
                "title": {"ko": f"{pole['ko']} · 밝은", "en": "made by hand · bright"},
                "attributes": [{"id": attr.id, "tier": "A", "pole_label": pole}],
            }
        ],
        "avoid": [{"title": {"ko": f"{pole['ko']} · 어두운", "en": "x"}, "attributes": []}],
    }
    ok = {
        "guide": f'# 가이드: {pole["ko"]} · 밝은\n주 묶음 "{pole["ko"]} · 밝은"은 이미지 6장입니다.\n'
        f'- 피하는 방향 "{pole["ko"]} · 어두운"으로 가지 않습니다.\n- {ko}: {pole["ko"]} 쪽 (AI 추정)'
    }
    assert v2_terms(fixture_release, snap, ok) == []
    bad = v2_terms(fixture_release, snap, {"brief": f"- {ko}: {pole['ko']} 쪽, 확실합니다"})
    assert bad and "AI 추정" in bad[0]


def test_on_accent_on_dark_background() -> None:
    """어두운 배경이면 강조색이 밝아지므로, 강조색 위 글자는 어두운 색(배경색)이어야 4.5:1을 넘는다."""
    import numpy as np

    from engine.color import from_hex
    from engine.guide.palette import _accent_from, _lab

    bg, text = from_hex("#18181b"), from_hex("#f2f2f0")
    for hexv in ("#c0532a", "#3a6fb0", "#7a4bb0", "#2f8f5b"):
        centers = np.array([_lab(from_hex(hexv))])
        sw = _accent_from(
            centers,
            np.array([1.0]),
            np.array([0]),
            np.array([0]),
            np.array([1.0]),
            ["x:1"],
            _lab(bg),
            bg,
            text,
            "c1",
        )
        assert sw.checks["contrast_vs_background"] >= 3.0, hexv
        assert sw.checks["on_accent_contrast"] >= 4.5, hexv
