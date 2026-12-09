"""네트워크 없이 수집 경로를 검사하기 위한 가짜 미술관, Getty, Wikidata.

httpx.MockTransport로 시카고 검색 API, 시카고 IIIF, 클리블랜드 API와 CDN, Getty SPARQL, Wikidata SPARQL을 흉내 낸다.
실제 API의 응답 모양(pagination.total, info.total, data, results.bindings)만 따르고 내용은 합성이다.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import numpy as np
from PIL import Image, ImageDraw

AIC_WINDOW = 1_000

AIC_TYPES = [
    (1, "Painting"),
    (18, "Print"),
    (2, "Drawing and Watercolor"),
    (4, "Textile"),
    (5, "Design"),
    (6, "Architectural Drawing"),
    (7, "Photograph"),
    (8, "Book"),
    (9, "Sculpture"),
    (10, "Decorative Arts"),
    (11, "Ceramics"),
    (12, "Glass"),
    (13, "Furniture"),
    (14, "Metalwork"),
]
CMA_TYPES = [
    "Painting",
    "Print",
    "Drawing",
    "Textile",
    "Ceramic",
    "Glass",
    "Metalwork",
    "Furniture and woodwork",
    "Jewelry",
    "Photograph",
    "Book Binding",
    "Manuscript",
    "Sculpture",
    "Tapestry",
    "Embroidery",
    "Bound Volume",
]
STYLE_CYCLE = ["Impressionism", "Art Deco", "Ukiyo-e", "Edo period (1615-1868)", "Bauhaus"]
DUPLICATE_OF = {"aic-img-9": "aic-img-4"}  # 같은 그림이 두 레코드에 붙은 경우


def image_bytes(seed_text: str, size: tuple[int, int] = (843, 700)) -> bytes:
    seed_text = DUPLICATE_OF.get(seed_text, seed_text)
    seed = int(hashlib.sha256(seed_text.encode()).hexdigest()[:8], 16)
    rng = np.random.default_rng(seed)
    bg = tuple(int(v) for v in rng.integers(0, 256, 3))
    im = Image.new("RGB", size, bg)
    d = ImageDraw.Draw(im)
    for _ in range(int(rng.integers(3, 25))):
        x0, y0 = int(rng.integers(0, size[0])), int(rng.integers(0, size[1]))
        x1, y1 = x0 + int(rng.integers(20, 400)), y0 + int(rng.integers(20, 400))
        col = tuple(int(v) for v in rng.integers(0, 256, 3))
        if rng.random() < 0.5:
            d.rectangle((x0, y0, x1, y1), fill=col)
        else:
            d.ellipse((x0, y0, x1, y1), fill=col)
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def _aic_records(per_type: int) -> list[dict[str, Any]]:
    recs = []
    rid = 1000
    for tid, title in AIC_TYPES:
        for k in range(per_type):
            rid += 1
            n = rid - 1000
            small = k == 1  # 원본이 작아 걸러질 것
            recs.append(
                {
                    "id": rid,
                    "title": "Nude study" if k == 2 else f"{title} {k}",
                    "artist_display": f"Artist {n % 23}\nFrench, 1840-1900" if k % 4 else "Unknown\nJapan",
                    "date_start": 1700 + (n * 37) % 300,
                    "date_end": 1705 + (n * 37) % 300,
                    "image_id": f"aic-img-{n}",
                    "is_public_domain": True,
                    "artwork_type_title": title,
                    "artwork_type_id": tid,
                    "department_title": "Dept",
                    "classification_titles": ["poster"] if (title == "Print" and k % 5 == 0) else ["etching"],
                    "style_titles": ["Impressionism"] if n % 2 == 0 else [STYLE_CYCLE[n % len(STYLE_CYCLE)]],
                    "technique_titles": ["etching"],
                    "subject_titles": ["landscapes"],
                    "medium_display": "ink",
                    "thumbnail": {"width": 400 if small else 3000, "height": 300 if small else 2500},
                }
            )
    return recs


def _cma_records(per_type: int) -> list[dict[str, Any]]:
    recs = []
    rid = 5000
    for title in CMA_TYPES:
        for k in range(per_type):
            rid += 1
            acc = f"19{rid}.1"
            recs.append(
                {
                    "id": rid,
                    "accession_number": acc,
                    "title": f"{title} {k}",
                    "creators": [{"description": f"Maker {rid % 17} (American, 1850-1920)"}] if k % 3 else [],
                    "creation_date_earliest": 1500 + (rid * 53) % 500,
                    "creation_date_latest": 1510 + (rid * 53) % 500,
                    "type": title,
                    "department": "Dept",
                    "culture": ["America"],
                    "technique": "oil",
                    "share_license_status": "Copyrighted" if k == 3 else "CC0",
                    "images": {
                        "web": {
                            "url": f"https://openaccess-cdn.clevelandart.org/{acc}/{acc}_web.jpg",
                            "width": "893",
                            "height": "700",
                        },
                        "full": {"width": "4000", "height": "3000"},
                    },
                    "url": f"https://clevelandart.org/art/{acc}",
                }
            )
    return recs


def _match_aic(rec: dict[str, Any], q: dict[str, Any]) -> bool:
    b = q["bool"]
    for f in b.get("filter", []):
        if "term" in f and not rec.get("is_public_domain"):
            return False
        if "terms" in f and rec["artwork_type_id"] not in f["terms"]["artwork_type_id"]:
            return False
        if "bool" in f:
            wanted = [s["match_phrase"]["classification_titles"] for s in f["bool"]["should"]]
            if not set(wanted) & set(rec["classification_titles"]):
                return False
    for f in b.get("must_not", []):
        if f["match_phrase"]["classification_titles"] in rec["classification_titles"]:
            return False
    return True


class FakeWorld:
    def __init__(self, per_type: int = 12) -> None:
        self.aic = _aic_records(per_type)
        self.cma = _cma_records(per_type)
        self.requests: list[str] = []
        self.revoked: set[str] = set()  # 권리 재확인에서 조건이 바뀐 레코드 (출처:식별자)

    # ---- 시카고 ----
    def _aic(self, req: httpx.Request) -> httpx.Response:
        path = req.url.path
        if path == "/api/v1/artwork-types":
            return httpx.Response(200, json={"data": [{"id": i, "title": t} for i, t in AIC_TYPES]})
        if path == "/api/v1/artworks/search":
            body = json.loads(req.content)
            size, off = body["size"], body["from"]
            q = body["query"]
            if "function_score" in q:  # 실제 API처럼 씨앗으로 섞은 순서를 흉내 낸다
                q = q["function_score"]["query"]
            hits = sorted((r for r in self.aic if _match_aic(r, q)), key=lambda r: r["id"])
            if off + size > AIC_WINDOW:  # 실제 API는 from + size가 1,000을 넘으면 403
                return httpx.Response(403, json={"error": "Invalid number of results"})
            return httpx.Response(
                200, json={"pagination": {"total": len(hits)}, "data": hits[off : off + size] if size else []}
            )
        m = re.fullmatch(r"/api/v1/artworks/(\d+)", path)
        if m:
            rec = next(r for r in self.aic if r["id"] == int(m.group(1)))
            d = {
                "id": rec["id"],
                "is_public_domain": f"aic:{rec['id']}" not in self.revoked,
                "image_id": rec["image_id"],
            }
            return httpx.Response(200, json={"data": d})
        return httpx.Response(404)

    # ---- 클리블랜드 ----
    def _cma(self, req: httpx.Request) -> httpx.Response:
        path = req.url.path
        q = {k: v[0] for k, v in parse_qs(urlsplit(str(req.url)).query).items()}
        if path == "/api/artworks/":
            hits = [r for r in self.cma if "type" not in q or r["type"] == q["type"]]
            # 서버도 cc0로 거르지만, 한 건은 일부러 섞어 보낸다(받은 레코드를 다시 확인하는지 보려고)
            hits = [r for r in hits if r["share_license_status"] == "CC0" or r["type"] == "Painting"]
            hits.sort(key=lambda r: r["id"])
            skip, limit = int(q.get("skip", 0)), int(q.get("limit", 100))
            return httpx.Response(200, json={"info": {"total": len(hits)}, "data": hits[skip : skip + limit]})
        m = re.fullmatch(r"/api/artworks/(\d+)", path)
        if m:
            rec = next(r for r in self.cma if r["id"] == int(m.group(1)))
            status = (
                "Copyrighted" if f"cleveland:{rec['id']}" in self.revoked else rec["share_license_status"]
            )
            return httpx.Response(200, json={"data": {"id": rec["id"], "share_license_status": status}})
        return httpx.Response(404)

    # ---- Getty, Wikidata ----
    AAT = {
        "impressionism": [("300021503", "Impressionist", ["Impressionist", "Impressionism"], ["300021471"])],
        "art deco": [("300021472", "Art Deco", ["Art Deco (style)"], [])],
        "bauhaus": [("300021478", "Bauhaus", ["Bauhaus"], [])],
        "ukiyo-e": [
            ("300018000", "Ukiyo-e", ["Ukiyo-e"], []),
            ("300018001", "ukiyo-e prints", ["ukiyo-e"], []),
        ],
    }

    def _getty(self, req: httpx.Request) -> httpx.Response:
        # 새 Getty 끝점(Linked Art, CIDOC-CRM)은 폼 인코딩 POST만 받는다
        if req.method != "POST" or req.url.path != "/sparql":
            return httpx.Response(404, json={"errors": [{"status": 404, "title": "Record Not Found"}]})
        q = parse_qs(req.content.decode("utf-8"))["query"][0]
        entries = [e for es in self.AAT.values() for e in es]
        rows: list[dict[str, Any]] = []
        if "aat:300264088 rdfs:label ?l" in q:
            rows = [{"l": {"value": "Styles and Periods Facet"}}]
        elif "skos:broader+ aat:300264088" in q:
            if "OFFSET 0" in q:
                for aid, pref, labels, _b in entries:
                    for lab in labels:
                        rows.append(
                            {
                                "subj": {"value": f"http://vocab.getty.edu/aat/{aid}"},
                                "pref": {"value": f"{pref} (style)"},
                                "lit": {"value": lab},
                            }
                        )
                rows.append(
                    {
                        "subj": {"value": "http://vocab.getty.edu/aat/300021494"},
                        "pref": {"value": "<modern European fine arts styles and movements>"},
                        "lit": {"value": "<modern European fine arts styles and movements>"},
                    }
                )
        elif m := re.search(r"aat:(\d+) crm:P129i_is_subject_of", q):
            pref = next((p for a, p, _l, _b in entries if a == m.group(1)), "")
            rows = [{"note": {"value": f"Scope note for {pref}."}}]
        elif m := re.search(r"aat:(\d+) skos:broader \?broader", q):
            for aid, _p, _l, broader in entries:
                if aid == m.group(1):
                    rows = [{"broader": {"value": f"http://vocab.getty.edu/aat/{b}"}} for b in broader]
        elif m := re.search(r"aat:(\d+) crm:P1_is_identified_by", q):
            for aid, _p, labels, _b in entries:
                if aid == m.group(1):
                    rows = [{"lit": {"value": lab}} for lab in labels]
        return httpx.Response(200, json={"results": {"bindings": rows}})

    def _wikidata(self, req: httpx.Request) -> httpx.Response:
        q = parse_qs(urlsplit(str(req.url)).query)["query"][0]
        ids = re.findall(r'"(\d+)"', q.split("VALUES ?aat", 1)[1].split("}", 1)[0])
        ko = {"300021503": ("인상주의", "19세기 미술 사조"), "300021472": ("아르데코", "")}
        rows = []
        for a in ids:
            row: dict[str, Any] = {
                "aat": {"value": a},
                "item": {"value": f"http://www.wikidata.org/entity/Q{a[-4:]}"},
            }
            if a in ko:
                row["koLabel"] = {"value": ko[a][0]}
                if ko[a][1]:
                    row["koDesc"] = {"value": ko[a][1]}
            if a == "300021472":
                row["inf"] = {"value": "http://www.wikidata.org/entity/Q1503"}
            rows.append(row)
        return httpx.Response(200, json={"results": {"bindings": rows}})

    def handler(self, req: httpx.Request) -> httpx.Response:
        self.requests.append(f"{req.method} {req.url}")
        host = req.url.host
        if host == "api.artic.edu":
            return self._aic(req)
        if host == "www.artic.edu":
            m = re.search(r"/iiif/2/([^/]+)/", req.url.path)
            return httpx.Response(200, content=image_bytes(m.group(1)))  # type: ignore[union-attr]
        if host == "openaccess-api.clevelandart.org":
            return self._cma(req)
        if host == "openaccess-cdn.clevelandart.org":
            return httpx.Response(200, content=image_bytes(req.url.path))
        if host == "vocab.getty.edu":
            return self._getty(req)
        if host == "query.wikidata.org":
            return self._wikidata(req)
        return httpx.Response(404)

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)
