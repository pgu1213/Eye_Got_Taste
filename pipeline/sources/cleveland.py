"""클리블랜드 미술관(Cleveland Museum of Art) 수집 (구현 명세 W2).

목록: GET https://openaccess-api.clevelandart.org/api/artworks/ 에 cc0, has_image=1, type, limit, skip, fields
조건: 받은 레코드의 share_license_status가 CC0인 것만.
이미지: images.web.url
"""

from __future__ import annotations

from typing import Any

from pipeline.http import PoliteClient

SOURCE = "cleveland"
API = "https://openaccess-api.clevelandart.org/api/artworks/"
PAGE = 100
PROBE_PAGE = 1000
FIELDS = ",".join(
    [
        "id",
        "accession_number",
        "title",
        "creators",
        "creation_date_earliest",
        "creation_date_latest",
        "type",
        "department",
        "culture",
        "technique",
        "share_license_status",
        "images",
        "url",
    ]
)


def evidence_url(source_id: str) -> str:
    return f"{API}{source_id}"


def _base(type_value: str | None) -> dict[str, Any]:
    p: dict[str, Any] = {"cc0": 1, "has_image": 1}
    if type_value is not None:
        p["type"] = type_value
    return p


def probe_types(client: PoliteClient) -> list[dict[str, Any]]:
    """CC0이면서 이미지가 있는 작품 전체를 훑어 유형 값과 건수를 센다."""
    counts: dict[str, int] = {}
    skip = 0
    while True:
        got = client.get_json(
            SOURCE, API, {**_base(None), "fields": "id,type", "limit": PROBE_PAGE, "skip": skip}
        )
        data = got.data.get("data") or []
        for rec in data:
            t = rec.get("type") or ""
            counts[t] = counts.get(t, 0) + 1
        total = int((got.data.get("info") or {}).get("total") or 0)
        skip += PROBE_PAGE
        if not data or skip >= total:
            break
    return [{"title": t, "cc0_with_image": n} for t, n in sorted(counts.items())]


def count(client: PoliteClient, type_value: str) -> int:
    got = client.get_json(SOURCE, API, {**_base(type_value), "fields": "id", "limit": 1, "skip": 0})
    return int((got.data.get("info") or {}).get("total") or 0)


def fetch_page(client: PoliteClient, type_value: str, offset: int) -> tuple[list[dict[str, Any]], str]:
    got = client.get_json(SOURCE, API, {**_base(type_value), "fields": FIELDS, "limit": PAGE, "skip": offset})
    return list(got.data.get("data") or []), got.fetched_at


def _int(x: Any) -> int | None:
    try:
        return int(x)
    except (TypeError, ValueError):
        return None


def creator_name(creators: list[dict[str, Any]] | None) -> str:
    for c in creators or []:
        desc = (c.get("description") or "").strip()
        if desc:
            return desc.split(" (", 1)[0].strip()
    return ""


def _as_list(x: Any) -> list[str]:
    if x is None:
        return []
    if isinstance(x, list):
        return [str(v) for v in x if v]
    return [str(x)] if str(x).strip() else []


def to_candidate(rec: dict[str, Any], stratum: str, fetched_at: str) -> dict[str, Any] | None:
    if rec.get("share_license_status") != "CC0":
        return None
    images = rec.get("images") or {}
    web = images.get("web") or {}
    if not web.get("url"):
        return None
    orig = images.get("full") or images.get("print") or web
    sid = str(rec["id"])
    return {
        "id": f"{SOURCE}:{sid}",
        "source": SOURCE,
        "source_id": sid,
        "source_url": rec.get("url") or f"https://www.clevelandart.org/art/{rec.get('accession_number', '')}",
        "title": rec.get("title") or "",
        "creator": creator_name(rec.get("creators")),
        "date_start": rec.get("creation_date_earliest"),
        "date_end": rec.get("creation_date_latest"),
        "stratum": stratum,
        "image_url": web["url"],
        "orig_width": _int(orig.get("width")),
        "orig_height": _int(orig.get("height")),
        "license": "CC0",
        "evidence_url": evidence_url(sid),
        "checked_at": fetched_at,
        "institution_terms": {
            "style": [],  # 클리블랜드 기록에는 양식 필드가 없다
            "classification": _as_list(rec.get("type")),
            "technique": _as_list(rec.get("technique")),
        },
        "subjects": [],
        "institution": {
            "artwork_type": rec.get("type"),
            "department": rec.get("department"),
            "culture": _as_list(rec.get("culture")),
            "accession_number": rec.get("accession_number"),
        },
    }


def check_rights(client: PoliteClient, row: dict[str, Any]) -> tuple[bool, str]:
    got = client.get_json(SOURCE, row["evidence_url"], None, use_cache=False)
    d = got.data.get("data") or {}
    status = d.get("share_license_status")
    if status != "CC0":
        return False, f"share_license_status={status}"
    return True, "share_license_status=CC0"
