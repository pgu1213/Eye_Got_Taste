"""검증기 V1~V6. 하나라도 통과하지 못하면 가이드를 저장하지 않는다."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from engine.color import contrast_ratio, from_hex
from engine.guide.brief import MARK
from engine.guide.tokens import iter_tokens
from engine.release import Release

SCHEMA_PATH = Path(__file__).resolve().parent / "dtcg.schema.json"

NAMES = {
    "V1": "근거",
    "V2": "용어",
    "V3": "대비",
    "V4": "형식",
    "V5": "재현",
    "V6": "정직성",
}


def _result(vid: str, problems: list[str]) -> dict[str, Any]:
    return {"id": vid, "name": NAMES[vid], "passed": not problems, "problems": problems[:20]}


# ---- V1 근거 ---------------------------------------------------------------
def v1_evidence(release: Release, snapshot: dict[str, Any], tokens: dict[str, Any]) -> list[str]:
    problems = []
    in_profile: set[str] = set()
    keys: set[str] = set()
    for block in list(snapshot.get("clusters", [])) + list(snapshot.get("avoid", [])):
        keys.add(block["key"])
        for m in block.get("members", []):
            in_profile.add(m["reference_id"])
    for path, node, typ in iter_tokens(tokens):
        ext = node.get("$extensions", {}).get("taste.eyegot")
        if not ext or not ext.get("rule"):
            problems.append(f"{path}: 규칙 식별자가 없습니다")
            continue
        if ext.get("cluster") and ext["cluster"] not in keys:
            problems.append(f"{path}: 묶음 {ext['cluster']}가 프로필 버전에 없습니다")
        if typ == "color":
            refs = ext.get("references") or []
            if not refs:
                problems.append(f"{path}: 색 토큰에 근거 이미지가 없습니다")
            for r in refs:
                if release.reference(r) is None:
                    problems.append(f"{path}: 근거 이미지 {r}가 릴리스에 없습니다")
                elif r not in in_profile:
                    problems.append(f"{path}: 근거 이미지 {r}가 프로필 버전에 없습니다")
    return problems


# ---- V2 용어 ---------------------------------------------------------------
def _label_patterns(release: Release) -> list[tuple[re.Pattern[str], str, str]]:
    pats = []
    for c in release.concepts.values():
        for lang in ("ko", "en"):
            label = getattr(c.label, lang).strip()
            if len(label) < 2:
                continue
            if lang == "en":
                pat = re.compile(r"(?<![A-Za-z])" + re.escape(label) + r"(?![A-Za-z])")
            else:
                pat = re.compile(r"(?<![가-힣])" + re.escape(label) + r"(?![가-힣])")
            pats.append((pat, c.id, c.status))
    return pats


def _strip_reference_lines(release: Release, text: str) -> str:
    """참조 제목과 작가 이름은 기관 기록이라 용어 검사에서 뺀다."""
    out = []
    for ln in text.splitlines():
        m = re.match(r"^- ([A-Za-z]+:[^ ]+) · ", ln)
        if m and release.reference(m.group(1)) is not None:
            continue
        out.append(ln)
    return "\n".join(out)


def v2_terms(release: Release, snapshot: dict[str, Any], texts: dict[str, str]) -> list[str]:
    problems = []
    pats = _label_patterns(release)
    a_tier = {
        a["id"]: a
        for block in snapshot.get("clusters", [])
        for a in block.get("attributes", [])
        if a.get("tier") == "A"
    }
    a_labels = {
        aid: (release.concept(aid).label.ko, release.concept(aid).label.en)  # type: ignore[union-attr]
        for aid in a_tier
        if release.concept(aid) is not None
    }
    # 묶음 이름과 방향 이름(pole_label)은 주장이 아니라 이름이라 속성 이름 검사에서 뺀다.
    # 예: 속성 '손맛'의 방향 이름 '손맛이 나는'이 묶음 이름에 들어가도 그 줄은 AI 추정 주장이 아니다.
    names = sorted(
        {
            str(v)
            for block in [*snapshot.get("clusters", []), *snapshot.get("avoid", [])]
            for obj in [block.get("title") or {}]
            + [a.get("pole_label") or {} for a in block.get("attributes", [])]
            for v in obj.values()
            if v
        },
        key=len,
        reverse=True,
    )
    for name, text in texts.items():
        body = _strip_reference_lines(release, text)
        for pat, cid, status in pats:
            if status != "reviewed" and pat.search(body):
                problems.append(f"{name}: 검수되지 않은 개념 {cid}의 이름이 나옵니다")
        for raw in body.splitlines():
            ln = raw
            for nm in names:
                ln = ln.replace(nm, " ")
            for aid, (ko, en) in a_labels.items():
                if (
                    (
                        (ko and ko in ln)
                        or (en and re.search(r"(?<![A-Za-z])" + re.escape(en) + r"(?![A-Za-z])", ln))
                    )
                    and MARK["ko"]["ai"] not in raw
                    and MARK["en"]["ai"] not in raw
                ):
                    problems.append(f"{name}: AI 추정 속성 {aid}를 쓰는 문장에 'AI 추정' 표시가 없습니다")
    return sorted(set(problems))


# ---- V3 대비 ---------------------------------------------------------------
def v3_contrast(tokens: dict[str, Any]) -> list[str]:
    c = tokens["color"]

    def rgb(name: str) -> np.ndarray:
        return from_hex(c[name]["$value"]["hex"])

    checks = [
        ("text", "background", 4.5, "글자와 배경"),
        ("text", "surface", 4.5, "글자와 표면"),
        ("text-muted", "background", 4.5, "옅은 글자와 배경"),
        ("accent", "background", 3.0, "강조색과 배경"),
        ("on-accent", "accent", 4.5, "강조색 위 글자"),
    ]
    problems = []
    for a, b, need, label in checks:
        r = contrast_ratio(rgb(a), rgb(b))
        if r + 1e-9 < need:
            problems.append(f"{label} 대비 {r:.2f}:1 < {need}:1")
    return problems


def contrast_report(tokens: dict[str, Any]) -> dict[str, float]:
    c = tokens["color"]

    def rgb(name: str) -> np.ndarray:
        return from_hex(c[name]["$value"]["hex"])

    return {
        "text_background": round(contrast_ratio(rgb("text"), rgb("background")), 3),
        "muted_background": round(contrast_ratio(rgb("text-muted"), rgb("background")), 3),
        "accent_background": round(contrast_ratio(rgb("accent"), rgb("background")), 3),
        "on_accent": round(contrast_ratio(rgb("on-accent"), rgb("accent")), 3),
    }


# ---- V4 형식 ---------------------------------------------------------------
@lru_cache(maxsize=1)
def _schema() -> dict[str, Any]:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def v4_format(tokens: dict[str, Any]) -> list[str]:
    from jsonschema import Draft202012Validator

    schema = _schema()
    problems = [
        f"{'/'.join(str(p) for p in e.absolute_path)}: {e.message}"
        for e in Draft202012Validator(schema).iter_errors(tokens)
    ]
    defs = schema["$defs"]
    type_def = {
        "color": defs["color"],
        "dimension": defs["dimension"],
        "fontFamily": defs["fontFamily"],
        "fontWeight": defs["fontWeight"],
        "duration": defs["duration"],
        "cubicBezier": defs["cubicBezier"],
        "number": {"type": "number"},
        "typography": defs["typography"],
        "border": defs["border"],
        "shadow": {
            "oneOf": [
                {"$ref": "#/$defs/shadowLayer"},
                {"type": "array", "items": {"$ref": "#/$defs/shadowLayer"}, "minItems": 1},
            ]
        },
    }
    for path, node, typ in iter_tokens(tokens):
        for part in path.split("."):
            if part.startswith("$") or any(ch in part for ch in "{}."):
                problems.append(f"{path}: 이름 규칙 위반")
        if typ is None or typ not in type_def:
            problems.append(f"{path}: $type이 없거나 알 수 없습니다 ({typ})")
            continue
        sub = {**type_def[typ], "$defs": defs}
        for e in Draft202012Validator(sub).iter_errors(node["$value"]):
            problems.append(f"{path}: {e.message}")
    return problems


# ---- V6 정직성 -------------------------------------------------------------
def v6_honesty(tokens: dict[str, Any], texts: dict[str, str]) -> list[str]:
    problems = []
    flags: dict[str, tuple[bool, str | None]] = {}
    for path, node, _ in iter_tokens(tokens):
        ext = node.get("$extensions", {}).get("taste.eyegot", {})
        flags[path] = (bool(ext.get("from_taste")), ext.get("rule_status"))
    for name, text in texts.items():
        for ln in text.splitlines():
            m = re.match(r"^- `([^`]+)` ", ln)
            own = m.group(1) if m else None
            for path, (from_taste, status) in flags.items():
                if f"`{path}`" not in ln:
                    continue
                claims = re.search(r"취향 근거:|taste evidence:", ln) is not None
                if not from_taste and claims:
                    problems.append(f"{name}: 기본값인 {path}가 취향처럼 쓰였습니다")
                if own != path:
                    continue
                if not from_taste:
                    if MARK["ko"]["default"] not in ln and MARK["en"]["default"] not in ln:
                        problems.append(f"{name}: 기본값인 {path}에 '기본값' 표시가 없습니다")
                elif status == "draft" and MARK["ko"]["draft"] not in ln and MARK["en"]["draft"] not in ln:
                    problems.append(f"{name}: 규칙 초안에서 온 {path}에 '규칙 초안' 표시가 없습니다")
    return sorted(set(problems))


def run_all(
    release: Release, snapshot: dict[str, Any], result: Any, recompile: Callable[[], Any] | None
) -> list[dict[str, Any]]:
    texts = {"guide": result.guide_md}
    for target, langs in result.briefs.items():
        for lang, text in langs.items():
            texts[f"brief.{target}.{lang}"] = text
    out = [
        _result("V1", v1_evidence(release, snapshot, result.tokens)),
        _result("V2", v2_terms(release, snapshot, texts)),
        _result("V3", v3_contrast(result.tokens)),
        _result("V4", v4_format(result.tokens)),
    ]
    v5: list[str] = []
    if recompile is not None:
        again = recompile()
        if again.content_hash != result.content_hash:
            v5.append("같은 입력으로 두 번 만든 결과의 해시가 다릅니다")
    out.append(_result("V5", v5))
    out.append(_result("V6", v6_honesty(result.tokens, texts)))
    return out
