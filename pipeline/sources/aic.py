"""시카고 미술관(Art Institute of Chicago) 수집 (구현 명세 W2).

검색: POST https://api.artic.edu/api/v1/artworks/search (Elasticsearch 질의, size 최대 100, from)
조건: is_public_domain이 참이고 image_id가 있는 것. 받은 레코드에서 두 값을 다시 확인한다.
이미지: https://www.artic.edu/iiif/2/{image_id}/full/843,/0/default.jpg
시카고 미술관의 공개 도메인 이미지는 CC0로 공개된다.
"""

from __future__ import annotations

import json
from typing import Any

from pipeline.http import Cached, HttpFailure, PoliteClient

SOURCE = "aic"
API = "https://api.artic.edu/api/v1"
SEARCH_URL = f"{API}/artworks/search"
MAX_WINDOW = 1_000  # 검색 API의 from + size 상한 (2026-12-09 실측. 1,000을 넘으면 403)
SHUFFLE_SEED = 20261209  # 결과 순서를 고정 씨앗으로 섞는 값
PAGE = 100
FIELDS = [
    "id",
    "title",
    "artist_display",
    "date_start",
    "date_end",
    "image_id",
    "is_public_domain",
    "artwork_type_title",
    "artwork_type_id",
    "department_title",
    "classification_titles",
    "style_titles",
    "technique_titles",
    "subject_titles",
    "medium_display",
    "thumbnail",
]


def iiif_url(image_id: str) -> str:
    return f"https://www.artic.edu/iiif/2/{image_id}/full/843,/0/default.jpg"


def evidence_url(source_id: str) -> str:
    return f"{API}/artworks/{source_id}"


def record_url(source_id: str) -> str:
    return f"https://www.artic.edu/artworks/{source_id}"


# ---- 유형 목록 ------------------------------------------------------------
def probe_types(client: PoliteClient) -> list[dict[str, Any]]:
    """유형 전체와, 유형마다 공개 도메인이면서 이미지가 있는 작품 수."""
    got = client.get_json(SOURCE, f"{API}/artwork-types", {"limit": 100, "fields": "id,title"})
    types = sorted(got.data.get("data") or [], key=lambda t: t["id"])
    out = []
    for t in types:
        total = count(client, build_query({"artwork_type_title": [t["title"]]}, {t["title"]: t["id"]}))
        out.append({"id": t["id"], "title": t["title"], "public_domain_with_image": total})
    return out


# ---- 질의 ----------------------------------------------------------------
def build_query(selector: dict[str, Any], type_ids: dict[str, int]) -> dict[str, Any]:
    ids = [type_ids[t] for t in selector["artwork_type_title"]]
    flt: list[dict[str, Any]] = [
        {"term": {"is_public_domain": True}},
        {"exists": {"field": "image_id"}},
        {"terms": {"artwork_type_id": ids}},
    ]
    anyof = selector.get("classification_any") or []
    if anyof:
        flt.append(
            {
                "bool": {
                    "should": [{"match_phrase": {"classification_titles": t}} for t in anyof],
                    "minimum_should_match": 1,
                }
            }
        )
    q: dict[str, Any] = {"bool": {"filter": flt}}
    none = selector.get("classification_none") or []
    if none:
        q["bool"]["must_not"] = [{"match_phrase": {"classification_titles": t}} for t in none]
    return q


def _search(client: PoliteClient, query: dict[str, Any], offset: int, size: int) -> Cached:
    body: dict[str, Any] = {"query": query, "fields": ",".join(FIELDS), "size": size, "from": offset}
    if size > 0:
        # 앞 1,000건만 볼 수 있어서 id 순으로 자르면 오래된 기록만 남는다.
        # 기관 인기 가중(boost)을 끄고 고정 씨앗으로 섞어 전체에서 고르게 뽑는다.
        body["boost"] = False
        body["query"] = {
            "function_score": {
                "query": query,
                "boost_mode": "replace",
                "random_score": {"seed": SHUFFLE_SEED, "field": "id"},
            }
        }
    try:
        return client.get_json(SOURCE, SEARCH_URL, method="POST", body=body)
    except HttpFailure as e:
        if e.status == 405:  # POST를 받지 않으면 같은 내용을 params로 보낸다
            return client.get_json(SOURCE, SEARCH_URL, {"params": json.dumps(body, sort_keys=True)})
        raise


def count(client: PoliteClient, query: dict[str, Any]) -> int:
    got = _search(client, query, 0, 0)
    return int((got.data.get("pagination") or {}).get("total") or 0)


def fetch_page(client: PoliteClient, query: dict[str, Any], offset: int) -> tuple[list[dict[str, Any]], str]:
    got = _search(client, query, offset, PAGE)
    return list(got.data.get("data") or []), got.fetched_at


# ---- 레코드 → 후보 ---------------------------------------------------------
def creator_name(artist_display: str | None) -> str:
    if not artist_display:
        return ""
    return artist_display.split("\n", 1)[0].strip()


def to_candidate(rec: dict[str, Any], stratum: str, fetched_at: str) -> dict[str, Any] | None:
    """공개 도메인과 이미지 식별자를 다시 확인하고 후보 레코드로 바꾼다. 조건이 안 맞으면 None."""
    if rec.get("is_public_domain") is not True or not rec.get("image_id"):
        return None
    sid = str(rec["id"])
    thumb = rec.get("thumbnail") or {}
    return {
        "id": f"{SOURCE}:{sid}",
        "source": SOURCE,
        "source_id": sid,
        "source_url": record_url(sid),
        "title": rec.get("title") or "",
        "creator": creator_name(rec.get("artist_display")),
        "date_start": rec.get("date_start"),
        "date_end": rec.get("date_end"),
        "stratum": stratum,
        "image_url": iiif_url(rec["image_id"]),
        "orig_width": thumb.get("width"),
        "orig_height": thumb.get("height"),
        "license": "CC0",
        "evidence_url": evidence_url(sid),
        "checked_at": fetched_at,
        "institution_terms": {
            "style": list(rec.get("style_titles") or []),
            "classification": list(rec.get("classification_titles") or []),
            "technique": list(rec.get("technique_titles") or []),
        },
        "subjects": list(rec.get("subject_titles") or []),
        "institution": {
            "artwork_type": rec.get("artwork_type_title"),
            "department": rec.get("department_title"),
            "medium": rec.get("medium_display"),
            "image_id": rec.get("image_id"),
        },
    }


# ---- 권리 재확인 -------------------------------------------------------------
def check_rights(client: PoliteClient, row: dict[str, Any]) -> tuple[bool, str]:
    """근거 주소를 새로 물어 공개 조건이 그대로인지 확인한다(저장본을 쓰지 않음)."""
    got = client.get_json(
        SOURCE,
        row["evidence_url"],
        {"fields": "id,is_public_domain,image_id"},
        use_cache=False,
    )
    d = got.data.get("data") or {}
    if d.get("is_public_domain") is not True:
        return False, "is_public_domain이 참이 아님"
    if not d.get("image_id"):
        return False, "image_id가 없음"
    image_url = row.get("image_url") or ""
    if image_url and f"/{d['image_id']}/" not in image_url:
        return False, f"image_id가 바뀜 → {d['image_id']}"
    return True, "is_public_domain=true"
