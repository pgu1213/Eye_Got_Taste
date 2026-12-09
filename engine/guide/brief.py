"""가이드 본문과 요청서 네 벌(AI용·디자이너용 × 한국어·영어). Jinja2 템플릿.

템플릿에 들어가는 낱말은 지식 베이스의 이름과 쉬운 말에서만 가져온다. 토큰 한 줄에는 반드시
'취향 근거' 또는 '취향 근거 없음, 기본값' 표시가 붙고, 규칙 초안에서 온 값에는 '규칙 초안' 표시가 붙는다(V6).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined

TEMPLATES = Path(__file__).resolve().parent / "templates"

MARK = {
    "ko": {"taste": "취향 근거", "default": "취향 근거 없음, 기본값", "draft": "규칙 초안", "ai": "AI 추정"},
    "en": {
        "taste": "taste evidence",
        "default": "no taste evidence, default",
        "draft": "draft rule",
        "ai": "AI estimate",
    },
}

_env = Environment(
    loader=FileSystemLoader(str(TEMPLATES)),
    autoescape=False,
    trim_blocks=True,
    lstrip_blocks=True,
    keep_trailing_newline=True,
    undefined=StrictUndefined,
)


def _mark(line: dict[str, Any], lang: str) -> str:
    m = MARK[lang]
    if line["default"]:
        return m["default"]
    parts = [f"{m['taste']}: {line['taste_' + lang]}" if line["taste_" + lang] else m["taste"]]
    if line["ai"]:
        parts.append(m["ai"])
    if line["draft"]:
        parts.append(m["draft"])
    return ", ".join(parts)


_env.filters["mark_ko"] = lambda line: _mark(line, "ko")
_env.filters["mark_en"] = lambda line: _mark(line, "en")
_env.filters["pct"] = lambda x: f"{round(float(x) * 100)}%"
_env.filters["r1"] = lambda x: f"{float(x):.1f}"


def _clean(text: str) -> str:
    lines = [ln.rstrip() for ln in text.splitlines()]
    out: list[str] = []
    for ln in lines:
        if ln == "" and out and out[-1] == "":
            continue
        out.append(ln)
    return "\n".join(out).strip() + "\n"


def render_guide(ctx: dict[str, Any]) -> str:
    return _clean(_env.get_template("guide_ko.md.j2").render(**ctx, M=MARK))


def render_briefs(ctx: dict[str, Any]) -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    for target in ("ai", "designer"):
        out[target] = {}
        for lang in ("ko", "en"):
            out[target][lang] = _clean(
                _env.get_template(f"brief_{target}_{lang}.md.j2").render(**ctx, M=MARK, lang=lang)
            )
    return out
