"""웹과 앱 화면 참조 (python -m pipeline capture-ui, collect-ui; KB 0.4.0).

첫 전이 분야가 웹과 앱인데 참조 세트에 화면이 없었다. 라이선스 조사(2026-12-09) 결론대로 두 갈래만 쓴다.

1. 디자인 시스템 캡처 (source: design_system)
   USWDS(CC0), GOV.UK Frontend(MIT), Carbon(Apache-2.0), Material Web(Apache-2.0)의 npm 패키지로
   가상 서비스 화면을 pipeline/ui_capture/pages/에 짜고, 헤드리스 Chromium으로 네트워크를 막은 채 찍는다.
   로고와 전용 글꼴(GDS Transport 등)은 쓰지 않는다. 제작자는 디자인 시스템 단위라 작가 상한 5장이 걸린다.
2. WebSight v0.1 (source: websight, CC BY 4.0)
   합성 웹 페이지 HTML을 범위 요청으로 일부만 받아(pipeline.sources.websight) 같은 방식으로 1280×800에 그린다.
   네트워크 자원을 부르거나 거의 빈 화면은 뺀다. 남은 후보를 그림 특징의 k-center 순서로 줄 세워
   서로 가장 다른 것부터 take개 고른다. 합성물이라 사람 작가가 없으므로 creator는 비운다.

두 갈래 모두 갈래(stratum) "interface"로 들어간다. 기존 행(미술관, 현대, 양식)은 그대로 두고 이 갈래의 행만
다시 쓴다. 실행 순서: collect → collect-modern → collect-styles → capture-ui → collect-ui.
검수에서 뺀 화면은 pipeline/sources/ui_review.yaml에 적는다. 뺀 자리는 같은 묶음의 다음 후보로 채운다.
"""

from __future__ import annotations

import colorsys
import datetime as dt
import html as htmllib
import io
import json
import re
import subprocess
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
import yaml
from PIL import Image

from pipeline.collect import IMAGES_DIR, image_path, sha256_bytes, size_reason
from pipeline.dedup import Selector, phash, violations
from pipeline.http import PoliteClient
from pipeline.ledger import COLLECTION, LEDGER, MANIFESTS, ledger_row, read_jsonl, write_jsonl
from pipeline.licenses import license_url
from pipeline.modern import JPEG_QUALITY, normalize_image, reference_record
from pipeline.sources import npm, websight

ROOT = Path(__file__).resolve().parent.parent
CAPTURE_DIR = ROOT / "pipeline" / "ui_capture"
CONFIG_FILE = Path(__file__).resolve().parent / "sources" / "ui.yaml"
REVIEW_FILE = Path(__file__).resolve().parent / "sources" / "ui_review.yaml"
SHOTS = ROOT / "data" / "raw" / "ui_shots"
WS_DIR = websight.RAW
REPORT = MANIFESTS / "collect_ui_report.json"
CANDIDATES = ROOT / "data" / "review" / "ui_candidates.jsonl"
UI_SOURCES = {npm.SOURCE, websight.SOURCE}
LOG_NAME = "capture_log.jsonl"
BLANK_SHARE = 0.93  # 64×40으로 줄여 색 16단계로 묶었을 때 한 색이 이 비율을 넘으면 빈 화면
BLANK_LUM_STD = 6.0
COLOR_BLOCK_SHARE = 0.20  # 채도 0.85 이상 원색 면적이 이보다 크면 자리표시 색 상자 페이지(WebSight v0.1에 흔함)
SPARSE_EDGES = 0.006  # 320×200 회색조에서 가로 밝기 차 40 이상인 점 비율. 이보다 작으면 내용이 거의 없는 뼈대 화면
WEBSIGHT_ATTRIBUTION = "WebSight v0.1 (HuggingFaceM4), CC BY 4.0, rendered by Eye Got Taste"


def load_config(path: Path = CONFIG_FILE) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def load_review(path: Path = REVIEW_FILE) -> dict[str, Any]:
    if not path.exists():
        return {"excluded": {}, "approved": []}
    d = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {"excluded": dict(d.get("excluded") or {}), "approved": list(d.get("approved") or [])}


def is_ui_row(r: dict[str, Any]) -> bool:
    return r.get("source") in UI_SOURCES


def _now() -> str:
    return dt.datetime.now(dt.UTC).isoformat(timespec="seconds")


# ---- 캡처 -------------------------------------------------------------------------
def _node(*args: str) -> None:
    subprocess.run(["node", *args], cwd=CAPTURE_DIR, check=True)


def read_log(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    return {d["id"]: d for d in (json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip())}


_ASSET = re.compile(r"<img\b|<image\b|<video\b|<iframe\b|url\(\s*['\"]?(?!data:|#)[^)'\"\s]+", re.I)


def missing_asset(html: str) -> bool:
    """이미지나 외부 파일을 부르는 페이지. WebSight v0.1은 logo.png 같은 없는 파일을 가리켜 깨진 그림이 나온다."""
    return bool(_ASSET.search(html))


_SCRIPT = re.compile(r"<script\b.*?(</script\s*>|$)", re.I | re.S)


def strip_scripts(html: str) -> str:
    """WebSight HTML의 script 요소를 뺀다(화면만 그리면 되고, 남의 데이터의 스크립트는 돌리지 않는다)."""
    return _SCRIPT.sub("", html)


def websight_screens(rows: list[dict[str, Any]], spec: dict[str, Any], html_dir: Path) -> dict[str, Any]:
    """WebSight 행의 HTML을 script를 뺀 파일로 쓰고 capture.mjs가 읽을 목록을 만든다."""
    html_dir.mkdir(parents=True, exist_ok=True)
    w, h = spec["viewport"]
    screens = []
    for r in rows:
        key = r["id"].split(":", 1)[1]
        p = html_dir / f"{key}.html"
        p.write_text(strip_scripts(r["html"]), encoding="utf-8")
        screens.append({"id": key, "system": "websight", "file": str(p.resolve()), "viewport": [w, h], "wait": 150})
    return {"screens": screens}


def capture(client: PoliteClient, *, spec: dict[str, Any] | None = None, websight_too: bool = True) -> dict[str, Any]:
    """디자인 시스템 화면과 WebSight 표본을 PNG로 찍는다(data/raw/ui_shots, data/raw/websight/shots)."""
    spec = spec or load_config()
    if not (CAPTURE_DIR / "node_modules").exists():
        raise SystemExit("pipeline/ui_capture에서 npm ci를 먼저 실행하세요 (패키지 버전은 package-lock.json에 고정)")
    _node("build.mjs")
    SHOTS.mkdir(parents=True, exist_ok=True)
    (SHOTS / LOG_NAME).unlink(missing_ok=True)
    _node("capture.mjs", str(SHOTS))
    out: dict[str, Any] = {"design_system": sum(1 for d in read_log(SHOTS / LOG_NAME).values() if d["ok"])}
    if websight_too:
        ws = spec["websight"]
        rows = websight.sample_rows(client, ws, seed=int(spec["seed"]))
        listing = WS_DIR / "screens.json"
        listing.write_text(json.dumps(websight_screens(rows, ws, WS_DIR / "html"), indent=1), encoding="utf-8")
        shots = WS_DIR / "shots"
        shots.mkdir(parents=True, exist_ok=True)
        (shots / LOG_NAME).unlink(missing_ok=True)
        _node("capture.mjs", str(shots), "--screens", str(listing))
        out["websight"] = sum(1 for d in read_log(shots / LOG_NAME).values() if d["ok"])
    return out


# ---- 화면 특징 ------------------------------------------------------------------------
def screen_stats(png: Path) -> dict[str, Any]:
    """빈 화면 판정 값과 다양성 고르기에 쓰는 특징(24×15 축소 RGB + 색상 분포)."""
    with Image.open(png) as im:
        rgb = im.convert("RGB")
    small = np.asarray(rgb.resize((64, 40), Image.Resampling.BILINEAR), dtype=np.int32)
    q = (small // 16).reshape(-1, 3)
    _, counts = np.unique(q, axis=0, return_counts=True)
    lum = small @ np.array([0.299, 0.587, 0.114])
    a = np.asarray(rgb.resize((128, 80), Image.Resampling.BILINEAR), dtype=np.float32) / 255.0
    mx, mn = a.max(2), a.min(2)
    sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1e-6), 0)
    gray = np.asarray(rgb.convert("L").resize((320, 200), Image.Resampling.BILINEAR), dtype=np.float32)
    tiny = np.asarray(rgb.resize((24, 15), Image.Resampling.BILINEAR), dtype=np.float32).ravel() / 255.0
    hues = np.zeros(12, dtype=np.float32)
    for r, g, b in small.reshape(-1, 3)[::4] / 255.0:
        hh, ll, ss = colorsys.rgb_to_hls(r, g, b)
        if ss > 0.25 and 0.15 < ll < 0.85:
            hues[int(hh * 12) % 12] += 1
    hues = hues / max(1.0, hues.sum()) * 4.0
    return {
        "dominant": float(counts.max() / len(q)),
        "lum_std": float(lum.std()),
        "color_blocks": float(((sat > 0.85) & (mx > 0.55)).mean()),
        "edges": float((np.abs(np.diff(gray, axis=1)) > 40).mean()),
        "feat": np.concatenate([tiny, hues]),
    }


def kcenter_order(cands: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """평균에 가장 가까운 것에서 시작해, 이미 고른 것들과 가장 먼 것을 차례로 붙인다(같은 입력이면 같은 순서)."""
    if not cands:
        return []
    cands = sorted(cands, key=lambda c: c["id"])
    x = np.stack([c["_feat"] for c in cands])
    start = int(np.argmin(((x - x.mean(0)) ** 2).sum(1)))
    order = [start]
    dist = ((x - x[start]) ** 2).sum(1)
    while len(order) < len(cands):
        nxt = int(np.argmax(dist))
        order.append(nxt)
        dist = np.minimum(dist, ((x - x[nxt]) ** 2).sum(1))
    return [cands[i] for i in order]


_TAG = re.compile(r"<[^>]+>")


def html_title(html: str) -> str:
    for pat in (r"<title[^>]*>(.*?)</title>", r"<h1[^>]*>(.*?)</h1>", r"<h2[^>]*>(.*?)</h2>"):
        m = re.search(pat, html, re.I | re.S)
        if m:
            t = " ".join(htmllib.unescape(_TAG.sub(" ", m.group(1))).split())
            if t:
                return t[:80]
    return "Generated web page"


# ---- 후보 -------------------------------------------------------------------------
def design_candidates(spec: dict[str, Any], log: dict[str, dict[str, Any]], shots: Path = SHOTS) -> tuple[list[dict[str, Any]], Counter[str]]:
    screens = json.loads((CAPTURE_DIR / "screens.json").read_text(encoding="utf-8"))["screens"]
    out: list[dict[str, Any]] = []
    rej: Counter[str] = Counter()
    checked = _now()
    for s in screens:
        sysm = spec["systems"][s["system"]]
        ln = log.get(s["id"])
        if not ln or not ln.get("ok"):
            rej["not_captured"] += 1
            continue
        if ln.get("blocked"):
            rej["external_resource"] += 1
            continue
        w, h = s["viewport"]
        year = int(str(sysm["released"])[:4])
        lic = sysm["license"]
        out.append(
            {
                "id": f"{npm.SOURCE}:{s['id']}",
                "source": npm.SOURCE,
                "source_id": s["id"],
                "source_url": sysm["homepage"],
                "title": f"{s['title']} ({sysm['name']})",
                "creator": sysm["creator"],
                "date_start": year,
                "date_end": year,
                "stratum": spec["stratum"],
                "license": lic,
                "evidence_url": npm.evidence_url(sysm["package"], str(sysm["version"])),
                "checked_at": checked,
                "author": sysm["author"],
                "attribution": f"{sysm['name']} ({sysm['author']}), {lic}, rendered by Eye Got Taste",
                "license_url": license_url(lic),
                "image_url": f"render:pipeline/ui_capture/pages/{s['file']}@{w}x{h}",
                "institution_terms": {"classification": ["app screen" if w < 600 else "web page"], "style": [], "technique": []},
                "institution": {
                    "lane": "ui",
                    "system": s["system"],
                    "package": sysm["package"],
                    "version": str(sysm["version"]),
                    "page": f"pipeline/ui_capture/pages/{s['file']}",
                    "viewport": [w, h],
                    "dpr": s.get("dpr", 1),
                    "dark": bool(s.get("dark")) or s.get("theme") == "dark",
                    "note": sysm.get("note"),
                },
                "_png": str(shots / f"{s['id']}.png"),
                "_group": s["system"],
            }
        )
    return out, rej


def websight_candidates(
    spec: dict[str, Any], rows: list[dict[str, Any]], log: dict[str, dict[str, Any]], shots: Path
) -> tuple[list[dict[str, Any]], Counter[str]]:
    ws = spec["websight"]
    out: list[dict[str, Any]] = []
    rej: Counter[str] = Counter()
    checked = _now()
    w, h = ws["viewport"]
    year = int(ws["year"])
    for r in rows:
        key = r["id"].split(":", 1)[1]
        ln = log.get(key)
        png = shots / f"{key}.png"
        if not ln or not ln.get("ok") or not png.exists():
            rej["render_failed"] += 1
            continue
        if ln.get("blocked"):
            rej["external_resource"] += 1
            continue
        if missing_asset(r["html"]):
            rej["missing_asset"] += 1
            continue
        st = screen_stats(png)
        if st["dominant"] > BLANK_SHARE or st["lum_std"] < BLANK_LUM_STD:
            rej["mostly_blank"] += 1
            continue
        if st["color_blocks"] > COLOR_BLOCK_SHARE:
            rej["color_blocks"] += 1
            continue
        if st["edges"] < SPARSE_EDGES:
            rej["sparse"] += 1
            continue
        out.append(
            {
                "id": r["id"],
                "source": websight.SOURCE,
                "source_id": f"{r['file']}#{r['row']}",
                "source_url": ws["dataset_url"],
                "title": f"{html_title(r['html'])} (WebSight)",
                "creator": "",
                "date_start": year,
                "date_end": year,
                "stratum": spec["stratum"],
                "license": ws["license"],
                "evidence_url": websight.API,
                "checked_at": checked,
                "author": ws["author"],
                "attribution": WEBSIGHT_ATTRIBUTION,
                "license_url": license_url(ws["license"]),
                "image_url": f"render:{websight.resolve_url(r['revision'], r['file'])}#row={r['row']}@{w}x{h}",
                "institution_terms": {"classification": ["web page"], "style": [], "technique": []},
                "institution": {
                    "lane": "ui",
                    "dataset": websight.REPO,
                    "config": ws["config"],
                    "revision": r["revision"],
                    "file": r["file"],
                    "row": r["row"],
                    "generator": ws["generator"],
                    "synthetic": True,
                    "viewport": [w, h],
                },
                "_png": str(png),
                "_group": "websight",
                "_feat": st["feat"],
            }
        )
    return out, rej


def stage_image(c: dict[str, Any], images_dir: Path = IMAGES_DIR) -> dict[str, Any]:
    """PNG를 폭 960px 이하 JPEG로 data/images/에 쓰고 sha256과 pHash를 구한다."""
    data = Path(c["_png"]).read_bytes()
    out = image_path(c["id"], images_dir)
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
        w, hh = im.size
        ph = phash(im)
    return {"image": {"sha256": sha256_bytes(stored), "phash": ph, "width": w, "height": hh}, "source_sha256": sha256_bytes(data)}


def _public(c: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in c.items() if not k.startswith("_")}


# ---- 본체 ------------------------------------------------------------------------
def collect_ui(
    client: PoliteClient,
    *,
    config_file: Path = CONFIG_FILE,
    review_file: Path = REVIEW_FILE,
    images_dir: Path = IMAGES_DIR,
    manifests: Path = MANIFESTS,
) -> dict[str, Any]:
    spec = load_config(config_file)
    review = load_review(review_file)
    excluded = review["excluded"]

    base_refs = [r for r in read_jsonl(manifests / COLLECTION.name) if not is_ui_row(r)]
    base_ledger = [r for r in read_jsonl(manifests / LEDGER.name) if not is_ui_row(r)]
    if not base_refs:
        raise SystemExit("수집 목록이 없습니다. collect부터 실행하세요")

    design, rej_design = design_candidates(spec, read_log(SHOTS / LOG_NAME))
    rows = websight.sample_rows(client, spec["websight"], seed=int(spec["seed"]))
    ws_cands, rej_ws = websight_candidates(spec, rows, read_log(WS_DIR / "shots" / LOG_NAME), WS_DIR / "shots")
    ws_order = kcenter_order(ws_cands)
    write_jsonl(
        CANDIDATES,
        [_public(c) | {"_order": i, "_png": c["_png"]} for i, c in enumerate(ws_order)]
        + [_public(c) | {"_png": c["_png"]} for c in design],
    )

    groups: list[tuple[str, int, list[dict[str, Any]]]] = [
        (k, int(s["take"]), [c for c in design if c["_group"] == k]) for k, s in spec["systems"].items()
    ]
    groups.append(("websight", int(spec["websight"]["take"]), ws_order))
    sel = Selector(len(base_refs) + sum(g[1] for g in groups))
    for r in base_refs:  # 기존 행을 먼저 넣어 상한과 중복의 기준으로 삼는다
        sel.accept(r)

    accepted: list[dict[str, Any]] = []
    skipped: Counter[str] = Counter()
    duplicates: list[list[Any]] = []
    shortfall: dict[str, int] = {}
    for name, want, lst in groups:
        got = 0
        for c in lst:
            if got >= want:
                break
            if c["id"] in excluded:
                skipped["review_excluded"] += 1
                continue
            blocked = sel.blocked_by_caps(c)
            if blocked:
                skipped[f"cap_{blocked}"] += 1
                continue
            c = dict(c) | stage_image(c, images_dir)
            why = size_reason(c["image"]["width"], c["image"]["height"])
            if why:
                skipped[why] += 1
                image_path(c["id"], images_dir).unlink(missing_ok=True)
                continue
            dup = sel.duplicate_of(c)
            if dup:
                duplicates.append([c["id"], dup[0], dup[1]])
                image_path(c["id"], images_dir).unlink(missing_ok=True)
                continue
            sel.accept(c)
            accepted.append(c)
            got += 1
        if got < want:
            shortfall[name] = want - got

    refs = [reference_record(c) for c in accepted]
    ledger = [ledger_row(c) for c in accepted]
    all_refs = base_refs + refs
    write_jsonl(manifests / COLLECTION.name, all_refs)
    write_jsonl(manifests / LEDGER.name, base_ledger + ledger)
    check = violations(all_refs)
    report = {
        "seed": spec["seed"],
        "base": len(base_refs),
        "ui": len(refs),
        "total": len(all_refs),
        "by_group": dict(sorted(Counter(c["_group"] for c in accepted).items())),
        "by_stratum_total": dict(sorted(Counter(r["stratum"] for r in all_refs).items())),
        "licenses": dict(sorted(Counter(r["license"] for r in ledger).items())),
        "candidates": {"design_system": len(design), "websight_rows": len(rows), "websight_usable": len(ws_cands)},
        "rejected": {"design_system": dict(rej_design), "websight": dict(rej_ws)},
        "shortfall": shortfall,
        "skipped": dict(sorted(skipped.items())),
        "duplicates_dropped": duplicates,
        "review": {"excluded": len(excluded), "approved": len(review["approved"])},
        "checks": {k: v for k, v in check.items() if k != "duplicate_pairs"}
        | {"duplicate_pairs": len(check["duplicate_pairs"])},
    }
    (manifests / REPORT.name).write_text(json.dumps(report, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return report
