"""수집 (python -m pipeline collect --target 1000, 구현 명세 W2).

1. strata.yaml의 선택자마다 출처 API에 질의해 후보를 모은다. 페이지 위치는 고정 씨앗으로 고른다.
2. 레코드에서 공개 조건을 다시 확인하고, 누드 주제, 제외 목록, 크기와 비율로 거른다.
3. 갈래마다 씨앗으로 섞은 뒤 갈래를 번갈아 한 줄로 세운다.
4. 그 순서대로 상한(갈래 20%, 작가 5장, 세기 35%)을 보고, 이미지를 받아 sha256과 pHash로 중복을 거른다.
5. 고른 참조를 data/manifests/collection.jsonl, 장부를 ledger.jsonl, 경과를 collect_report.json에 쓴다.

API 응답과 이미지는 data/raw/, data/images/에 남으므로 다시 실행하면 내려받기 없이 같은 장부가 나온다.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import random
from collections import Counter
from pathlib import Path
from typing import Any

import yaml
from PIL import Image

from engine.release import image_key
from engine.types import STRATA
from pipeline.dedup import Selector, phash, violations
from pipeline.http import HttpFailure, OfflineMiss, PoliteClient
from pipeline.kb import load_kb
from pipeline.ledger import COLLECTION, LEDGER, MANIFESTS, ledger_row, write_jsonl
from pipeline.sources import aic, cleveland

ROOT = Path(__file__).resolve().parent.parent
STRATA_FILE = Path(__file__).resolve().parent / "sources" / "strata.yaml"
SOURCE_TYPES = MANIFESTS / "source_types.json"
REPORT = MANIFESTS / "collect_report.json"
IMAGES_DIR = ROOT / "data" / "images"
SEED = 20261209
DEFAULT_PAGES = 4
MIN_SHORT_SIDE = 600
MAX_ASPECT = 2.2


# ---- 갈래 표 ----------------------------------------------------------------
def load_strata(path: Path = STRATA_FILE) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def probe_source_types(client: PoliteClient, out: Path = SOURCE_TYPES) -> dict[str, Any]:
    data = {
        "fetched_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "aic": {"artwork_types": aic.probe_types(client)},
        "cleveland": {"types": cleveland.probe_types(client)},
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return data


def validate_strata(strata: dict[str, Any], types: dict[str, Any]) -> list[str]:
    """strata.yaml의 유형 값이 API의 실제 목록에 모두 있는지 본다."""
    errors: list[str] = []
    aic_titles = {t["title"] for t in types["aic"]["artwork_types"]}
    cma_titles = {t["title"] for t in types["cleveland"]["types"]}
    known = set(STRATA)
    for name, spec in (strata.get("strata") or {}).items():
        if name not in known:
            errors.append(f"알 수 없는 갈래 {name}")
        for sel in spec.get("aic") or []:
            for t in sel.get("artwork_type_title") or []:
                if t not in aic_titles:
                    errors.append(f"{name}: 시카고 유형 '{t}'이 실제 목록에 없습니다")
        for sel in spec.get("cleveland") or []:
            for t in sel.get("type") or []:
                if t not in cma_titles:
                    errors.append(f"{name}: 클리블랜드 유형 '{t}'이 실제 목록에 없습니다")
    for p in strata.get("priority") or []:
        if p not in (strata.get("strata") or {}):
            errors.append(f"priority의 {p}가 strata에 없습니다")
    return errors


def _pick_pages(total: int, window: int | None, page: int, want: int, rng: random.Random) -> list[int]:
    limit = min(total, window) if window else total
    n_pages = math.ceil(limit / page)
    if n_pages <= 0:
        return []
    k = min(want, n_pages)
    return sorted(i * page for i in rng.sample(range(n_pages), k))


# ---- 후보 모으기 --------------------------------------------------------------
def gather(
    client: PoliteClient, strata: dict[str, Any], types: dict[str, Any], pages: int, seed: int
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """(후보 목록, 질의 기록, 오류). 한 레코드가 여러 갈래에 걸리면 priority 앞의 갈래로 정한다."""
    aic_ids = {t["title"]: t["id"] for t in types["aic"]["artwork_types"]}
    priority = list(strata.get("priority") or STRATA)
    found: dict[str, dict[str, Any]] = {}
    matched: dict[str, set[str]] = {}
    log: list[dict[str, Any]] = []
    errors: list[str] = []

    def add(c: dict[str, Any] | None, stratum: str) -> None:
        if c is None:
            return
        found.setdefault(c["id"], c)
        matched.setdefault(c["id"], set()).add(stratum)

    for stratum, spec in sorted((strata.get("strata") or {}).items()):
        for si, sel in enumerate(spec.get("aic") or []):
            q = aic.build_query(sel, aic_ids)
            total = aic.count(client, q)
            rng = random.Random(f"{seed}:aic:{stratum}:{si}")
            offsets = _pick_pages(total, aic.MAX_WINDOW, aic.PAGE, pages, rng)
            got = 0
            for off in offsets:
                recs, fetched_at = aic.fetch_page(client, q, off)
                for rec in recs:
                    c = aic.to_candidate(rec, stratum, fetched_at)
                    add(c, stratum)
                    got += c is not None
            log.append(
                {
                    "source": "aic",
                    "stratum": stratum,
                    "selector": sel,
                    "total": total,
                    "offsets": offsets,
                    "candidates": got,
                }
            )
            if total == 0:
                errors.append(f"{stratum}: 시카고 선택자 {sel}의 결과가 0건입니다")
        for sel in spec.get("cleveland") or []:
            tvals = list(sel.get("type") or [])
            per_type = max(1, math.ceil(pages / max(1, len(tvals))))
            for t in tvals:
                total = cleveland.count(client, t)
                rng = random.Random(f"{seed}:cleveland:{stratum}:{t}")
                offsets = _pick_pages(total, None, cleveland.PAGE, per_type, rng)
                got = 0
                for off in offsets:
                    recs, fetched_at = cleveland.fetch_page(client, t, off)
                    for rec in recs:
                        c = cleveland.to_candidate(rec, stratum, fetched_at)
                        add(c, stratum)
                        got += c is not None
                log.append(
                    {
                        "source": "cleveland",
                        "stratum": stratum,
                        "type": t,
                        "total": total,
                        "offsets": offsets,
                        "candidates": got,
                    }
                )
                if total == 0:
                    errors.append(f"{stratum}: 클리블랜드 유형 '{t}'의 결과가 0건입니다")

    rank = {s: i for i, s in enumerate(priority)}
    out = []
    for cid in sorted(found):
        c = dict(found[cid])
        c["stratum"] = min(matched[cid], key=lambda s: rank.get(s, len(rank)))
        out.append(c)
    return out, log, errors


# ---- 거르기 ------------------------------------------------------------------
def metadata_reason(c: dict[str, Any], excluded: set[str]) -> str | None:
    if c["id"] in excluded:
        return "exclusions.yaml"
    if (
        any("nude" in s.casefold() for s in c.get("subjects") or [])
        or "nude" in (c.get("title") or "").casefold()
    ):
        return "nude_subject"
    w, h = c.get("orig_width"), c.get("orig_height")
    if w and h:
        return size_reason(int(w), int(h))
    return None


def size_reason(w: int, h: int) -> str | None:
    if min(w, h) < MIN_SHORT_SIDE:
        return "short_side_lt_600"
    if max(w, h) / max(1, min(w, h)) > MAX_ASPECT:
        return "aspect_gt_2.2"
    return None


def order_candidates(cands: list[dict[str, Any]], seed: int) -> list[dict[str, Any]]:
    from pipeline.dedup import interleave

    groups: dict[str, list[dict[str, Any]]] = {}
    for c in sorted(cands, key=lambda c: c["id"]):
        groups.setdefault(c["stratum"], []).append(c)
    for s, lst in groups.items():
        random.Random(f"{seed}:order:{s}").shuffle(lst)
    return interleave(groups, STRATA)


def image_path(reference_id: str, images_dir: Path = IMAGES_DIR) -> Path:
    return images_dir / f"{image_key(reference_id)}.jpg"


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def reference_record(c: dict[str, Any]) -> dict[str, Any]:
    """명세 4장의 참조 필드(row, concepts 제외)와 기관 정보."""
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
            "storable": True,
            "displayable": True,
            "ai_analyzable": True,
            "evidence_url": c["evidence_url"],
            "checked_at": c["checked_at"],
        },
        "institution_terms": c["institution_terms"],
        "institution": c.get("institution") or {},
    }


# ---- 본체 --------------------------------------------------------------------
def collect(
    client: PoliteClient,
    target: int = 1000,
    *,
    pages: int = DEFAULT_PAGES,
    seed: int = SEED,
    strata_file: Path = STRATA_FILE,
    types_file: Path = SOURCE_TYPES,
    images_dir: Path = IMAGES_DIR,
    manifests: Path = MANIFESTS,
    excluded: set[str] | None = None,
) -> dict[str, Any]:
    strata = load_strata(strata_file)
    if not types_file.exists():
        raise SystemExit(f"{types_file}가 없습니다. 먼저 python -m pipeline source-types를 실행하세요")
    types = json.loads(types_file.read_text(encoding="utf-8"))
    errors = validate_strata(strata, types)
    if errors:
        raise SystemExit("strata.yaml을 실제 유형 목록에 맞게 고치세요:\n" + "\n".join(errors))
    if excluded is None:
        excluded = {e["id"] for e in load_kb().exclusions}

    cands, log, gerrs = gather(client, strata, types, pages, seed)
    if gerrs:
        raise SystemExit("결과가 0건인 선택자가 있습니다:\n" + "\n".join(gerrs))

    filtered: Counter[str] = Counter()
    kept = []
    for c in cands:
        r = metadata_reason(c, excluded)
        if r:
            filtered[r] += 1
        else:
            kept.append(c)
    ordered = order_candidates(kept, seed)

    sel = Selector(target)
    failures: list[dict[str, Any]] = []
    downloaded = 0
    for c in ordered:
        if sel.full:
            break
        blocked = sel.blocked_by_caps(c)
        if blocked:
            sel.sel.skipped_caps[blocked] += 1
            continue
        path = image_path(c["id"], images_dir)
        try:
            downloaded += client.download(c["image_url"], path)
        except (HttpFailure, OfflineMiss) as e:
            failures.append({"id": c["id"], "url": c["image_url"], "error": str(e)[:200]})
            continue
        data = path.read_bytes()
        try:
            with Image.open(path) as im:
                im.load()
                w, h = im.size
                ph = phash(im)
        except Exception as e:  # 깨진 파일
            failures.append({"id": c["id"], "url": c["image_url"], "error": f"decode: {e}"[:200]})
            continue
        if not (c.get("orig_width") and c.get("orig_height")):
            r = size_reason(w, h)
            if r:
                filtered[r] += 1
                continue
        c = dict(c)
        c["image"] = {"sha256": sha256_bytes(data), "phash": ph, "width": w, "height": h}
        dup = sel.duplicate_of(c)
        if dup:
            sel.sel.duplicates.append((c["id"], dup[0], dup[1]))
            continue
        sel.accept(c)
    result = sel.finish()

    refs = [reference_record(c) for c in result.accepted]
    ledger = [ledger_row(c) for c in result.accepted]
    write_jsonl(manifests / COLLECTION.name, refs)
    write_jsonl(manifests / LEDGER.name, ledger)
    check = violations(refs)
    report = {
        "target": target,
        "seed": seed,
        "pages": pages,
        "strata_status": strata.get("status"),
        "candidates": len(cands),
        "filtered": dict(sorted(filtered.items())),
        "accepted": len(refs),
        "by_stratum": dict(sorted(Counter(r["stratum"] for r in refs).items())),
        "by_source": dict(sorted(Counter(r["source"] for r in refs).items())),
        "licenses": dict(Counter(r["license"] for r in ledger)),
        "duplicates_dropped": [list(d) for d in result.duplicates],
        "skipped_by_caps": dict(result.skipped_caps),
        "trimmed_after_caps": result.trimmed,
        "download_failures": failures,
        "checks": {k: v for k, v in check.items() if k != "duplicate_pairs"}
        | {"duplicate_pairs": len(check["duplicate_pairs"])},
        "queries": log,
    }
    (manifests / REPORT.name).write_text(
        json.dumps(report, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8"
    )
    report["downloaded_now"] = downloaded
    report["requests_sent"] = client.requests_sent
    return report


# ---- 이미지 되살리기 ------------------------------------------------------------
def restore_images(
    client: PoliteClient, rows: list[dict[str, Any]], images_dir: Path = IMAGES_DIR
) -> dict[str, Any]:
    """장부의 image_url로 이미지를 다시 받아 sha256이 장부와 같은지 본다.

    새 컨테이너에는 data/images/가 없으므로, 수집을 다시 돌리지 않고 장부에 적힌 그 파일을 되살린다.
    sha256이 다르면 파일을 지우고 목록에 남긴다(기관이 파일을 바꾼 경우).
    """
    downloaded = 0
    mismatched: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    for row in sorted(rows, key=lambda r: r["id"]):
        path = image_path(row["id"], images_dir)
        if row["image_url"].startswith("render:") and not path.exists():
            # 화면 참조(KB 0.4.0)는 내려받을 원본이 없다. capture-ui, collect-ui로 다시 그린다
            failures.append({"id": row["id"], "error": "화면 참조: capture-ui로 다시 그려야 함"})
            continue
        try:
            downloaded += client.download(row["image_url"], path)
        except (HttpFailure, OfflineMiss) as e:
            failures.append({"id": row["id"], "error": str(e)[:200]})
            continue
        got = sha256_bytes(path.read_bytes())
        if got != row["sha256"]:
            mismatched.append({"id": row["id"], "expected": row["sha256"], "got": got})
            path.unlink()
    return {
        "rows": len(rows),
        "downloaded_now": downloaded,
        "mismatched": mismatched,
        "failures": failures,
        "requests_sent": client.requests_sent,
    }
