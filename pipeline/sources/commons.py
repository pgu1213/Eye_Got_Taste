"""Wikimedia Commons 수집 (KB 0.2.0 현대 이미지 추가).

메타데이터: https://commons.wikimedia.org/w/api.php (action=query, prop=imageinfo, extmetadata)
- 파일 이름 50개씩 묶어 묻는다. 분류(categorymembers)와 검색(search) 생성기도 같은 imageinfo를 붙여 받는다.
- 라이선스는 extmetadata의 LicenseShortName과 License 코드로 정한다(pipeline.licenses.normalize_commons).
  CC0, PD, CC BY, CC BY-SA만 받는다.
- 작가(Artist)와 표기 문구를 장부에 남긴다. CC BY와 CC BY-SA는 화면에 표기가 반드시 붙어야 한다.
이미지: imageinfo가 준 960px 폭 섬네일(2026년부터 thumb.wikimedia.org). 원본이 더 작으면 원본(upload.wikimedia.org).
  960은 Wikimedia 표준 섬네일 단계라 캐시에 있을 가능성이 크다. 원본을 직접 받는 것은 429와 함께
  '표준 크기 섬네일을 쓰라'는 안내가 나와 쓰지 않는다(2026-12-09 실측).
  캐시에 없는 섬네일은 IP마다 몇 장씩만 만들어 주고 429(Retry-After 600초)를 낸다. 그런 이미지는 대기로 남긴다.
Commons API는 출구 IP 단위 요청 제한이 빡빡해 호스트 간격을 5초로 둔다(pipeline.http.HOST_INTERVAL).
"""

from __future__ import annotations

import html
import re
from typing import Any
from urllib.parse import quote, urlsplit, urlunsplit

from pipeline.http import Cached, PoliteClient
from pipeline.licenses import attribution_text, license_url, normalize_commons

SOURCE = "commons"
API = "https://commons.wikimedia.org/w/api.php"
THUMB_WIDTH = 960
# Wikimedia가 미리 만들어 두는 표준 섬네일 폭(https://www.mediawiki.org/wiki/Common_thumbnail_sizes).
# 원본이 960px보다 좁으면 API가 섬네일 대신 원본 주소를 주는데, 원본 직접 요청은 같은 IP에서 429로 막힌다.
# 그래서 원본보다 작은 표준 폭 가운데 가장 큰 것을 섬네일 서버에서 받는다.
THUMB_STEPS = (250, 330, 500, 960)
BATCH = 50
EXT_FIELDS = (
    "LicenseShortName|License|LicenseUrl|Artist|Credit|DateTimeOriginal|DateTime|ObjectName|"
    "AttributionRequired|Copyrighted|Restrictions|NonFree"
)
_TAG = re.compile(r"<[^>]+>")
_SPACE = re.compile(r"\s+")
_YEAR = re.compile(r"(?<!\d)(1[5-9]\d\d|20\d\d)(?!\d)")


def _ii_params() -> dict[str, Any]:
    return {
        "prop": "imageinfo",
        "iiprop": "url|size|mime|extmetadata",
        "iiurlwidth": THUMB_WIDTH,
        "iiextmetadatafilter": EXT_FIELDS,
    }


def _query(client: PoliteClient, params: dict[str, Any], *, use_cache: bool = True) -> Cached:
    full = {"action": "query", "format": "json", "formatversion": "2", **params}
    return client.get_json(SOURCE, API, full, use_cache=use_cache)


def strip_html(s: str | None) -> str:
    text = _TAG.sub(" ", s or "")
    return _SPACE.sub(" ", html.unescape(text)).strip()


def clean_url(url: str) -> str:
    """섬네일 주소에서 utm 질의 문자열을 뗀다(같은 파일을 같은 주소로 적으려고)."""
    p = urlsplit(url)
    return urlunsplit((p.scheme or "https", p.netloc, p.path, "", ""))


def file_title(name: str) -> str:
    """'Foo bar.jpg', 'File:Foo_bar.jpg', Special:FilePath 주소 → 'File:Foo bar.jpg'."""
    from urllib.parse import unquote

    n = unquote(name.strip())
    if "Special:FilePath/" in n:
        n = n.split("Special:FilePath/", 1)[1]
    if n.startswith("File:"):
        n = n[5:]
    return "File:" + n.replace("_", " ")


def evidence_url(title: str) -> str:
    """권리 근거 주소: 이 파일의 라이선스 extmetadata를 돌려주는 API 주소."""
    return (
        f"{API}?action=query&format=json&formatversion=2&prop=imageinfo&iiprop=extmetadata"
        f"&iiextmetadatafilter=LicenseShortName%7CLicense%7CArtist&titles={quote(title)}"
    )


# ---- 묻기 ------------------------------------------------------------------
def _pages(got: Cached) -> list[dict[str, Any]]:
    return list(((got.data or {}).get("query") or {}).get("pages") or [])


def imageinfo(client: PoliteClient, titles: list[str]) -> dict[str, tuple[dict[str, Any], str]]:
    """파일 이름 목록 → {제목: (페이지, 받은 시각)}. 없는 파일은 빠진다. 50개씩 묶어 묻는다."""
    out: dict[str, tuple[dict[str, Any], str]] = {}
    uniq = sorted(set(titles))
    for i in range(0, len(uniq), BATCH):
        chunk = uniq[i : i + BATCH]
        got = _query(client, _ii_params() | {"titles": "|".join(chunk)})
        norm = {n["from"]: n["to"] for n in ((got.data.get("query") or {}).get("normalized") or [])}
        by_title = {p["title"]: p for p in _pages(got) if not p.get("missing") and p.get("imageinfo")}
        for t in chunk:
            p = by_title.get(norm.get(t, t))
            if p:
                out[t] = (p, got.fetched_at)
    return out


def category_files(client: PoliteClient, category: str, limit: int = 500) -> list[tuple[dict[str, Any], str]]:
    """분류 바로 아래 파일(하위 분류 제외)과 imageinfo. 정렬 순서는 API의 분류 정렬 키."""
    out: list[tuple[dict[str, Any], str]] = []
    cont: dict[str, Any] = {}
    while len(out) < limit:
        params = _ii_params() | {
            "generator": "categorymembers",
            "gcmtitle": category,
            "gcmtype": "file",
            "gcmlimit": BATCH,
        } | cont
        got = _query(client, params)
        out += [(p, got.fetched_at) for p in _pages(got) if p.get("imageinfo")]
        nxt = got.data.get("continue")
        if not nxt:
            break
        cont = {k: v for k, v in nxt.items() if k != "continue"}
    return out[:limit]


def search_files(client: PoliteClient, query: str, limit: int = 100) -> list[tuple[dict[str, Any], str]]:
    """파일 이름공간(6) 검색과 imageinfo."""
    out: list[tuple[dict[str, Any], str]] = []
    offset = 0
    while len(out) < limit:
        params = _ii_params() | {
            "generator": "search",
            "gsrsearch": query,
            "gsrnamespace": 6,
            "gsrlimit": BATCH,
            "gsroffset": offset,
        }
        got = _query(client, params)
        pages = sorted(_pages(got), key=lambda p: p.get("index", 0))
        out += [(p, got.fetched_at) for p in pages if p.get("imageinfo")]
        nxt = got.data.get("continue")
        if not nxt or not pages:
            break
        offset = int(nxt.get("gsroffset", offset + BATCH))
    return out[:limit]


# ---- 페이지 → 정보 -----------------------------------------------------------
def _ext(ii: dict[str, Any], key: str) -> str:
    return str(((ii.get("extmetadata") or {}).get(key) or {}).get("value") or "")


def parse_year(text: str) -> int | None:
    """'2015-06-12 14:33', '8 August 2005', 'circa 1968' 같은 문자열에서 첫 연도."""
    m = _YEAR.search(strip_html(text))
    return int(m.group(1)) if m else None


def file_info(page: dict[str, Any]) -> dict[str, Any]:
    """imageinfo 한 페이지에서 수집에 쓰는 값만 뽑는다."""
    ii = page["imageinfo"][0]
    lic = normalize_commons(_ext(ii, "LicenseShortName"), _ext(ii, "License"))
    author = strip_html(_ext(ii, "Artist"))
    if len(author) > 200:
        author = author[:200].rsplit(" ", 1)[0] + "…"
    return {
        "title": page["title"],
        "pageid": page.get("pageid"),
        "mime": ii.get("mime"),
        "width": ii.get("width"),
        "height": ii.get("height"),
        "thumb_url": clean_url(ii.get("thumburl") or ii.get("url") or ""),
        "orig_url": clean_url(ii.get("url") or ""),
        "bytes": ii.get("size"),
        "thumb_width": ii.get("thumbwidth"),
        "thumb_height": ii.get("thumbheight"),
        "page_url": ii.get("descriptionurl") or f"https://commons.wikimedia.org/wiki/{quote(page['title'])}",
        "license_raw": _ext(ii, "LicenseShortName"),
        "license": lic,
        "nonfree": _ext(ii, "NonFree").lower() == "true",
        "restrictions": _ext(ii, "Restrictions"),
        "author": author,
        "date_original": strip_html(_ext(ii, "DateTimeOriginal")),
        "object_name": strip_html(_ext(ii, "ObjectName")),
    }


def standard_thumb(info: dict[str, Any]) -> str:
    """받을 주소. API가 섬네일을 주었으면 그대로, 원본만 주었으면 원본보다 작은 표준 폭 섬네일."""
    url, orig = info["thumb_url"], info["orig_url"]
    if info.get("mime") == "image/svg+xml" or url != orig:
        return url
    width = int(info.get("width") or 0)
    step = max((s for s in THUMB_STEPS if s < width), default=None)
    parts = urlsplit(orig)
    marker = "/wikipedia/commons/"
    if step is None or marker not in parts.path:
        return url
    head, name = parts.path.rsplit("/", 1)
    base, hashed = head.split(marker, 1)
    path = f"{base}{marker}thumb/{hashed}/{name}/{step}px-{name}"
    return urlunsplit(("https", "thumb.wikimedia.org", path, "", ""))


def to_candidate(info: dict[str, Any], meta: dict[str, Any], fetched_at: str) -> dict[str, Any]:
    """파일 정보와 선택자 메타데이터(작품 이름, 작가, 연대, 갈래, 양식)를 후보 레코드로 바꾼다.

    meta: stratum, title, creator, date_start, date_end, date_basis, styles, kind, wikidata, selector
    """
    lic = info["license"]
    author = info["author"]
    svg = info.get("mime") == "image/svg+xml"
    image_url = standard_thumb(info)
    return {
        "id": f"{SOURCE}:{info['pageid']}",
        "source": SOURCE,
        "source_id": info["title"],
        "source_url": info["page_url"],
        "title": meta.get("title") or info["object_name"] or info["title"][5:].rsplit(".", 1)[0],
        "creator": meta.get("creator") or author,
        "date_start": meta["date_start"],
        "date_end": meta.get("date_end") or meta["date_start"],
        "stratum": meta["stratum"],
        "image_url": image_url,
        # SVG는 원본 크기가 의미 없으므로 960px로 그린 섬네일 크기로 판단한다
        "orig_width": info["thumb_width"] if svg else info["width"],
        "orig_height": info["thumb_height"] if svg else info["height"],
        "license": lic,
        "license_url": license_url(lic),
        "author": author,
        "attribution": attribution_text(author, lic, "Wikimedia Commons"),
        "evidence_url": evidence_url(info["title"]),
        "checked_at": fetched_at,
        "institution_terms": {
            "style": list(meta.get("styles") or []),
            "classification": [meta["kind"]] if meta.get("kind") else [],
            "technique": [],
        },
        "subjects": [],
        "institution": {
            "kind": meta.get("kind"),
            "wikidata": meta.get("wikidata"),
            "date_basis": meta.get("date_basis"),
            "selector": meta.get("selector"),
            "commons_license": info["license_raw"],
            "mime": info.get("mime"),
        },
    }


# ---- 권리 재확인 -------------------------------------------------------------
def check_rights(client: PoliteClient, row: dict[str, Any]) -> tuple[bool, str]:
    """근거 주소를 새로 물어 라이선스가 그대로인지 본다(저장본을 쓰지 않음)."""
    got = client.get_json(SOURCE, row["evidence_url"], use_cache=False)
    pages = _pages(got)
    if not pages or pages[0].get("missing") or not pages[0].get("imageinfo"):
        return False, "파일이 없음"
    ii = pages[0]["imageinfo"][0]
    lic = normalize_commons(_ext(ii, "LicenseShortName"), _ext(ii, "License"))
    if lic is None:
        return False, f"허용하지 않는 라이선스로 바뀜: {_ext(ii, 'LicenseShortName')}"
    if lic != row["license"]:
        return False, f"라이선스가 바뀜 {row['license']} → {lic}"
    return True, lic
