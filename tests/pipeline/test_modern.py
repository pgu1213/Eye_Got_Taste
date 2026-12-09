"""현대 이미지 수집(KB 0.2.0)의 라이선스 정책과 Commons 파싱 검사. 네트워크를 쓰지 않는다."""

from __future__ import annotations

from PIL import Image

from pipeline.licenses import (
    attribution_required,
    check_row,
    is_allowed,
    license_url,
    normalize_commons,
    rights_for,
)
from pipeline.modern import _flatten, reject_reason
from pipeline.sources import commons


def test_normalize_commons_licenses() -> None:
    assert normalize_commons("CC BY-SA 4.0", "cc-by-sa-4.0") == "CC BY-SA 4.0"
    assert normalize_commons("CC BY 2.0", "") == "CC BY 2.0"
    assert normalize_commons("CC BY-SA 3.0 de", "cc-by-sa-3.0-de") == "CC BY-SA 3.0 DE"
    assert normalize_commons("", "cc-by-3.0") == "CC BY 3.0"
    assert normalize_commons("CC0", "cc0") == "CC0"
    assert normalize_commons("Public domain", "pd") == "PD"
    for bad in ("GPL", "GFDL", "FAL", "Attribution", "CC BY-NC 4.0", ""):
        assert normalize_commons(bad, "") is None


def test_rights_policy() -> None:
    assert rights_for("CC0") == {"storable": True, "displayable": True, "ai_analyzable": True}
    assert rights_for("CC BY-SA 4.0")["ai_analyzable"] is True
    # Unsplash 약관은 머신러닝·AI 데이터셋 사용을 막는다
    assert rights_for("Unsplash") == {"storable": True, "displayable": True, "ai_analyzable": False}
    assert rights_for("GPL") == {"storable": False, "displayable": False, "ai_analyzable": False}
    assert attribution_required("CC BY 4.0") and not attribution_required("PD")
    assert is_allowed("CC BY 2.0 FR") and not is_allowed("CC BY-NC 4.0")
    assert license_url("CC BY-SA 3.0 DE") == "https://creativecommons.org/licenses/by-sa/3.0/de/"


def test_check_row_requires_attribution_for_by() -> None:
    row = {"license": "CC BY 4.0", "storable": True, "displayable": True, "ai_analyzable": True}
    assert check_row(row)
    row |= {"author": "Jane", "attribution": "Jane, CC BY 4.0, via Wikimedia Commons"}
    assert check_row(row) == []
    assert check_row({"license": "Unsplash", "ai_analyzable": True, "author": "a", "attribution": "b"})


def _page(lic: str, code: str, w: int = 2000, h: int = 1500, date: str = "2015-06-01") -> dict:
    ext = {
        "LicenseShortName": {"value": lic},
        "License": {"value": code},
        "Artist": {"value": '<a href="//x">Jane&nbsp;Doe</a>'},
        "DateTimeOriginal": {"value": date},
        "ObjectName": {"value": "Thing"},
    }
    return {
        "pageid": 42,
        "title": "File:Thing.jpg",
        "imageinfo": [
            {
                "width": w,
                "height": h,
                "mime": "image/jpeg",
                "thumburl": "https://thumb.wikimedia.org/x/960px-Thing.jpg?utm_source=commons",
                "thumbwidth": 960,
                "thumbheight": 720,
                "descriptionurl": "https://commons.wikimedia.org/wiki/File:Thing.jpg",
                "extmetadata": ext,
            }
        ],
    }


def test_file_info_and_candidate() -> None:
    info = commons.file_info(_page("CC BY-SA 4.0", "cc-by-sa-4.0"))
    assert info["license"] == "CC BY-SA 4.0"
    assert info["author"] == "Jane Doe"
    assert info["thumb_url"] == "https://thumb.wikimedia.org/x/960px-Thing.jpg"
    meta = {"stratum": "photograph", "kind": "photograph", "selector": "s", "date_start": 2015}
    assert reject_reason(info, meta) is None
    c = commons.to_candidate(info, meta, "2026-12-09T00:00:00+00:00")
    assert c["id"] == "commons:42" and c["creator"] == "Jane Doe"
    assert c["attribution"] == "Jane Doe, CC BY-SA 4.0, via Wikimedia Commons"
    assert reject_reason(commons.file_info(_page("GPL", "gpl")), meta) == "license_not_allowed"
    assert reject_reason(info, meta | {"date_start": 1931}) == "date_before_1950"
    assert reject_reason(commons.file_info(_page("CC0", "cc0", 500, 400)), meta) == "short_side_lt_600"


def test_parse_year_and_title() -> None:
    assert commons.parse_year("8 August 2005 (original upload date)") == 2005
    assert commons.parse_year("circa 1968") == 1968
    assert commons.parse_year("") is None
    assert commons.file_title("http://commons.wikimedia.org/wiki/Special:FilePath/Foo%20bar_baz.jpg") == "File:Foo bar baz.jpg"


def test_flatten_transparent_png_on_white() -> None:
    im = Image.new("RGBA", (4, 4), (0, 0, 0, 0))
    assert _flatten(im).getpixel((0, 0)) == (255, 255, 255)


def test_standard_thumb_for_narrow_originals():
    from pipeline.sources.commons import standard_thumb

    orig = "https://upload.wikimedia.org/wikipedia/commons/4/4c/Lamp%20A.png"
    info = {"thumb_url": orig, "orig_url": orig, "width": 800, "mime": "image/png"}
    assert standard_thumb(info) == (
        "https://thumb.wikimedia.org/wikipedia/commons/thumb/4/4c/Lamp%20A.png/500px-Lamp%20A.png"
    )
    wide = dict(info, thumb_url="https://thumb.wikimedia.org/x/960px-a.jpg", width=3000)
    assert standard_thumb(wide) == "https://thumb.wikimedia.org/x/960px-a.jpg"
    svg = dict(info, mime="image/svg+xml")
    assert standard_thumb(svg) == orig
