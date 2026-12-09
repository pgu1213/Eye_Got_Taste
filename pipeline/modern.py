"""1950년 이후 현대 이미지 수집 (python -m pipeline collect-modern, KB 0.2.0).

0.1.0의 미술관 1,000장은 가장 늦은 것이 1946년이라, 평가 화면이 옛 그림만 보인다는 의견이 있었다.
이 명령은 Wikimedia Commons에서 1950년 이후 작품 이미지를 갈래 여덟 개에 고르게 더한다.

1. pipeline/sources/modern.yaml의 선택자마다 후보를 모은다.
   - wikidata: SPARQL로 작품 항목(건축가, 디자이너, 작가, 연대, 양식)과 대표 이미지 파일을 찾는다.
     작품의 연대와 작가는 Wikidata 값을 쓴다(date_basis: work_inception).
   - category, search: Commons 분류나 검색에서 파일을 찾는다. 연대는 파일의 DateTimeOriginal(촬영일 또는
     작품 날짜)을 쓰고, 선택자에 정해 둔 값이 있으면 그것을 쓴다.
2. 파일마다 Commons imageinfo로 라이선스, 작가, 크기를 받는다. CC0, PD, CC BY, CC BY-SA만 남기고,
   짧은 변 600px, 가로세로 비 2.2, 연대 1950년 이후를 본다.
3. 선택자마다 고정 씨앗으로 섞고, 검수 파일(modern_review.yaml)에서 뺀 것을 건너뛰며 take개를 고른다.
   모자라면 같은 선택자의 다음 후보로 채운다.
4. 이미지를 받아 흰 바탕 JPEG로 맞춘 뒤(투명 PNG, SVG 섬네일 대비) sha256과 pHash를 구한다.
   미술관 1,000장과 현대 후보 사이 중복, 작가 5장, 갈래 20%, 세기 35% 상한을 전체 기준으로 지킨다.
5. collection.jsonl과 ledger.jsonl을 미술관 행 + 현대 행으로 다시 쓰고 collect_modern_report.json을 남긴다.

collect를 다시 돌리면 미술관 행만 남으므로, 그 뒤에는 collect-modern도 다시 돌린다(저장된 응답으로 같은 결과).
"""

from __future__ import annotations

import io
import json
import random
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import yaml
from PIL import Image

from engine.release import image_key
from engine.types import STRATA
from pipeline.collect import IMAGES_DIR, image_path, sha256_bytes, size_reason
from pipeline.dedup import Selector, phash, violations
from pipeline.http import HttpFailure, OfflineMiss, PoliteClient
from pipeline.ledger import COLLECTION, LEDGER, MANIFESTS, ledger_row, read_jsonl, write_jsonl
from pipeline.licenses import attribution_required, rights_for
from pipeline.sources import commons

ROOT = Path(__file__).resolve().parent.parent
SELECTORS_FILE = Path(__file__).resolve().parent / "sources" / "modern.yaml"
REVIEW_FILE = Path(__file__).resolve().parent / "sources" / "modern_review.yaml"
REPORT = MANIFESTS / "collect_modern_report.json"
CANDIDATES = ROOT / "data" / "review" / "candidates.jsonl"  # 검수용, 저장소에 올리지 않음
RAW_FILES = ROOT / "data" / "raw" / "commons_files"
REVIEW_DIR = ROOT / "data" / "review"
WIKIDATA_SPARQL = "https://query.wikidata.org/sparql"
MIN_YEAR = 1950
MAX_YEAR = 2026
SEED = 20261209
MUSEUM_SOURCES = {"aic", "cleveland"}
PER_SELECTOR_CREATOR = 2  # 한 선택자 안에서 같은 작가는 2장까지(다양성)
PREFETCH_FACTOR = 8  # Wikidata 결과에서 take × 8개(최소 60)만 씨앗으로 뽑아 라이선스를 묻는다(Commons 요청 제한 때문)
CATEGORY_LIMIT = 200
JPEG_QUALITY = 92


# ---- 선택자와 검수 파일 --------------------------------------------------------
def load_selectors(path: Path = SELECTORS_FILE) -> dict[str, Any]:
    spec = yaml.safe_load(path.read_text(encoding="utf-8"))
    names = [s["name"] for s in spec["selectors"]]
    dup = [n for n, k in Counter(names).items() if k > 1]
    if dup:
        raise SystemExit(f"modern.yaml 선택자 이름이 겹칩니다: {dup}")
    for s in spec["selectors"]:
        if s["stratum"] not in STRATA:
            raise SystemExit(f"modern.yaml {s['name']}: 알 수 없는 갈래 {s['stratum']}")
    return spec


def load_review(path: Path = REVIEW_FILE) -> dict[str, Any]:
    if not path.exists():
        return {"excluded": {}, "approved": []}
    d = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {"excluded": dict(d.get("excluded") or {}), "approved": list(d.get("approved") or [])}


# ---- 후보 모으기 ----------------------------------------------------------------
def _bindings(data: dict[str, Any]) -> list[dict[str, str]]:
    rows = (data.get("results") or {}).get("bindings") or []
    return [{k: v.get("value", "") for k, v in row.items()} for row in rows]


def wikidata_rows(client: PoliteClient, query: str) -> list[dict[str, str]]:
    got = client.get_json("wikidata", WIKIDATA_SPARQL, method="POST", form={"query": query})
    return _bindings(got.data)


def _split(s: str | None) -> list[str]:
    return sorted({x.strip() for x in (s or "").split("|") if x.strip()})


def _year(s: str | None) -> int | None:
    try:
        return int(float(s)) if s not in (None, "") else None
    except ValueError:
        return None


def gather(
    client: PoliteClient, spec: dict[str, Any], seed: int = SEED
) -> tuple[dict[str, list[tuple[dict[str, Any], dict[str, Any], str]]], list[dict[str, Any]]]:
    """선택자 이름 → [(파일 정보, 메타, 받은 시각)]. 메타는 작품 이름, 작가, 연대, 양식 등."""
    raw: dict[str, list[tuple[str | dict[str, Any], dict[str, Any], str | None]]] = {}
    log: list[dict[str, Any]] = []
    wanted_titles: list[str] = []
    for sel in spec["selectors"]:
        base = {
            "stratum": sel["stratum"],
            "kind": sel.get("kind"),
            "selector": sel["name"],
        }
        items: list[tuple[str | dict[str, Any], dict[str, Any], str | None]] = []
        if sel["type"] == "wikidata":
            rows = wikidata_rows(client, sel["query"])
            for r in rows:
                y = _year(r.get("year"))
                if not r.get("img") or y is None:
                    continue
                y2 = _year(r.get("year_end"))
                title = commons.file_title(r["img"])
                meta = base | {
                    "title": r.get("label") or "",
                    "creator": ", ".join(_split(r.get("creators"))),
                    "date_start": y,
                    "date_end": max(y, y2) if y2 else y,
                    "date_basis": "work_inception",
                    "styles": _split(r.get("styles")),
                    "wikidata": r["item"].rsplit("/", 1)[-1],
                }
                items.append((title, meta, None))
            # 같은 항목의 여러 행 중 하나만, 그리고 씨앗으로 섞어 앞에서 prefetch개만 라이선스를 묻는다
            items.sort(key=lambda t: (t[1]["wikidata"], str(t[0])))
            uniq = list({t[1]["wikidata"]: t for t in items}.values())
            random.Random(f"{seed}:prefetch:{sel['name']}").shuffle(uniq)
            n_pre = int(sel.get("prefetch", max(60, PREFETCH_FACTOR * int(sel["take"]))))
            items = uniq[:n_pre]
            wanted_titles += [str(t[0]) for t in items]
            log.append({"selector": sel["name"], "type": "wikidata", "rows": len(rows), "items": len(uniq), "prefetched": len(items)})
        else:
            if sel["type"] == "category":
                pages = commons.category_files(client, sel["category"], int(sel.get("limit", CATEGORY_LIMIT)))
            elif sel["type"] == "search":
                pages = commons.search_files(client, sel["query"], int(sel.get("limit", 100)))
            else:
                raise SystemExit(f"알 수 없는 선택자 종류 {sel['type']}")
            for page, fetched_at in pages:
                meta = base | {
                    "title": "",
                    "creator": sel.get("creator") or "",
                    "date_start": sel.get("date"),
                    "date_end": sel.get("date"),
                    "date_basis": "selector" if sel.get("date") else sel.get("date_basis", "file_date"),
                    "styles": list(sel.get("styles") or []),
                    "wikidata": None,
                    "date_from_title": bool(sel.get("date_from_title")),
                    "date_title_first": sel.get("date_source") == "title",
                }
                items.append((page, meta, fetched_at))
            log.append({"selector": sel["name"], "type": sel["type"], "files": len(pages)})
        raw[sel["name"]] = items

    infos = commons.imageinfo(client, wanted_titles) if wanted_titles else {}
    out: dict[str, list[tuple[dict[str, Any], dict[str, Any], str]]] = {}
    for name, items in raw.items():
        lst = []
        for src, meta, fetched_at in items:
            if isinstance(src, str):
                got = infos.get(src)
                if got is None:
                    continue
                page, fetched_at = got
            else:
                page = src
            info = commons.file_info(page)
            if meta["date_start"] is None and meta.get("date_title_first"):
                # 우표처럼 파일 이름에 발행 연도가 있고 파일 날짜는 스캔한 날인 경우
                y = commons.parse_year(info["title"])
                if y is not None:
                    meta = meta | {"date_start": y, "date_end": y, "date_basis": "file_title"}
            if meta["date_start"] is None:
                y = commons.parse_year(info["date_original"])
                if y is None and meta.get("date_from_title"):
                    y = commons.parse_year(info["title"])
                    meta = meta | {"date_basis": "file_title"}
                meta = meta | {"date_start": y, "date_end": y}
            lst.append((info, meta, str(fetched_at)))
        out[name] = lst
    return out, log


def reject_reason(info: dict[str, Any], meta: dict[str, Any]) -> str | None:
    if info["license"] is None:
        return "license_not_allowed"
    if info["nonfree"]:
        return "nonfree"
    mime = info.get("mime") or ""
    if not (mime.startswith("image/") and mime != "image/gif"):
        return "not_still_image"
    y = meta.get("date_start")
    if y is None:
        return "date_unknown"
    if not (MIN_YEAR <= int(y) <= MAX_YEAR):
        return "date_before_1950" if int(y) < MIN_YEAR else "date_invalid"
    svg = mime == "image/svg+xml"
    w = info["thumb_width"] if svg else info["width"]
    h = info["thumb_height"] if svg else info["height"]
    if not (w and h):
        return "size_unknown"
    return size_reason(int(w), int(h))


def candidates(
    gathered: dict[str, list[tuple[dict[str, Any], dict[str, Any], str]]],
    spec: dict[str, Any],
    seed: int,
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Counter[str]]]:
    """선택자마다 거른 후보를 씨앗으로 섞은 순서로. 같은 파일, 같은 Wikidata 항목은 한 번만."""
    seen_files: set[str] = set()
    seen_items: set[str] = set()
    out: dict[str, list[dict[str, Any]]] = {}
    reasons: dict[str, Counter[str]] = {}
    for sel in spec["selectors"]:
        name = sel["name"]
        rej: Counter[str] = Counter()
        lst = []
        rows = sorted(gathered.get(name, []), key=lambda t: t[0]["title"])
        for info, meta, fetched_at in rows:
            r = reject_reason(info, meta)
            if r:
                rej[r] += 1
                continue
            lst.append(commons.to_candidate(info, meta, fetched_at))
        random.Random(f"{seed}:modern:{name}").shuffle(lst)
        kept = []
        per_creator: Counter[str] = Counter()
        for c in lst:
            if attribution_required(c["license"]) and not (c.get("author") or "").strip():
                # CC BY 계열은 화면에 작가를 적어야 하는데 Commons에 작가가 없다. 섞은 뒤에 거르므로
                # 이 규칙을 더해도 다른 후보의 순서는 바뀌지 않는다
                rej["author_missing_for_by"] += 1
                continue
            item = c["institution"].get("wikidata")
            ck = (c["creator"] or "").casefold()
            if c["id"] in seen_files or (item and item in seen_items):
                rej["same_file_or_item"] += 1
                continue
            if ck and per_creator[ck] >= int(sel.get("per_creator", PER_SELECTOR_CREATOR)):
                rej["selector_creator_cap"] += 1
                continue
            seen_files.add(c["id"])
            if item:
                seen_items.add(item)
            per_creator[ck] += 1
            kept.append(c)
        out[name] = kept
        reasons[name] = rej
    return out, reasons


# ---- 이미지 ------------------------------------------------------------------
def _flatten(im: Image.Image) -> Image.Image:
    """투명 부분은 흰 바탕에 얹고 RGB로."""
    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        rgba = im.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        bg.alpha_composite(rgba)
        return bg.convert("RGB")
    return im.convert("RGB")


TARGET_WIDTH = 960


def normalize_image(data: bytes) -> Image.Image:
    """받은 파일을 폭 960px 이하 RGB로. 큰 JPEG는 draft로 먼저 줄여 메모리를 아낀다."""
    from PIL import ImageOps

    Image.MAX_IMAGE_PIXELS = 400_000_000
    with Image.open(io.BytesIO(data)) as im:
        if im.format == "JPEG":
            im.draft("RGB", (TARGET_WIDTH * 2, TARGET_WIDTH * 2))
        im.load()
        im = ImageOps.exif_transpose(im)
        rgb = _flatten(im)
    if rgb.width > TARGET_WIDTH:
        h = max(1, round(rgb.height * TARGET_WIDTH / rgb.width))
        rgb = rgb.resize((TARGET_WIDTH, h), Image.Resampling.LANCZOS)
    return rgb


def fetch_image(client: PoliteClient, c: dict[str, Any], images_dir: Path = IMAGES_DIR) -> dict[str, Any]:
    """원본(또는 섬네일)을 data/raw/commons_files/에 받고, 폭 960px 흰 바탕 JPEG로 data/images/에 쓴다."""
    ext = Path(c["image_url"]).suffix.lower() or ".bin"
    raw = RAW_FILES / f"{image_key(c['id'])}{ext}"
    client.download(c["image_url"], raw)
    data = raw.read_bytes()
    out = image_path(c["id"], images_dir)
    if not out.exists():
        rgb = normalize_image(data)
        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=JPEG_QUALITY, optimize=True)
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".jpg.tmp")
        tmp.write_bytes(buf.getvalue())
        tmp.replace(out)
    stored = out.read_bytes()
    with Image.open(out) as im:
        im.load()
        w, h = im.size
        ph = phash(im)
    return {
        "image": {"sha256": sha256_bytes(stored), "phash": ph, "width": w, "height": h},
        "source_sha256": sha256_bytes(data),
    }


# ---- 레코드 --------------------------------------------------------------------
def reference_record(c: dict[str, Any]) -> dict[str, Any]:
    rights = rights_for(c["license"])
    return {
        "id": c["id"],
        "source": c["source"],
        "source_url": c["source_url"],
        "title": c["title"],
        "creator": c["creator"],
        "date_start": c["date_start"],
        "date_end": c["date_end"],
        "stratum": c["stratum"],
        "image": dict(c["image"]),
        "rights": {
            "license": c["license"],
            "storable": rights["storable"],
            "displayable": rights["displayable"],
            "ai_analyzable": rights["ai_analyzable"],
            "evidence_url": c["evidence_url"],
            "checked_at": c["checked_at"],
            "author": c["author"],
            "attribution": c["attribution"],
            "license_url": c["license_url"],
        },
        "institution_terms": c["institution_terms"],
        "institution": c.get("institution") or {},
    }


# ---- 본체 ------------------------------------------------------------------------
def collect_modern(
    client: PoliteClient,
    *,
    seed: int = SEED,
    selectors_file: Path = SELECTORS_FILE,
    review_file: Path = REVIEW_FILE,
    images_dir: Path = IMAGES_DIR,
    manifests: Path = MANIFESTS,
) -> dict[str, Any]:
    spec = load_selectors(selectors_file)
    review = load_review(review_file)
    excluded = review["excluded"]

    museum_refs = [r for r in read_jsonl(manifests / COLLECTION.name) if r["source"] in MUSEUM_SOURCES]
    museum_ledger = [r for r in read_jsonl(manifests / LEDGER.name) if r["source"] in MUSEUM_SOURCES]
    if not museum_refs:
        raise SystemExit("미술관 수집 목록이 없습니다. collect를 먼저 실행하세요")

    gathered, log = gather(client, spec, seed)
    by_sel, reasons = candidates(gathered, spec, seed)
    all_cands = [c | {"_order": i} for lst in by_sel.values() for i, c in enumerate(lst)]
    write_jsonl(CANDIDATES, all_cands)

    total_target = len(museum_refs) + sum(int(s["take"]) for s in spec["selectors"])
    sel = Selector(total_target)
    for r in museum_refs:  # 미술관 행을 먼저 넣어 상한과 중복의 기준으로 삼는다
        sel.accept(r)

    accepted: list[dict[str, Any]] = []
    skipped: Counter[str] = Counter()
    failures: list[dict[str, Any]] = []
    duplicates: list[list[Any]] = []
    shortfall: dict[str, int] = {}
    pending: list[str] = []
    downloaded_before = client.requests_sent
    for s in spec["selectors"]:
        want = int(s["take"])
        got = 0
        waiting = 0  # 429로 받지 못한 앞 순서 이미지 수. 있으면 뒤 후보는 받기만 하고 고르지 않는다(순서 보존)
        warmed = 0
        for c in by_sel[s["name"]]:
            if got >= want or (waiting and warmed >= want - got + 3):
                break
            if c["id"] in excluded:
                skipped["review_excluded"] += 1
                continue
            blocked = sel.blocked_by_caps(c)
            if blocked:
                skipped[f"cap_{blocked}"] += 1
                continue
            try:
                img = fetch_image(client, c, images_dir)
            except HttpFailure as e:
                if e.status == 429:
                    waiting += 1
                    pending.append(c["id"])
                    print(f"  대기 {c['id']} (429)", file=sys.stderr, flush=True)
                    continue
                failures.append({"id": c["id"], "url": c["image_url"], "error": str(e)[:200]})
                print(f"  실패 {c['id']} {str(e)[:120]}", file=sys.stderr, flush=True)
                continue
            except (OfflineMiss, OSError) as e:
                failures.append({"id": c["id"], "url": c["image_url"], "error": str(e)[:200]})
                print(f"  실패 {c['id']} {str(e)[:120]}", file=sys.stderr, flush=True)
                continue
            if waiting:
                warmed += 1
                continue
            c = dict(c) | img
            dup = sel.duplicate_of(c)
            if dup:
                duplicates.append([c["id"], dup[0], dup[1]])
                continue
            sel.accept(c)
            accepted.append(c)
            got += 1
            print(f"  {len(accepted)} {s['name']} {c['id']}", file=sys.stderr, flush=True)
        if got < want and not waiting:
            shortfall[s["name"]] = want - got

    refs = [reference_record(c) for c in accepted]
    ledger = [ledger_row(c) for c in accepted]
    all_refs = museum_refs + refs
    write_jsonl(manifests / COLLECTION.name, all_refs)
    write_jsonl(manifests / LEDGER.name, museum_ledger + ledger)
    check = violations(all_refs)
    report = {
        "seed": seed,
        "museum": len(museum_refs),
        "modern": len(refs),
        "total": len(all_refs),
        "by_stratum_modern": dict(sorted(Counter(r["stratum"] for r in refs).items())),
        "by_stratum_total": dict(sorted(Counter(r["stratum"] for r in all_refs).items())),
        "by_selector": dict(sorted(Counter(c["institution"]["selector"] for c in accepted).items())),
        "licenses": dict(sorted(Counter(r["license"] for r in ledger).items())),
        "decades": dict(sorted(Counter(f"{(r['date_start'] // 10) * 10}s" for r in refs).items())),
        "date_basis": dict(sorted(Counter(c["institution"].get("date_basis") for c in accepted).items())),
        "shortfall": shortfall,
        "pending": len(pending),
        "skipped": dict(sorted(skipped.items())),
        "rejected_by_selector": {k: dict(sorted(v.items())) for k, v in sorted(reasons.items())},
        "duplicates_dropped": duplicates,
        "download_failures": failures,
        "review": {"excluded": len(excluded), "approved": len(review["approved"])},
        "checks": {k: v for k, v in check.items() if k != "duplicate_pairs"}
        | {"duplicate_pairs": len(check["duplicate_pairs"])},
        "queries": log,
    }
    (manifests / REPORT.name).write_text(
        json.dumps(report, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8"
    )
    report["requests_sent"] = client.requests_sent - downloaded_before
    return report


# ---- 검수 묶음 그림 ----------------------------------------------------------------
def review_sheets(
    out_dir: Path = REVIEW_DIR,
    *,
    manifests: Path = MANIFESTS,
    review_file: Path = REVIEW_FILE,
    images_dir: Path = IMAGES_DIR,
    only_new: bool = True,
    per_sheet: int = 20,
    lane: str = "modern",
) -> list[Path]:
    """현대 참조를 갈래별 번호 붙은 묶음 그림(5×4)으로 그린다. 검수에서 이미 본 것(approved)은 뺀다.

    lane="style"이면 양식 보강 이미지(pipeline.style_lane)를 양식별로 묶어 그리고 styles_review.yaml을 본다.
    lane="ui"이면 화면 참조(pipeline.ui_lane)를 디자인 시스템별, WebSight로 묶고 ui_review.yaml을 본다.
    """
    from PIL import ImageDraw

    rows = read_jsonl(manifests / COLLECTION.name)
    if lane == "ui":
        from pipeline import ui_lane

        review = ui_lane.load_review(ui_lane.REVIEW_FILE if review_file == REVIEW_FILE else review_file)
        refs = [r for r in rows if ui_lane.is_ui_row(r)]

        def group(r: dict[str, Any]) -> str:
            return "ui_" + str(r["institution"].get("system") or "websight")
    elif lane == "style":
        from pipeline import style_lane
        from pipeline.styles import slug

        review = style_lane.load_review(style_lane.REVIEW_FILE if review_file == REVIEW_FILE else review_file)
        refs = [r for r in rows if style_lane.is_style_row(r)]

        def group(r: dict[str, Any]) -> str:
            return "style_" + slug(r["institution"]["style_target"])
    else:
        review = load_review(review_file)
        refs = [r for r in rows if r["source"] not in MUSEUM_SOURCES]

        def group(r: dict[str, Any]) -> str:
            return str(r["stratum"])

    seen = set(review["approved"]) | set(review["excluded"])
    if only_new:
        refs = [r for r in refs if r["id"] not in seen]
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.jpg"):
        old.unlink()
    index: list[dict[str, Any]] = []
    paths: list[Path] = []
    cell_w, cell_h, pad = 300, 300, 36
    by_stratum: dict[str, list[dict[str, Any]]] = {}
    for r in sorted(refs, key=lambda r: (group(r), r["id"])):
        by_stratum.setdefault(group(r), []).append(r)
    for stratum, lst in by_stratum.items():
        for k in range(0, len(lst), per_sheet):
            chunk = lst[k : k + per_sheet]
            cols = 5
            rows = (len(chunk) + cols - 1) // cols
            sheet = Image.new("RGB", (cols * cell_w, rows * (cell_h + pad)), (255, 255, 255))
            draw = ImageDraw.Draw(sheet)
            for j, r in enumerate(chunk):
                n = k + j + 1
                with Image.open(image_path(r["id"], images_dir)) as im:
                    im = im.convert("RGB")
                    im.thumbnail((cell_w - 8, cell_h - 8))
                    x = (j % cols) * cell_w + (cell_w - im.width) // 2
                    y = (j // cols) * (cell_h + pad) + (cell_h - im.height) // 2
                    sheet.paste(im, (x, y))
                tx = (j % cols) * cell_w + 4
                ty = (j // cols) * (cell_h + pad) + cell_h + 2
                label = f"{n}. {r['date_start']} {r['rights']['license']} {r['title'][:28]}"
                if lane == "ui":
                    label = f"{n}. {r['id'].split(':', 1)[1][:22]} {r['title'][:24]}"
                draw.text((tx, ty), label, fill=(0, 0, 0))
                sub = f"{r['creator'][:44]}" if lane != "style" else f"{r['stratum']} · {r['creator'][:34]}"
                draw.text((tx, ty + 14), sub, fill=(90, 90, 90))
                index.append({"sheet": f"{stratum}_{k // per_sheet + 1}", "n": n, "id": r["id"], "title": r["title"]})
            p = out_dir / f"{stratum}_{k // per_sheet + 1}.jpg"
            sheet.save(p, quality=85)
            paths.append(p)
    (out_dir / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return paths
