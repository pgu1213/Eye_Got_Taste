"""화면 참조(capture-ui, collect-ui)의 작은 규칙들. 네트워크와 브라우저 없이 돈다."""

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from engine.types import STRATA
from pipeline.licenses import attribution_required, check_row, license_url, rights_for
from pipeline.sources import npm
from pipeline.ui_lane import (
    html_title,
    kcenter_order,
    load_config,
    missing_asset,
    screen_stats,
    strip_scripts,
    websight_screens,
)


def test_interface_stratum_exists() -> None:
    assert "interface" in STRATA
    assert load_config()["stratum"] == "interface"


def test_code_licenses_need_credit() -> None:
    for lic in ("MIT", "Apache-2.0"):
        assert rights_for(lic) == {"storable": True, "displayable": True, "ai_analyzable": True}
        assert attribution_required(lic)
        assert license_url(lic).startswith("https://")
    assert check_row({"license": "MIT", "storable": True, "displayable": True, "ai_analyzable": True})
    ok = {"license": "Apache-2.0", "author": "Google LLC", "attribution": "Material Web (Google LLC), Apache-2.0"}
    assert check_row(ok | {"storable": True, "displayable": True, "ai_analyzable": True}) == []
    assert not attribution_required("CC0")


def test_npm_evidence_matches_config() -> None:
    spec = load_config()
    for s in spec["systems"].values():
        url = npm.evidence_url(s["package"], str(s["version"]))
        assert url.startswith("https://registry.npmjs.org/")
        assert npm.expected_npm_license(url) == s["npm_license"]
        assert int(s["take"]) <= 5  # 작가 상한
    assert npm.evidence_url("@material/web", "2.5.0").endswith("@material%2Fweb/2.5.0")


def test_websight_html_rules(tmp_path: Path) -> None:
    html = '<html><head><title>Bakery &amp; Co</title><script>alert(1)</script></head><body><h1>Hi</h1></body></html>'
    assert html_title(html) == "Bakery & Co"
    assert html_title("<body><h1> Our <b>Team</b> </h1></body>") == "Our Team"
    assert html_title("<div></div>") == "Generated web page"
    assert "<script" not in strip_scripts(html)
    assert missing_asset('<img src="logo.png">')
    assert missing_asset("<style>.hero{background:url('hero.jpg')}</style>")
    assert not missing_asset("<style>.a{background:url(data:image/png;base64,AAA)}</style>")
    listing = websight_screens(
        [{"id": "websight:v0.1-03-00012", "html": html}], {"viewport": [1280, 800]}, tmp_path
    )
    s = listing["screens"][0]
    assert s["id"] == "v0.1-03-00012" and s["viewport"] == [1280, 800]
    assert "<script" not in Path(s["file"]).read_text(encoding="utf-8")


def _shot(path: Path, color: tuple[int, int, int], boxes: int) -> Path:
    im = Image.new("RGB", (640, 400), (255, 255, 255))
    d = ImageDraw.Draw(im)
    for i in range(boxes):
        d.rectangle([20 + i * 60, 40, 60 + i * 60, 360], fill=color)
        for y in range(60, 340, 12):
            d.line([24 + i * 60, y, 56 + i * 60, y], fill=(0, 0, 0))
    im.save(path)
    return path


def test_screen_stats_and_kcenter(tmp_path: Path) -> None:
    blank = screen_stats(_shot(tmp_path / "blank.png", (255, 255, 255), 0))
    assert blank["dominant"] > 0.93
    red = screen_stats(_shot(tmp_path / "red.png", (255, 0, 0), 9))
    assert red["color_blocks"] > 0.2
    gray = screen_stats(_shot(tmp_path / "gray.png", (200, 200, 200), 6))
    assert gray["color_blocks"] == 0.0 and gray["edges"] > 0.006
    cands = [{"id": f"c{i}", "_feat": f} for i, f in enumerate([gray["feat"], gray["feat"] + 0.01, red["feat"]])]
    order = [c["id"] for c in kcenter_order(cands)]
    assert order == [c["id"] for c in kcenter_order(list(reversed(cands)))]  # 입력 순서와 무관
    assert order[1] == "c2"  # 처음 것과 가장 다른 것이 다음
    assert np.isfinite(red["feat"]).all()
