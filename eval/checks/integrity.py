"""권리, 출처, 양식 이름 노출, 모듈 격리 검사 (구현 명세 W10)."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import Any

import yaml

from engine.release import load_release

ROOT = Path(__file__).resolve().parents[2]
MAIN_LEDGER = ROOT / "data" / "manifests" / "ledger.jsonl"

ENGINE_FORBIDDEN_MODULES = {
    "api",
    "pipeline",
    "eval",
    "sqlalchemy",
    "alembic",
    "fastapi",
    "starlette",
    "httpx",
    "requests",
    "urllib",
    "socket",
    "http",
    "random",
    "anthropic",
    "sklearn",
    "torch",
    "transformers",
}
# 현재 시각과 전역 난수를 부르는 이름
ENGINE_FORBIDDEN_CALLS = {
    ("datetime", "now"),
    ("datetime", "utcnow"),
    ("datetime", "today"),
    ("date", "today"),
    ("time", "time"),
    ("time", "time_ns"),
    ("time", "monotonic"),
    ("time", "perf_counter"),
    ("random", "seed"),
    ("random", "rand"),
    ("random", "randn"),
    ("random", "randint"),
    ("random", "random"),
    ("random", "choice"),
    ("random", "shuffle"),
    ("random", "permutation"),
    ("random", "normal"),
    ("random", "uniform"),
}


def _read_jsonl(p: Path) -> list[dict[str, Any]]:
    if not p.exists():
        return []
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def check_rights(path: Path) -> list[str]:
    problems: list[str] = []
    rel = load_release(path, verify=False)
    rows = _read_jsonl(path / "ledger.jsonl")
    if rel.manifest.get("build", {}).get("command") != "fixture":
        rows += _read_jsonl(MAIN_LEDGER)
    by_id = {r["id"]: r for r in rows}
    # 0.1.0은 미술관 CC0만, 0.2.0부터 Commons의 PD, CC BY, CC BY-SA도 받는다(pipeline.licenses).
    # 미술관 출처는 여전히 CC0만 받는다.
    from pipeline.licenses import check_row

    for r in rows:
        if r.get("source") in {"aic", "cleveland"} and r.get("license") != "CC0":
            problems.append(f"장부 {r['id']}의 라이선스가 CC0이 아닙니다: {r.get('license')}")
        for p in check_row(r):
            problems.append(f"장부 {r['id']}: {p}")
    for ref in rel.references:
        row = by_id.get(ref.id)
        if row is None:
            problems.append(f"릴리스 참조 {ref.id}가 장부에 없습니다")
            continue
        if ref.rights.license != row.get("license"):
            problems.append(f"릴리스 참조 {ref.id}의 라이선스가 장부와 다릅니다")
        if not (row.get("ai_analyzable") and row.get("displayable") and row.get("storable")):
            problems.append(f"릴리스 참조 {ref.id}는 장부상 저장, 표시, AI 분석 중 하나가 불가입니다")
    exc_path = ROOT / "kb" / "exclusions.yaml"
    exc = (yaml.safe_load(exc_path.read_text(encoding="utf-8")) or {}).get("exclusions") or []
    for e in exc:
        if e["id"] in rel.ref_index:
            problems.append(f"제외 목록의 참조 {e['id']}가 릴리스에 있습니다")
    return problems


def check_provenance(path: Path) -> list[str]:
    problems: list[str] = []
    rel = load_release(path, verify=False)
    for c in rel.concepts.values():
        if c.status == "reviewed" and (not c.sources or c.tier not in {"M", "C", "A", "H"}):
            problems.append(f"개념 {c.id}에 출처나 등급이 없습니다")
    for r in rel.relations:
        if not r.sources or not r.tier:
            problems.append(f"관계 {r.id}에 출처나 등급이 없습니다")
    for rule in rel.applications_web.get("rules", []):
        if not rule.get("evidence") or not rule.get("status"):
            problems.append(f"규칙 {rule['id']}에 근거나 상태가 없습니다")
    return problems


def collect_rating_texts(path: Path, steps: int = 45) -> list[str]:
    """평가 중 API 응답(next, interim, history, 세션 상태)을 모은다. 실제 API 앱을 띄워 돈다."""
    from api.testing import rating_phase_texts

    return rating_phase_texts(path, steps=steps)


def name_pattern(names: list[str]) -> list[tuple[str, re.Pattern[str]]]:
    """양식 이름 찾기. 로마자 이름은 낱말 경계로 찾는다('ica'가 'intricate' 안에서 잡히지 않게).
    한글 등 다른 글자는 그대로 부분 문자열로 찾는다."""
    out = []
    for n in names:
        esc = re.escape(n)
        if re.search(r"[A-Za-z0-9]", n):
            pat = re.compile(rf"(?<![A-Za-z0-9]){esc}(?![A-Za-z0-9])", re.IGNORECASE)
        else:
            pat = re.compile(esc, re.IGNORECASE)
        out.append((n, pat))
    return out


def check_leak(path: Path) -> list[str]:
    rel = load_release(path, verify=False)
    names = [n for n in rel.style_names if len(n) >= 3]
    texts = collect_rating_texts(path)
    problems: list[str] = []
    pats = name_pattern(names)
    for t in texts:
        for n, pat in pats:
            if pat.search(t):
                problems.append(f"평가 중 응답에 양식 이름 '{n}'이 나왔습니다")
    if not texts:
        problems.append("평가 중 응답을 하나도 모으지 못했습니다")
    return sorted(set(problems))


def _imports(tree: ast.AST) -> list[str]:
    mods: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            mods.append(node.module)
    return mods


def check_isolation() -> list[str]:
    problems: list[str] = []
    for p in sorted(ROOT.rglob("*.py")):
        rel = p.relative_to(ROOT).as_posix()
        if rel.startswith((".venv/", "web/", "data/", ".claude/")) or "/node_modules/" in rel:
            continue
        tree = ast.parse(p.read_text(encoding="utf-8"))
        mods = _imports(tree)
        if any(m == "anthropic" or m.startswith("anthropic.") for m in mods) and rel != "pipeline/vlm.py":
            problems.append(f"{rel}: anthropic import는 pipeline/vlm.py에만 있어야 합니다")
        if rel.startswith("engine/"):
            for m in mods:
                top = m.split(".")[0]
                if top in ENGINE_FORBIDDEN_MODULES:
                    problems.append(f"{rel}: engine이 금지된 모듈 {m}을 씁니다")
            for node in ast.walk(tree):
                if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Attribute):
                    pair = (node.value.attr, node.attr)
                    if pair in ENGINE_FORBIDDEN_CALLS:
                        problems.append(f"{rel}:{node.lineno}: engine이 {pair[0]}.{pair[1]}을 부릅니다")
                elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
                    pair = (node.value.id, node.attr)
                    if pair in ENGINE_FORBIDDEN_CALLS:
                        problems.append(f"{rel}:{node.lineno}: engine이 {pair[0]}.{pair[1]}을 부릅니다")
    return problems
