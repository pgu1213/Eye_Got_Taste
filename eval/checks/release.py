"""릴리스가 지켜야 하는 일곱 조건 (구현 명세 4장)."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

import numpy as np

from engine.release import RELEASE_FILES, ReleaseError, load_release, verify_hashes


def _ledger(path: Path) -> dict[str, dict[str, Any]]:
    rows: dict[str, dict[str, Any]] = {}
    p = path / "ledger.jsonl"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                rows[row["id"]] = row
    return rows


def rebuild_hashes(manifest: dict[str, Any]) -> dict[str, str] | None:
    """manifest의 build 기록대로 임시 폴더에 다시 만들고 파일 해시를 돌려준다."""
    build = manifest.get("build") or {}
    cmd = build.get("command")
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "rebuild"
        if cmd == "fixture":
            from pipeline.fixture import build_fixture

            m = build_fixture(out, run_check=False)
        elif cmd == "release":
            from pipeline.release_inputs import rebuild_release  # 데이터 갈래가 구현

            m = rebuild_release(build.get("args") or {}, out)
        else:
            return None
        return dict(m["files"])


def check_release(path: str | Path, *, rebuild: bool = True) -> list[str]:
    path = Path(path)
    problems: list[str] = []
    try:
        rel = load_release(path, verify=False)
    except (ReleaseError, FileNotFoundError, KeyError, json.JSONDecodeError) as e:
        return [f"릴리스를 읽을 수 없습니다: {e}"]

    # 1. 권리 장부
    ledger = _ledger(path)
    for r in rel.references:
        row = ledger.get(r.id)
        if row is None:
            problems.append(f"1: 권리 장부에 없는 참조 {r.id}")
        elif not row.get("displayable") or not r.rights.displayable:
            problems.append(f"1: 표시 권리가 없는 참조 {r.id}")

    # 2. reviewed 개념의 출처와 AAT
    for c in rel.concepts.values():
        if c.status != "reviewed":
            continue
        if not c.sources:
            problems.append(f"2: 출처가 없는 reviewed 개념 {c.id}")
        if c.kind == "style" and not c.aat_id:
            problems.append(f"2: AAT 식별자가 없는 reviewed 양식 {c.id}")

    # 3. 식별자 참조 무결성
    ref_ids = set(rel.ref_index)
    concept_ids = set(rel.concepts)
    rule_ids = {r["id"] for r in rel.applications_web.get("rules", [])}
    for rr in rel.relations:
        for end in (rr.source, rr.target):
            if end not in concept_ids and end not in ref_ids and end not in rule_ids:
                problems.append(f"3: 관계 {rr.id}가 없는 식별자 {end}를 가리킵니다")
    for p in rel.pairs:
        for end in (p.a, p.b):
            if end not in ref_ids:
                problems.append(f"3: 쌍 {p.id}가 없는 참조 {end}를 가리킵니다")
        if p.attribute not in concept_ids:
            problems.append(f"3: 쌍 {p.id}의 속성 {p.attribute}이 없습니다")
    for rid, chips in rel.chips.items():
        if rid not in ref_ids:
            problems.append(f"3: 선택지가 없는 참조 {rid}를 가리킵니다")
        for ch in chips:
            if ch.attribute not in concept_ids:
                problems.append(f"3: 선택지 속성 {ch.attribute}이 없습니다")
    for s in rel.seeds:
        for rid in s:
            if rid not in ref_ids:
                problems.append(f"3: 첫 묶음이 없는 참조 {rid}를 가리킵니다")
    for r in rel.references:
        for cc in r.concepts:
            if cc["id"] not in concept_ids:
                problems.append(f"3: 참조 {r.id}의 개념 {cc['id']}가 없습니다")

    # 4. 선택지 4~8개
    for r in rel.references:
        k = len(rel.chips.get(r.id, ()))
        if not 4 <= k <= 8:
            problems.append(f"4: 참조 {r.id}의 선택지가 {k}개입니다")

    # 5. 행렬 모양과 단위 길이
    n = len(rel.references)
    for name, arr in (
        ("attributes", rel.attributes),
        ("style", rel.style),
        ("sim", rel.sim),
        ("palettes", rel.palettes),
    ):
        if arr.shape[0] != n:
            problems.append(f"5: {name}의 행 수 {arr.shape[0]} ≠ 참조 수 {n}")
    if rel.sim.shape != (n, n):
        problems.append(f"5: sim 모양 {rel.sim.shape}")
    norms = np.linalg.norm(rel.style.astype(np.float64), axis=1)
    if np.any(np.abs(norms - 1.0) > 1e-5):
        problems.append(f"5: style 행 길이가 1이 아닙니다 (최대 오차 {float(np.max(np.abs(norms - 1))):.2e})")
    if rel.attributes.shape[1] != len(rel.attribute_infos):
        problems.append("5: 속성 열 수와 attribute_tiers가 다릅니다")
    if [r.row for r in rel.references] != list(range(n)):
        problems.append("5: 참조의 row가 0부터 이어지지 않습니다")

    # 6. 해시
    manifest = rel.manifest
    missing = [f for f in RELEASE_FILES if f not in (manifest.get("files") or {})]
    if missing:
        problems.append(f"6: manifest에 해시가 없는 파일 {missing}")
    bad = verify_hashes(path, manifest)
    if bad:
        problems.append(f"6: 해시가 다른 파일 {bad[:10]}")

    # 7. 재현
    if rebuild:
        again = rebuild_hashes(manifest)
        if again is None:
            problems.append("7: 다시 만드는 방법(build)이 manifest에 없습니다")
        else:
            diff = sorted(
                k for k in set(again) | set(manifest["files"]) if again.get(k) != manifest["files"].get(k)
            )
            if diff:
                problems.append(f"7: 다시 만든 결과의 해시가 다른 파일 {diff[:10]}")
    return problems
