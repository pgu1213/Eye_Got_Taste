"""Codex로 만든 추상 이미지 (python -m pipeline collect-generated, KB 0.5.0).

빌드 스레드가 만든 data/manifests/generated_refs.jsonl(171장, 기준과 변형 쌍)을 수집 목록과 권리 장부에 넣는다.
이미지는 공유 폴더의 generated-refs 압축(g0000a_960.webp 등)에서 읽어 data/images/에 JPEG로 둔다.
- id generated:{gid}, source generated, 갈래 generated, 라이선스 AI-generated(저작자 표시 없음).
- 행마다 ai_generated=true와 provenance(생성기, 모델, 단계)를 그대로 남겨 수집 이미지와 언제든 나눌 수 있게 한다.
- 쌍은 같은 장면에서 한두 축만 바꾼 것이라 pHash로 겹칠 수 있다. 빌드 스레드가 고른 목록이므로 상한과 중복 거르기는 하지 않는다.
기존 행은 그대로 두고 generated 행만 다시 쓴다. 실행 순서: collect-ui 다음.
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

from PIL import Image

from pipeline.collect import IMAGES_DIR, image_path, sha256_bytes
from pipeline.dedup import phash
from pipeline.ledger import COLLECTION, LEDGER, MANIFESTS, ledger_row, read_jsonl, write_jsonl
from pipeline.licenses import AI_GENERATED

SOURCE = "generated"
STRATUM = "generated"
INPUT = MANIFESTS / "generated_refs.jsonl"
JPEG_QUALITY = 95


def _stage(webp: Path, rid: str, images_dir: Path) -> dict[str, Any]:
    data = webp.read_bytes()
    with Image.open(io.BytesIO(data)) as im:
        rgb = im.convert("RGB")
    buf = io.BytesIO()
    rgb.save(buf, format="JPEG", quality=JPEG_QUALITY, optimize=True)
    out = image_path(rid, images_dir)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(buf.getvalue())
    with Image.open(out) as im:
        im.load()
        w, h = im.size
        ph = phash(im)
    return {"image": {"sha256": sha256_bytes(buf.getvalue()), "phash": ph, "width": w, "height": h}, "source_sha256": sha256_bytes(data)}


def collect_generated(
    images: Path, *, source: Path = INPUT, images_dir: Path = IMAGES_DIR, manifests: Path = MANIFESTS
) -> dict[str, Any]:
    gen = read_jsonl(source)
    base_refs = [r for r in read_jsonl(manifests / COLLECTION.name) if r["source"] != SOURCE]
    base_ledger = [r for r in read_jsonl(manifests / LEDGER.name) if r["source"] != SOURCE]
    refs: list[dict[str, Any]] = []
    ledger: list[dict[str, Any]] = []
    missing: list[str] = []
    for g in gen:
        gid = g["id"]
        webp = images / f"{gid}_960.webp"
        if not webp.exists():
            missing.append(gid)
            continue
        rid = f"{SOURCE}:{gid}"
        img = _stage(webp, rid, images_dir)
        year = int(str(g.get("created_at") or "2026")[:4])
        evidence = f"data/manifests/generated_refs.jsonl#{gid}"
        prov = dict(g.get("provenance") or {}) | {
            "codex_model": g.get("codex_model"),
            "source": g.get("source"),
            "created_at": g.get("created_at"),
            "original_sha256": g.get("sha256"),
        }
        c = {
            "id": rid,
            "source": SOURCE,
            "source_id": gid,
            "license": AI_GENERATED,
            "evidence_url": evidence,
            "checked_at": g.get("created_at") or "",
            "image_url": f"file:generated-refs-0.1/{gid}_960.webp",
            **img,
        }
        row = ledger_row(c) | {"ai_generated": True, "provenance": prov}
        ref = {
            "id": rid,
            "source": SOURCE,
            "source_url": "",
            "title": ", ".join(g.get("labels") or []) or gid,
            "creator": "",
            "date_start": year,
            "date_end": year,
            "stratum": STRATUM,
            "image": img["image"],
            "rights": {
                "license": AI_GENERATED,
                "storable": True,
                "displayable": True,
                "ai_analyzable": True,
                "evidence_url": evidence,
                "checked_at": c["checked_at"],
            },
            "institution_terms": {"classification": [g.get("genre") or "abstract"], "style": [], "technique": []},
            "institution": {
                "lane": "generated",
                "group_id": g.get("group_id"),
                "role": g.get("role"),
                "pair_with": g.get("pair_with"),
                "genre": g.get("genre"),
                "diff_axes": g.get("diff_axes"),
                "keywords": g.get("keywords"),
                "prompt": g.get("actual_prompt") or g.get("prompt"),
            },
            "ai_generated": True,
            "provenance": prov,
        }
        refs.append(ref)
        ledger.append(row)
    write_jsonl(manifests / COLLECTION.name, base_refs + refs)
    write_jsonl(manifests / LEDGER.name, base_ledger + ledger)
    return {"base": len(base_refs), "generated": len(refs), "missing": missing, "total": len(base_refs) + len(refs)}
