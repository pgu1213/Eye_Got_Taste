"""권리 장부 data/manifests/ledger.jsonl (구현 명세 W2).

참조마다 출처, 출처 식별자, 라이선스, 근거 주소(레코드 API 주소), 확인 시각, 파일 sha256,
그리고 저장 가능, 표시 가능, AI 분석 가능 세 값을 적는다. 장부에 없는 이미지는 다음 단계로 넘어가지 못한다.
"""

from __future__ import annotations

import datetime as dt
import json
import random
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from pipeline.http import HttpFailure, PoliteClient
from pipeline.licenses import rights_for

ROOT = Path(__file__).resolve().parent.parent
MANIFESTS = ROOT / "data" / "manifests"
LEDGER = MANIFESTS / "ledger.jsonl"
COLLECTION = MANIFESTS / "collection.jsonl"
OPEN_LICENSES = {"CC0"}  # 미술관 수집(collect)이 받는 라이선스. 현대 수집은 pipeline.licenses 정책을 따른다
# 현대 수집(Commons 등)에서만 붙는 표기 필드. 미술관 CC0 행은 0.1.0과 같게 두려고 있을 때만 적는다
ATTRIBUTION_FIELDS = ("author", "attribution", "license_url", "source_sha256")

LEDGER_FIELDS = (
    "id",
    "source",
    "source_id",
    "license",
    "evidence_url",
    "checked_at",
    "sha256",
    "storable",
    "displayable",
    "ai_analyzable",
    "image_url",
)


def ledger_row(c: dict[str, Any]) -> dict[str, Any]:
    """후보(이미지를 받은 뒤)에서 장부 한 행을 만든다. 세 권리는 라이선스 정책(pipeline.licenses)을 따른다."""
    rights = rights_for(c["license"])
    row = {
        "id": c["id"],
        "source": c["source"],
        "source_id": c["source_id"],
        "license": c["license"],
        "evidence_url": c["evidence_url"],
        "checked_at": c["checked_at"],
        "sha256": c["image"]["sha256"],
        "storable": rights["storable"],
        "displayable": rights["displayable"],
        "ai_analyzable": rights["ai_analyzable"],
        "image_url": c["image_url"],
    }
    for k in ATTRIBUTION_FIELDS:
        if c.get(k):
            row[k] = c[k]
    return row


def write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = sorted(rows, key=lambda r: r["id"])
    with path.open("w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")
    return len(rows)


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def read_ledger(path: Path = LEDGER) -> dict[str, dict[str, Any]]:
    return {r["id"]: r for r in read_jsonl(path)}


def verify_rights(
    client: PoliteClient,
    rows: list[dict[str, Any]],
    sample: int = 30,
    seed: int = 20261209,
) -> dict[str, Any]:
    """장부에서 무작위 sample행을 뽑아 근거 주소를 새로 조회하고 공개 조건이 그대로인지 본다."""
    from pipeline.sources import aic, cleveland, commons, npm, websight

    checkers = {
        aic.SOURCE: aic.check_rights,
        cleveland.SOURCE: cleveland.check_rights,
        commons.SOURCE: commons.check_rights,
        npm.SOURCE: npm.check_rights,
        websight.SOURCE: websight.check_rights,
    }
    ordered = sorted(rows, key=lambda r: r["id"])
    picked = random.Random(seed).sample(ordered, min(sample, len(ordered)))
    results = []
    for row in picked:
        try:
            ok, detail = checkers[row["source"]](client, row)
        except HttpFailure as e:
            ok, detail = False, f"조회 실패 {e.status}"
        results.append({"id": row["id"], "ok": ok, "detail": detail, "evidence_url": row["evidence_url"]})
    return {
        "checked_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "sample": len(results),
        "seed": seed,
        "passed": sum(1 for r in results if r["ok"]),
        "results": results,
    }
