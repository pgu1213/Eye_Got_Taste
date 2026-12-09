"""지식 베이스 원본(kb/) 읽기와 검사 (python -m pipeline kb-lint)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

KB_DIR = Path(__file__).resolve().parent.parent / "kb"

VALID_KINDS = {"attribute", "style", "technique", "perception", "composition", "domain"}
VALID_TIERS = {"M", "C", "A", "H"}
VALID_STATUS = {"draft", "reviewed", "held"}

# 가이드 컴파일러가 아는 토큰 이름. 규칙의 출력은 이 안에 있어야 한다.
KNOWN_OUTPUTS = {
    "space.section",
    "space.gap",
    "layout.measure",
    "layout.columns",
    "layout.align",
    "type.base",
    "type.scale",
    "radius.base",
    "border.width",
    "border.strength",
    "shadow.level",
    "font.display-category",
    "font.weight-display",
    "color.accent-share",
    "color.accent-hues",
    "brief.texture",
    "motion.duration",
}


@dataclass
class KnowledgeBase:
    concepts: list[dict[str, Any]]
    relations: list[dict[str, Any]]
    web: dict[str, Any]
    fonts: dict[str, Any]
    exclusions: list[dict[str, Any]]

    def concept_map(self) -> dict[str, dict[str, Any]]:
        return {c["id"]: c for c in self.concepts}


def _read_yaml(path: Path) -> Any:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def load_kb(kb_dir: Path = KB_DIR) -> KnowledgeBase:
    concepts: list[dict[str, Any]] = []
    for p in sorted((kb_dir / "concepts").rglob("*.yaml")):
        data = _read_yaml(p)
        if data:
            data["_file"] = str(p.relative_to(kb_dir))
            concepts.append(data)
    concepts.sort(key=lambda c: c["id"])
    rel = _read_yaml(kb_dir / "relations.yaml") or {}
    web = _read_yaml(kb_dir / "applications" / "web.yaml") or {}
    fonts = _read_yaml(kb_dir / "applications" / "fonts.yaml") or {}
    exc = _read_yaml(kb_dir / "exclusions.yaml") or {}
    return KnowledgeBase(
        concepts=concepts,
        relations=list(rel.get("relations") or []),
        web=web,
        fonts=fonts,
        exclusions=list(exc.get("exclusions") or []),
    )


def rule_outputs(rule: dict[str, Any]) -> list[dict[str, Any]]:
    """규칙의 출력 목록. 한 출력이면 output/mapping, 여러 출력이면 outputs를 쓴다."""
    if "outputs" in rule:
        return list(rule["outputs"])
    return [{"token": rule["output"], "mapping": rule["mapping"]}]


def rule_inputs(rule: dict[str, Any]) -> list[str]:
    if "inputs" in rule:
        return list(rule["inputs"])
    return [rule["input"]]


def _bilingual(obj: Any) -> bool:
    return (
        isinstance(obj, dict)
        and bool(str(obj.get("ko", "")).strip())
        and bool(str(obj.get("en", "")).strip())
    )


def lint(kb: KnowledgeBase) -> list[str]:
    errors: list[str] = []
    ids: set[str] = set()
    for c in kb.concepts:
        cid = c.get("id", "?")
        where = f"{c.get('_file', '?')} ({cid})"
        if cid in ids:
            errors.append(f"{where}: 식별자가 겹칩니다")
        ids.add(cid)
        if c.get("kind") not in VALID_KINDS:
            errors.append(f"{where}: kind가 올바르지 않습니다")
        if c.get("tier") not in VALID_TIERS:
            errors.append(f"{where}: tier가 올바르지 않습니다")
        if c.get("status") not in VALID_STATUS:
            errors.append(f"{where}: status가 올바르지 않습니다")
        if not _bilingual(c.get("label")):
            errors.append(f"{where}: 양 언어 이름이 없습니다")
        if not _bilingual(c.get("definition")):
            errors.append(f"{where}: 양 언어 정의가 없습니다")
        if not c.get("sources"):
            errors.append(f"{where}: 출처가 없습니다")
        if c.get("kind") in {"attribute", "perception"}:
            poles = c.get("poles") or {}
            if not (_bilingual(poles.get("low")) and _bilingual(poles.get("high"))):
                errors.append(f"{where}: 양 끝의 쉬운 말이 없습니다")
        if c.get("kind") == "attribute":
            chips = c.get("chips") or {}
            if not (_bilingual(chips.get("low")) and _bilingual(chips.get("high"))):
                errors.append(f"{where}: 이유 선택지 문구가 없습니다")
        if c.get("tier") == "A" and c.get("kind") in {"attribute", "perception"}:
            prompts = c.get("prompts") or {}
            for side in ("low", "high"):
                lst = prompts.get(side) or []
                if len(lst) != 3:
                    errors.append(f"{where}: {side} 문장이 3개가 아닙니다")
                for s in lst:
                    if s != s.lower():
                        errors.append(f"{where}: 문장은 소문자여야 합니다: {s}")
        if c.get("kind") == "style" and c.get("status") == "reviewed" and not c.get("aat_id"):
            errors.append(f"{where}: reviewed 양식에 AAT 식별자가 없습니다")

    concept_ids = {c["id"] for c in kb.concepts}
    rule_ids: set[str] = set()
    for rule in kb.web.get("rules") or []:
        rid = rule.get("id", "?")
        if rid in rule_ids:
            errors.append(f"규칙 {rid}: 식별자가 겹칩니다")
        rule_ids.add(rid)
        for inp in rule_inputs(rule):
            if inp not in concept_ids:
                errors.append(f"규칙 {rid}: 입력 속성 {inp}이 없습니다")
        if not _bilingual(rule.get("rationale")):
            errors.append(f"규칙 {rid}: 양 언어 근거 문장이 없습니다")
        if not rule.get("evidence"):
            errors.append(f"규칙 {rid}: 근거가 없습니다")
        for out in rule_outputs(rule):
            tok = out.get("token")
            if tok not in KNOWN_OUTPUTS:
                errors.append(f"규칙 {rid}: 출력 토큰 {tok}을 가이드 컴파일러가 모릅니다")
            m = out.get("mapping") or {}
            if m.get("type") == "piecewise_linear":
                pts = m.get("points") or []
                xs = [p[0] for p in pts]
                ys = [p[1] for p in pts]
                if len(pts) < 2 or xs[0] != 0.0 or xs[-1] != 1.0:
                    errors.append(f"규칙 {rid}: 사상의 범위가 0~1이 아닙니다")
                if any(b <= a for a, b in zip(xs, xs[1:], strict=False)):
                    errors.append(f"규칙 {rid}: 입력 점이 증가하지 않습니다")
                inc = all(b >= a for a, b in zip(ys, ys[1:], strict=False))
                dec = all(b <= a for a, b in zip(ys, ys[1:], strict=False))
                if not (inc or dec):
                    errors.append(f"규칙 {rid}: 사상이 단조롭지 않습니다")
            elif m.get("type") == "threshold":
                bands = m.get("bands") or []
                if not bands or bands[-1][0] != 1.0:
                    errors.append(f"규칙 {rid}: 구간이 1.0에서 끝나지 않습니다")
            elif m.get("type") not in {"quadrant", "flag"}:
                errors.append(f"규칙 {rid}: 알 수 없는 사상 {m.get('type')}")

    fonts = kb.fonts
    for cat, entry in (fonts.get("categories") or {}).items():
        for f in entry.get("fonts") or []:
            if f.get("license") != "OFL-1.1":
                errors.append(f"글꼴 {cat}/{f.get('family')}: OFL-1.1이 아닙니다")
    for rule in kb.web.get("rules") or []:
        for out in rule_outputs(rule):
            m = out.get("mapping") or {}
            if m.get("type") == "quadrant":
                for cat in list((m.get("categories") or {}).values()) + [m.get("neutral")]:
                    if cat not in (fonts.get("categories") or {}):
                        errors.append(f"규칙 {rule['id']}: 글꼴 갈래 {cat}이 fonts.yaml에 없습니다")
    return errors
