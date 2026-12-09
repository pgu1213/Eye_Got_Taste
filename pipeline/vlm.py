"""VLM 단계 (관문 G2). 베르니의 허가 전에는 Claude API를 한 번도 부르지 않는다.

- `python -m pipeline vlm --dry-run`: 네트워크 없이 요청 수, 예상 토큰, 예상 비용을 출력한다(허가 요청서 내용).
- 허가 근거(`EGT_VLM_APPROVAL`, 날짜와 허가 문장)가 없으면 --dry-run 없이 실행했을 때 즉시 끝난다.
- 허가 뒤에는 Message Batches로 이미지 한 장마다 A 등급 속성과 감상 개념을 통제 어휘 안에서만 답하게 한다.
  VLM은 모델 합의의 셋째 판정자일 뿐이며, VLM 단독으로 어떤 속성도 확정하지 못한다.

이 저장소에서 anthropic을 import하는 곳은 이 파일 하나뿐이다(eval/checks의 isolation 검사).
"""

from __future__ import annotations

import base64
import json
import math
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MODEL = "claude-opus-5-5"
PURPOSE = "attribute_judge"
# 가격(달러, 100만 토큰당). claude-api skill의 모델 표(2026-11-03 기준)에서 옮김. 배치는 50% 할인.
PRICE_INPUT = 4.00
PRICE_OUTPUT = 20.00
BATCH_DISCOUNT = 0.5
MAX_TOKENS = 2048
# 이미지 토큰은 대략 (가로 × 세로) / 750. 긴 변 960px로 보낸다.
IMAGE_LONG_SIDE = 960
# 응답 토큰 추정 범위: 구조화 출력 JSON(약 150) + 낮은 effort의 사고 토큰
OUTPUT_TOKENS_LOW = 300
OUTPUT_TOKENS_HIGH = 1200
# 토크나이저 차이를 감안한 입력 토큰 여유(1.0~1.35배)
TOKENIZER_SPREAD = 1.35

VALUES = ("low", "neutral", "high", "cannot_judge")
JUDGED_KINDS = ("attribute", "perception")


class VocabularyError(ValueError):
    """통제 어휘 밖의 답."""


@dataclass(frozen=True)
class Target:
    id: str
    label_en: str
    low_en: str
    high_en: str
    definition_en: str


def targets(release: Any) -> list[Target]:
    """A 등급 속성과 감상 개념(상태가 reviewed나 held). 계측(M) 속성은 VLM에 묻지 않는다."""
    out = []
    for c in sorted(release.concepts.values(), key=lambda c: c.id):
        if c.kind not in JUDGED_KINDS or c.tier != "A" or c.status not in {"reviewed", "held"} or not c.poles:
            continue
        out.append(Target(c.id, c.label.en, c.poles["low"].en, c.poles["high"].en, c.definition.en))
    return out


def schema(ts: list[Target]) -> dict[str, Any]:
    props = {t.id: {"type": "string", "enum": list(VALUES)} for t in ts}
    return {
        "type": "object",
        "properties": props,
        "required": [t.id for t in ts],
        "additionalProperties": False,
    }


def prompt(ts: list[Target]) -> str:
    lines = [
        "You are judging one image for a visual-taste knowledge base.",
        "For each item, answer with exactly one of: low, neutral, high, cannot_judge.",
        "Judge only what is visible in the image. Do not guess the artist, period or style name.",
        "",
    ]
    for t in ts:
        lines.append(f"- {t.id} ({t.label_en}: {t.definition_en}). low = {t.low_en}; high = {t.high_en}.")
    return "\n".join(lines)


def request_params(image_b64: str, media_type: str, ts: list[Target]) -> dict[str, Any]:
    """Messages API 요청 본문(배치 한 건의 params)."""
    return {
        "model": MODEL,
        "max_tokens": MAX_TOKENS,
        "output_config": {"effort": "low", "format": {"type": "json_schema", "schema": schema(ts)}},
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {"type": "base64", "media_type": media_type, "data": image_b64},
                    },
                    {"type": "text", "text": prompt(ts)},
                ],
            }
        ],
    }


def parse(text: str, ts: list[Target]) -> dict[str, str]:
    """구조화 출력 본문을 읽고 통제 어휘 밖의 답을 거절한다."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise VocabularyError(f"JSON이 아닙니다: {e}") from e
    if not isinstance(data, dict):
        raise VocabularyError("객체가 아닙니다")
    want = {t.id for t in ts}
    extra = set(data) - want
    if extra:
        raise VocabularyError(f"묻지 않은 항목: {sorted(extra)}")
    missing = want - set(data)
    if missing:
        raise VocabularyError(f"빠진 항목: {sorted(missing)}")
    for k, v in data.items():
        if v not in VALUES:
            raise VocabularyError(f"{k}: 통제 어휘 밖의 값 {v!r}")
    return {k: str(v) for k, v in data.items()}


# ---- 비용 추정 (네트워크 없음) -------------------------------------------------
def image_tokens(width: int | None, height: int | None) -> int:
    w, h = width or 960, height or 720
    s = IMAGE_LONG_SIDE / max(w, h)
    return int(math.ceil((w * s) * (h * s) / 750))


def text_tokens(text: str) -> int:
    """대략 4자당 1토큰. 실제 수는 허가 뒤 응답의 usage로 기록한다(토큰 세기 호출도 하지 않는다)."""
    return int(math.ceil(len(text) / 4))


def estimate(release: Any, images: int | None = None) -> dict[str, Any]:
    ts = targets(release)
    refs = [r for r in release.references if r.rights.ai_analyzable]
    n = images if images is not None else len(refs)
    if refs:
        per_img = sum(image_tokens(r.image.get("width"), r.image.get("height")) for r in refs) / len(refs)
    else:
        per_img = image_tokens(None, None)
    p_tokens = text_tokens(prompt(ts)) + text_tokens(json.dumps(schema(ts))) + 50
    in_low = per_img + p_tokens
    in_high = in_low * TOKENIZER_SPREAD

    def cost(inp: float, out: float, batch: bool) -> float:
        c = n * (inp * PRICE_INPUT + out * PRICE_OUTPUT) / 1e6
        return round(c * (BATCH_DISCOUNT if batch else 1.0), 2)

    return {
        "model": MODEL,
        "targets": [t.id for t in ts],
        "images": n,
        "requests": n,
        "batches": max(1, math.ceil(n / 100_000)) if n else 0,
        "tokens_per_request": {
            "input": [round(in_low), round(in_high)],
            "output": [OUTPUT_TOKENS_LOW, OUTPUT_TOKENS_HIGH],
        },
        "total_tokens": {
            "input": [round(n * in_low), round(n * in_high)],
            "output": [n * OUTPUT_TOKENS_LOW, n * OUTPUT_TOKENS_HIGH],
        },
        "cost_usd": {
            "batch": [cost(in_low, OUTPUT_TOKENS_LOW, True), cost(in_high, OUTPUT_TOKENS_HIGH, True)],
            "standard": [cost(in_low, OUTPUT_TOKENS_LOW, False), cost(in_high, OUTPUT_TOKENS_HIGH, False)],
        },
        "prices_per_mtok": {"input": PRICE_INPUT, "output": PRICE_OUTPUT, "batch_discount": BATCH_DISCOUNT},
        "assumptions": [
            f"이미지는 긴 변 {IMAGE_LONG_SIDE}px, 이미지 토큰은 (가로×세로)/750",
            "프롬프트 토큰은 4자당 1토큰으로 어림",
            f"응답은 구조화 출력 JSON과 낮은 effort 사고를 합해 {OUTPUT_TOKENS_LOW}~{OUTPUT_TOKENS_HIGH}토큰",
            "Message Batches(50% 할인)로 보냄",
        ],
    }


def print_estimate(e: dict[str, Any]) -> None:
    b, s = e["cost_usd"]["batch"], e["cost_usd"]["standard"]
    print("VLM 단계 예상 (네트워크 호출 없음)")
    print(f"- 모델: {e['model']}, 판정 항목 {len(e['targets'])}개: {', '.join(e['targets'])}")
    print(f"- 대상 이미지 {e['images']}장, 요청 {e['requests']}건, 배치 {e['batches']}개")
    ti, to = e["tokens_per_request"]["input"], e["tokens_per_request"]["output"]
    print(f"- 요청당 입력 {ti[0]}~{ti[1]}토큰, 출력 {to[0]}~{to[1]}토큰")
    print(f"- 예상 비용: 배치 {b[0]}~{b[1]}달러 (일반 요청이면 {s[0]}~{s[1]}달러)")
    for a in e["assumptions"]:
        print(f"  · {a}")
    print("허가하려면 EGT_VLM_APPROVAL에 날짜와 허가 문장을 넣고 --dry-run 없이 실행합니다.")


# ---- 실행 (허가 뒤에만) --------------------------------------------------------
def approval() -> str | None:
    v = os.environ.get("EGT_VLM_APPROVAL", "").strip()
    return v or None


def _image_b64(release: Any, reference_id: str) -> tuple[str, str]:
    from engine.release import image_key

    p = Path(release.path) / "images" / f"{image_key(reference_id)}_960.webp"
    return base64.standard_b64encode(p.read_bytes()).decode("ascii"), "image/webp"


def run(
    release: Any, images: int | None, approval_ref: str
) -> int:  # pragma: no cover - 허가 전에는 실행하지 않음
    import anthropic  # pyright: ignore[reportMissingImports]
    from anthropic.types.message_create_params import MessageCreateParamsNonStreaming  # pyright: ignore[reportMissingImports]
    from anthropic.types.messages.batch_create_params import Request  # pyright: ignore[reportMissingImports]

    ts = targets(release)
    refs = [r for r in release.references if r.rights.ai_analyzable][: images or None]
    client = anthropic.Anthropic()
    reqs = []
    for r in refs:
        data, media = _image_b64(release, r.id)
        reqs.append(
            Request(
                custom_id=r.id.replace(":", "_"),
                params=MessageCreateParamsNonStreaming(**request_params(data, media, ts)),
            )
        )  # type: ignore[typeddict-item]
    batch = client.messages.batches.create(requests=reqs)
    _record(approval_ref, len(reqs), 0, 0, 0.0, "submitted", batch.id)
    print(
        f"배치 {batch.id} 제출: 요청 {len(reqs)}건. 결과는 `python -m pipeline vlm --collect {batch.id}`로 받습니다"
    )
    return 0


def _record(
    approval_ref: str,
    requests: int,
    input_tokens: int,
    output_tokens: int,
    cost: float,
    status: str,
    note: str,
) -> None:
    from api.db import make_engine, session_factory
    from api.models import Base, VlmCall
    from api.settings import get_settings

    eng = make_engine(get_settings().db_url)
    Base.metadata.create_all(eng)
    with session_factory(eng)() as db:
        db.add(
            VlmCall(
                purpose=PURPOSE,
                model=MODEL,
                request_count=requests,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cost_usd=cost,
                approval_ref=f"{approval_ref} | {note}",
                status=status,
            )
        )
        db.commit()


def main(*, dry_run: bool, release: str, images: int | None = None) -> int:
    from engine.release import load_release

    rel = load_release(release, verify=False)
    if dry_run:
        print_estimate(estimate(rel, images))
        return 0
    ref = approval()
    if ref is None:
        print(
            "허가 근거(EGT_VLM_APPROVAL)가 없어 VLM을 실행하지 않습니다. 비용은 --dry-run으로 확인하세요.",
            file=sys.stderr,
        )
        return 3
    return run(rel, images, ref)
