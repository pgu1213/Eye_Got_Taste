"""양식 기준 미술관 이미지 보강 (python -m pipeline collect-styles, KB 0.3.0).

0.1.0 표본은 기관 유형으로 층화해서 뽑아 양식 용어가 고르게 붙지 않았다. 그래서 reviewed 양식이
명세 W4 목표 10개 중 3개뿐이었다. 이 명령은 시카고 미술관(AIC)의 양식 용어(style_titles)로 직접 찾아
양식마다 참조가 want장(기본 12장) 이상 되도록 공개 도메인 이미지를 더한다.

1. pipeline/sources/styles_target.yaml의 양식 용어마다 공개 도메인이면서 이미지가 있는 작품을
   고정 씨앗 순서(aic.SHUFFLE_SEED)로 한 쪽(100건) 받는다. 용어는 AAT 양식과 시대 분면에 정확히
   하나로 맞는 것만 골라 두었다(pipeline styles가 같은 규칙으로 reviewed를 정한다).
2. 기관 유형을 strata.yaml의 갈래로 바꾸고(갈래에 없는 유형은 뺀다), 누드와 크기 규칙과
   kb/exclusions.yaml, 검수 파일(styles_review.yaml)의 제외를 적용한다.
3. 이미 수집 목록에 있는 참조(미술관, 현대, 앞 양식에서 고른 것)가 그 용어를 몇 장 갖는지 세고,
   모자란 만큼만 고른다. 한 양식 안에서 작가는 per_creator장까지.
4. 기존 행을 먼저 넣은 선택기로 작가 5장, 갈래 20%, 세기 35% 상한과 pHash 중복을 전체 기준으로 지킨다.
5. collection.jsonl과 ledger.jsonl에 양식 행을 더해 다시 쓴다. 양식 행은 institution.lane이 "style"이라
   다시 실행하면 그 행을 지우고 처음부터 같은 순서로 고른다(저장된 응답으로 같은 결과).

실행 순서는 collect → collect-modern → collect-styles이다.
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import yaml
from PIL import Image

from engine.types import STRATA
from pipeline.collect import (
    IMAGES_DIR,
    STRATA_FILE,
    image_path,
    load_strata,
    metadata_reason,
    reference_record,
    sha256_bytes,
    size_reason,
)
from pipeline.dedup import Selector, phash, violations
from pipeline.http import HttpFailure, OfflineMiss, PoliteClient
from pipeline.ledger import COLLECTION, LEDGER, MANIFESTS, ledger_row, read_jsonl, write_jsonl
from pipeline.sources import aic

TARGETS_FILE = Path(__file__).resolve().parent / "sources" / "styles_target.yaml"
REVIEW_FILE = Path(__file__).resolve().parent / "sources" / "styles_review.yaml"
REPORT = MANIFESTS / "collect_styles_report.json"
LANE = "style"
DEFAULT_WANT = 12
DEFAULT_PER_CREATOR = 2


def load_targets(path: Path = TARGETS_FILE) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def load_review(path: Path = REVIEW_FILE) -> dict[str, Any]:
    if not path.exists():
        return {"excluded": {}, "approved": []}
    d = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {"excluded": dict(d.get("excluded") or {}), "approved": list(d.get("approved") or [])}


def is_style_row(r: dict[str, Any]) -> bool:
    return (r.get("institution") or {}).get("lane") == LANE


def style_query(term: str) -> dict[str, Any]:
    return {
        "bool": {
            "filter": [
                {"term": {"is_public_domain": True}},
                {"exists": {"field": "image_id"}},
                {"term": {"style_titles.keyword": term}},
            ]
        }
    }


def stratum_for(rec: dict[str, Any], strata: dict[str, Any]) -> str | None:
    """기관 유형과 분류 용어로 갈래를 정한다(strata.yaml의 시카고 선택자, priority 순서)."""
    t = rec.get("artwork_type_title")
    cls = [x.casefold() for x in rec.get("classification_titles") or []]

    def has(term: str) -> bool:
        return any(term.casefold() in x for x in cls)

    specs = strata.get("strata") or {}
    for s in list(strata.get("priority") or STRATA):
        for sel in (specs.get(s) or {}).get("aic") or []:
            if t not in sel["artwork_type_title"]:
                continue
            anyof = sel.get("classification_any") or []
            if anyof and not any(has(x) for x in anyof):
                continue
            if any(has(x) for x in sel.get("classification_none") or []):
                continue
            return s
    return None


_MAKER_PREFIX = re.compile(
    r"^(marked by|attributed to|workshop of|follower of|circle of|school of|after|designed by|"
    r"manufactured by|made by|design in the style of|in the style of|probably|possibly)\s+",
    re.IGNORECASE,
)


def maker_key(creator: str | None) -> str:
    """양식 안 작가 상한에 쓰는 열쇠. 'Marked by X', 'X (French, ...)', 'X,'를 같은 사람으로 본다."""
    name = (creator or "").strip()
    prev = None
    while prev != name:
        prev = name
        name = _MAKER_PREFIX.sub("", name).strip()
    name = name.split("(", 1)[0].strip(" ,;.")
    return name.casefold()


def term_count(rows: list[dict[str, Any]], term: str) -> int:
    key = term.strip().casefold()
    return sum(
        1 for r in rows if any(t.strip().casefold() == key for t in (r.get("institution_terms") or {}).get("style") or [])
    )


def fetch(client: PoliteClient, c: dict[str, Any], images_dir: Path) -> dict[str, Any]:
    path = image_path(c["id"], images_dir)
    client.download(c["image_url"], path)
    data = path.read_bytes()
    with Image.open(path) as im:
        im.load()
        w, h = im.size
        ph = phash(im)
    return {"sha256": sha256_bytes(data), "phash": ph, "width": w, "height": h}


def collect_styles(
    client: PoliteClient,
    *,
    targets_file: Path = TARGETS_FILE,
    review_file: Path = REVIEW_FILE,
    strata_file: Path = STRATA_FILE,
    images_dir: Path = IMAGES_DIR,
    manifests: Path = MANIFESTS,
    excluded_kb: set[str] | None = None,
) -> dict[str, Any]:
    spec = load_targets(targets_file)
    review = load_review(review_file)
    strata = load_strata(strata_file)
    if excluded_kb is None:
        from pipeline.kb import load_kb

        excluded_kb = {e["id"] for e in load_kb().exclusions}

    all_rows = read_jsonl(manifests / COLLECTION.name)
    old_style_ids = {r["id"] for r in all_rows if is_style_row(r)}
    base_rows = [r for r in all_rows if r["id"] not in old_style_ids]
    base_ledger = [r for r in read_jsonl(manifests / LEDGER.name) if r["id"] not in old_style_ids]
    base_ids = {r["id"] for r in base_rows}

    styles = spec.get("styles") or []
    total_target = len(base_rows) + sum(int(s.get("want", DEFAULT_WANT)) for s in styles)
    sel = Selector(total_target)
    for r in base_rows:  # 기존 행을 먼저 넣어 상한과 중복의 기준으로 삼는다
        sel.accept(r)

    current = list(base_rows)
    accepted: list[dict[str, Any]] = []
    per_style: dict[str, dict[str, Any]] = {}
    queries: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    duplicates: list[list[Any]] = []
    for s in styles:
        term = s["term"]
        want = int(s.get("want", DEFAULT_WANT))
        per_creator = int(s.get("per_creator", DEFAULT_PER_CREATOR))
        had = term_count(current, term)
        need = max(0, want - had)
        q = style_query(term)
        total = aic.count(client, q)
        recs: list[tuple[dict[str, Any], str]] = []
        for off in range(0, min(total, int(s.get("pages", 1)) * aic.PAGE, aic.MAX_WINDOW), aic.PAGE):
            page, fetched_at = aic.fetch_page(client, q, off)
            recs += [(r, fetched_at) for r in page]
        queries.append({"term": term, "total": total, "records": len(recs)})
        why: Counter[str] = Counter()
        by_creator: Counter[str] = Counter()
        series_used: set[str] = set()  # 연작(예: 원숭이 악단 인형)은 제목의 공통 말로 묶어 한 점만
        got = 0
        for rec, fetched_at in recs:
            if got >= need:
                break
            stratum = stratum_for(rec, strata)
            if stratum is None:
                why["type_not_in_strata"] += 1
                continue
            c = aic.to_candidate(rec, stratum, fetched_at)
            if c is None:
                why["not_public_domain"] += 1
                continue
            if c["id"] in base_ids or any(a["id"] == c["id"] for a in accepted):
                why["already_in_collection"] += 1
                continue
            if c["id"] in review["excluded"]:
                why["review_excluded"] += 1
                continue
            r = metadata_reason(c, excluded_kb)
            if r:
                why[r] += 1
                continue
            ck = maker_key(c["creator"])
            if ck and by_creator[ck] >= per_creator:
                why["style_creator_cap"] += 1
                continue
            series = next((x for x in s.get("one_per_series") or [] if x.casefold() in c["title"].casefold()), None)
            if series and series in series_used:
                why["same_series"] += 1
                continue
            blocked = sel.blocked_by_caps(c)
            if blocked:
                why[f"cap_{blocked}"] += 1
                continue
            try:
                img = fetch(client, c, images_dir)
            except (HttpFailure, OfflineMiss, OSError) as e:
                failures.append({"id": c["id"], "url": c["image_url"], "error": str(e)[:200]})
                print(f"  실패 {c['id']} {str(e)[:120]}", file=sys.stderr, flush=True)
                continue
            if not (c.get("orig_width") and c.get("orig_height")):
                sr = size_reason(img["width"], img["height"])
                if sr:
                    why[sr] += 1
                    continue
            c = dict(c)
            c["image"] = img
            c["institution"] = dict(c.get("institution") or {}) | {"lane": LANE, "style_target": term}
            dup = sel.duplicate_of(c)
            if dup:
                duplicates.append([c["id"], dup[0], dup[1]])
                why["duplicate"] += 1
                continue
            sel.accept(c)
            accepted.append(c)
            current.append(reference_record(c))
            by_creator[ck] += 1
            if series:
                series_used.add(series)
            got += 1
            print(f"  {term}: {got}/{need} {c['id']} {c['stratum']}", file=sys.stderr, flush=True)
        per_style[term] = {
            "had": had,
            "need": need,
            "added": got,
            "now": term_count(current, term),
            "short": max(0, need - got),
            "skipped": dict(sorted(why.items())),
        }

    style_refs = [reference_record(c) for c in accepted]
    refs = base_rows + style_refs
    ledger = base_ledger + [ledger_row(c) for c in accepted]
    write_jsonl(manifests / COLLECTION.name, refs)
    write_jsonl(manifests / LEDGER.name, ledger)
    check = violations(refs)
    report = {
        "targets": [s["term"] for s in styles],
        "base_rows": len(base_rows),
        "added": len(style_refs),
        "total": len(refs),
        "per_style": per_style,
        "by_stratum_added": dict(sorted(Counter(r["stratum"] for r in style_refs).items())),
        "by_stratum_total": dict(sorted(Counter(r["stratum"] for r in refs).items())),
        "duplicates_dropped": duplicates,
        "download_failures": failures,
        "queries": queries,
        "review": {"excluded": len(review["excluded"]), "approved": len(review["approved"])},
        "checks": {k: v for k, v in check.items() if k != "duplicate_pairs"}
        | {"duplicate_pairs": len(check["duplicate_pairs"])},
    }
    (manifests / REPORT.name).write_text(
        json.dumps(report, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8"
    )
    report["requests_sent"] = client.requests_sent
    return report
