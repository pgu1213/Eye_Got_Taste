"""견본 릴리스용 합성 이미지 (네트워크 없음).

색, 여백, 밀도, 직선성 값을 정해 놓고 그린 이미지라서 정답을 안다.
여덟 가족(취향 영역 후보)에서 15장씩, 모두 120장을 만든다.
갈래(stratum)는 가족과 상관없이 고르게 나눠, 갈래가 취향과 섞이지 않게 한다.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from engine.color import oklch_to_srgb_gamut
from engine.types import STRATA

FIXTURE_SEED = 20261209
PER_FAMILY = 15


@dataclass(frozen=True)
class Family:
    key: str
    hue: float  # 기준 색상(도)
    hue_spread: float  # 색상 퍼짐(도)
    chroma: float  # OKLCH 채도
    bg_l: float  # 바탕 밝기
    fg_l: float  # 도형 밝기 중심
    emptiness: float  # 바탕만 남는 면적 비율 목표
    shapes: int  # 도형 수
    size: float  # 도형 크기(짧은 변 대비)
    straight: bool  # 직사각형·직선 위주인지
    symmetric: bool
    grain: float  # 잡음 표준편차(0~1 스케일)
    colors: int  # 쓰는 색 수
    style_term: str | None  # 기관 기록의 양식 용어 흉내
    geometry: float  # 모델 합의 속성 흉내용 정답(0~1)
    ornament: float


FAMILIES: tuple[Family, ...] = (
    Family(
        "quiet_minimal",
        80,
        10,
        0.02,
        0.95,
        0.35,
        0.78,
        3,
        0.30,
        True,
        True,
        0.0,
        2,
        "Fixture Minimal",
        0.85,
        0.10,
    ),
    Family(
        "bold_geometric",
        30,
        140,
        0.19,
        0.93,
        0.62,
        0.30,
        14,
        0.22,
        True,
        False,
        0.0,
        5,
        "Fixture Constructive",
        0.95,
        0.35,
    ),
    Family(
        "organic_warm",
        55,
        35,
        0.12,
        0.86,
        0.55,
        0.35,
        16,
        0.20,
        False,
        False,
        0.03,
        4,
        "Fixture Organic",
        0.10,
        0.45,
    ),
    Family(
        "dense_pattern",
        300,
        120,
        0.15,
        0.80,
        0.55,
        0.05,
        160,
        0.06,
        False,
        True,
        0.0,
        6,
        "Fixture Ornamental",
        0.45,
        0.95,
    ),
    Family("dark_moody", 250, 25, 0.05, 0.16, 0.32, 0.50, 7, 0.30, False, False, 0.02, 3, None, 0.30, 0.20),
    Family(
        "pastel_soft",
        200,
        90,
        0.06,
        0.93,
        0.83,
        0.55,
        8,
        0.25,
        False,
        True,
        0.0,
        4,
        "Fixture Organic",
        0.25,
        0.30,
    ),
    Family(
        "mono_graphic",
        0,
        0,
        0.0,
        0.97,
        0.10,
        0.45,
        9,
        0.18,
        True,
        True,
        0.0,
        2,
        "Fixture Minimal",
        0.90,
        0.15,
    ),
    Family(
        "earthy_textured", 45, 20, 0.07, 0.55, 0.38, 0.20, 10, 0.35, False, False, 0.09, 3, None, 0.20, 0.55
    ),
)

SIZES: tuple[tuple[int, int], ...] = ((960, 960), (960, 720), (720, 960))


def _rgb(l: float, c: float, h: float) -> tuple[int, int, int]:
    rgb = oklch_to_srgb_gamut(np.array([l, c, h]))
    return tuple(int(round(v * 255)) for v in rgb)  # type: ignore[return-value]


def _draw_one(
    fam: Family, rng: np.random.Generator, size: tuple[int, int]
) -> tuple[Image.Image, dict[str, Any]]:
    w, h = size
    jit = lambda s: float(rng.normal(0.0, s))  # noqa: E731
    bg_l = float(np.clip(fam.bg_l + jit(0.03), 0.05, 0.99))
    base_h = (fam.hue + jit(8)) % 360
    chroma = float(np.clip(fam.chroma + jit(0.015), 0.0, 0.25))
    emptiness = float(np.clip(fam.emptiness + jit(0.05), 0.02, 0.92))
    n_shapes = max(1, int(round(fam.shapes * float(np.exp(jit(0.2))))))
    shape_size = float(np.clip(fam.size * float(np.exp(jit(0.15))), 0.03, 0.6))

    img = Image.new("RGB", (w, h), _rgb(bg_l, chroma * 0.25, base_h))
    draw = ImageDraw.Draw(img)

    palette = []
    for i in range(fam.colors):
        hh = (
            (base_h + (i - (fam.colors - 1) / 2) * fam.hue_spread / max(1, fam.colors - 1)) % 360
            if fam.colors > 1
            else base_h
        )
        ll = float(np.clip(fam.fg_l + jit(0.08) + (0.12 if i % 2 else -0.05), 0.05, 0.98))
        palette.append(_rgb(ll, chroma, hh))

    # 그림이 들어갈 영역: 여백 비율만큼 가장자리를 비운다
    fill = 1.0 - emptiness
    side = math.sqrt(max(0.02, fill))
    rx0 = int(w * (1 - side) / 2)
    ry0 = int(h * (1 - side) / 2)
    rx1, ry1 = w - rx0, h - ry0
    draw_w = rx1 if fam.symmetric else rx1
    short = min(w, h)
    for _ in range(n_shapes):
        s = max(4, int(short * shape_size * float(np.exp(jit(0.25)))))
        x = int(rng.integers(rx0, max(rx0 + 1, draw_w - s // 2)))
        y = int(rng.integers(ry0, max(ry0 + 1, ry1 - s // 2)))
        col = palette[int(rng.integers(len(palette)))]
        if fam.straight:
            kind = int(rng.integers(3))
            if kind == 0:
                draw.rectangle([x, y, x + s, y + int(s * float(rng.uniform(0.4, 1.4)))], fill=col)
            elif kind == 1:
                draw.rectangle([x, y, x + s * 2, y + max(2, s // 8)], fill=col)
            else:
                draw.rectangle([x, y, x + max(2, s // 8), y + s * 2], fill=col)
        else:
            kind = int(rng.integers(3))
            if kind == 0:
                draw.ellipse([x, y, x + s, y + int(s * float(rng.uniform(0.6, 1.3)))], fill=col)
            elif kind == 1:
                draw.arc(
                    [x, y, x + s, y + s],
                    start=int(rng.integers(0, 180)),
                    end=int(rng.integers(200, 360)),
                    fill=col,
                    width=max(2, s // 10),
                )
            else:
                pts = [
                    (
                        x + int(s * math.cos(t) * rng.uniform(0.5, 1.0)),
                        y + int(s * math.sin(t) * rng.uniform(0.5, 1.0)),
                    )
                    for t in np.linspace(0, 2 * math.pi, 9)[:-1]
                ]
                draw.polygon(pts, fill=col)

    if not fam.straight:
        img = img.filter(ImageFilter.GaussianBlur(radius=0.8))
    if fam.symmetric:
        left = img.crop((0, 0, w // 2, h))
        img.paste(left.transpose(Image.Transpose.FLIP_LEFT_RIGHT), (w - w // 2, 0))
    arr = np.asarray(img, dtype=np.float64) / 255.0
    if fam.grain > 0:
        noise = rng.normal(0.0, fam.grain, size=(h, w, 1))
        arr = np.clip(arr + noise, 0.0, 1.0)
    out = Image.fromarray(np.round(arr * 255).astype(np.uint8))
    truth = {
        "family": fam.key,
        "emptiness": emptiness,
        "chroma": chroma,
        "straight": fam.straight,
        "symmetric": fam.symmetric,
        "geometry": float(np.clip(fam.geometry + jit(0.08), 0, 1)),
        "ornament": float(np.clip(fam.ornament + jit(0.08), 0, 1)),
    }
    return out, truth


def generate() -> list[dict[str, Any]]:
    """합성 참조 120개. 각 항목은 참조 레코드 초안, PIL 이미지, 정답 값을 담는다."""
    rng = np.random.default_rng(FIXTURE_SEED)
    total = len(FAMILIES) * PER_FAMILY
    strata = [STRATA[i % len(STRATA)] for i in range(total)]
    order = rng.permutation(total)
    strata = [strata[i] for i in order]
    items: list[dict[str, Any]] = []
    idx = 0
    for fam in FAMILIES:
        for j in range(PER_FAMILY):
            size = SIZES[(idx + j) % len(SIZES)]
            img, truth = _draw_one(fam, rng, size)
            num = idx + 1
            rid = f"fx:{num:03d}"
            terms: dict[str, list[str]] = {"classification": [f"Fixture {strata[idx]}"]}
            # 기관 기록 흉내: 가족의 양식 용어를 4장 중 3장꼴로 붙인다
            if fam.style_term and (j % 4 != 3):
                terms["style"] = [fam.style_term]
            items.append(
                {
                    "record": {
                        "id": rid,
                        "source": "fixture",
                        "source_url": f"fixture://synthetic/{num:03d}",
                        "title": f"견본 이미지 {num:03d}",
                        "creator": "합성 생성기",
                        "date_start": 2026,
                        "date_end": 2026,
                        "stratum": strata[idx],
                        "rights": {
                            "license": "CC0",
                            "storable": True,
                            "displayable": True,
                            "ai_analyzable": True,
                            "evidence_url": f"fixture://synthetic/{num:03d}",
                            "checked_at": "2026-12-09T00:00:00Z",
                        },
                        "institution_terms": terms,
                    },
                    "image": img,
                    "truth": truth,
                }
            )
            idx += 1
    return items


FIXTURE_STYLES: tuple[dict[str, Any], ...] = (
    {
        "id": "style.fixture_minimal",
        "term": "Fixture Minimal",
        "label": {"ko": "견본 미니멀 양식", "en": "Fixture Minimal"},
        "definition": {
            "ko": "견본 릴리스 전용 가상 양식. 실제 미술사 용어가 아님",
            "en": "Fixture-only placeholder style, not a real art-historical term",
        },
        "aat_id": "fixture:300000001",
    },
    {
        "id": "style.fixture_constructive",
        "term": "Fixture Constructive",
        "label": {"ko": "견본 구성 양식", "en": "Fixture Constructive"},
        "definition": {
            "ko": "견본 릴리스 전용 가상 양식. 실제 미술사 용어가 아님",
            "en": "Fixture-only placeholder style, not a real art-historical term",
        },
        "aat_id": "fixture:300000002",
    },
    {
        "id": "style.fixture_organic",
        "term": "Fixture Organic",
        "label": {"ko": "견본 유기 양식", "en": "Fixture Organic"},
        "definition": {
            "ko": "견본 릴리스 전용 가상 양식. 실제 미술사 용어가 아님",
            "en": "Fixture-only placeholder style, not a real art-historical term",
        },
        "aat_id": "fixture:300000003",
    },
    {
        "id": "style.fixture_ornamental",
        "term": "Fixture Ornamental",
        "label": {"ko": "견본 장식 양식", "en": "Fixture Ornamental"},
        "definition": {
            "ko": "견본 릴리스 전용 가상 양식. 실제 미술사 용어가 아님",
            "en": "Fixture-only placeholder style, not a real art-historical term",
        },
        "aat_id": "fixture:300000004",
    },
)
