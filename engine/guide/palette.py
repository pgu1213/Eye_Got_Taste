"""근거 이미지에서 직접 만드는 색 팔레트 (구현 명세 W7 '색 팔레트').

입력은 릴리스의 palettes.npy(이미지마다 OKLab 대표색 8개와 면적)이다. 픽셀을 다시 읽지 않고,
이미지별 대표색을 '면적 × 평가 가중치'로 모아 OKLab에서 k-평균(k=6)으로 묶는다.
모든 대비 계산은 8비트로 반올림한 sRGB로 해서 토큰 값과 검증 값이 같게 한다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
from numpy.typing import NDArray

from engine.color import (
    contrast_ratio,
    delta_e_ok,
    oklab_to_oklch,
    oklch_to_oklab,
    oklch_to_srgb_gamut,
    quantize_srgb,
    srgb_to_oklab,
    to_hex,
)
from engine.kmeans import weighted_kmeans

K = 6
MID_LO, MID_HI = 0.35, 0.65
DARK_END, LIGHT_END = 0.20, 0.92
TEXT_CHROMA = 0.02
TEXT_CONTRAST = 7.0
ACCENT_DE = 0.15
ACCENT_CONTRAST = 3.0
ON_ACCENT_CONTRAST = 4.5
MUTED_CONTRAST = 4.5
WHITE = np.array([1.0, 1.0, 1.0])


@dataclass
class Swatch:
    role: str
    rgb: NDArray[np.float64]
    source_rgb: NDArray[np.float64] | None
    references: list[str]
    adjusted: bool
    cluster: str
    rule: str
    note: str = ""
    checks: dict[str, float] = field(default_factory=dict)

    @property
    def hex(self) -> str:
        return to_hex(self.rgb)

    def to_dict(self) -> dict[str, Any]:
        return {
            "role": self.role,
            "hex": self.hex,
            "source_hex": to_hex(self.source_rgb) if self.source_rgb is not None else None,
            "references": list(self.references),
            "adjusted": self.adjusted,
            "cluster": self.cluster,
            "rule": self.rule,
            "note": self.note,
            "checks": {k: round(v, 3) for k, v in self.checks.items()},
        }


def _q(rgb: NDArray[np.float64]) -> NDArray[np.float64]:
    return quantize_srgb(rgb)


def _lch_rgb(l: float, c: float, h: float) -> NDArray[np.float64]:
    return _q(oklch_to_srgb_gamut(np.array([l, c, h])))


def _lab_rgb(lab: NDArray[np.float64]) -> NDArray[np.float64]:
    lch = oklab_to_oklch(np.asarray(lab, dtype=np.float64))
    return _lch_rgb(float(lch[0]), float(lch[1]), float(lch[2]))


def _lab(rgb: NDArray[np.float64]) -> NDArray[np.float64]:
    return srgb_to_oklab(np.asarray(rgb, dtype=np.float64))


def _shift_lightness_until(
    l: float, c: float, h: float, against: NDArray[np.float64], target: float, direction: int
) -> tuple[NDArray[np.float64], float]:
    """색상과 채도는 두고 밝기만 direction(+1 밝게, -1 어둡게)으로 옮겨 대비 target을 넘는 첫 값을 찾는다."""
    cur = l
    rgb = _lch_rgb(cur, c, h)
    for _ in range(200):
        if contrast_ratio(rgb, against) >= target:
            return rgb, cur
        cur = float(np.clip(cur + 0.005 * direction, 0.0, 1.0))
        rgb = _lch_rgb(cur, c, h)
        if cur in (0.0, 1.0):
            break
    return rgb, cur


def pool(
    palettes: NDArray[np.float32], rows: list[int], weights: list[float]
) -> tuple[NDArray[np.float64], NDArray[np.float64], NDArray[np.int64]]:
    """(대표색 OKLab, 가중치, 대표색이 나온 행)."""
    xs, ws, src = [], [], []
    for r, w in zip(rows, weights, strict=True):
        p = np.asarray(palettes[r], dtype=np.float64)
        for sw in p:
            if sw[3] <= 0:
                continue
            xs.append(sw[:3])
            ws.append(float(sw[3]) * max(float(w), 1e-6))
            src.append(r)
    if not xs:
        return np.zeros((1, 3)), np.ones(1), np.array([rows[0] if rows else 0])
    return np.array(xs), np.array(ws), np.array(src, dtype=np.int64)


def _refs_for(
    center_idx: int,
    labels: NDArray[np.int64],
    src: NDArray[np.int64],
    ws: NDArray[np.float64],
    ids: list[str],
) -> list[str]:
    """그 색 묶음에 가장 많이 기여한 이미지 식별자(최대 4개)."""
    m = labels == center_idx
    contrib: dict[int, float] = {}
    for r, w in zip(src[m].tolist(), ws[m].tolist(), strict=True):
        contrib[r] = contrib.get(r, 0.0) + w
    top = sorted(contrib.items(), key=lambda kv: (-kv[1], kv[0]))[:4]
    return [ids[r] for r, _ in top]


def _accent_from(
    centers: NDArray[np.float64],
    area: NDArray[np.float64],
    labels: NDArray[np.int64],
    src: NDArray[np.int64],
    ws: NDArray[np.float64],
    ids: list[str],
    bg_lab: NDArray[np.float64],
    bg_rgb: NDArray[np.float64],
    text_rgb: NDArray[np.float64],
    cluster: str,
) -> Swatch:
    chroma = np.hypot(centers[:, 1], centers[:, 2])
    far = [
        i for i in range(len(centers)) if float(delta_e_ok(centers[i], bg_lab)) >= ACCENT_DE and area[i] > 0
    ]
    pick = (
        max(far, key=lambda i: (float(chroma[i]), -i)) if far else int(np.argmax(delta_e_ok(centers, bg_lab)))
    )
    src_rgb = _lab_rgb(centers[pick])
    lch = oklab_to_oklch(centers[pick])
    l, c, h = float(lch[0]), float(lch[1]), float(lch[2])
    rgb = src_rgb
    adjusted = False
    bg_l = float(oklab_to_oklch(bg_lab)[0])
    direction = -1 if bg_l >= 0.5 else 1
    if contrast_ratio(rgb, bg_rgb) < ACCENT_CONTRAST:
        rgb, l = _shift_lightness_until(l, c, h, bg_rgb, ACCENT_CONTRAST, direction)
        adjusted = True

    def on_accent(rgb_: NDArray[np.float64]) -> tuple[NDArray[np.float64], float]:
        # 어두운 배경에서는 흰색과 글자색이 모두 밝아서, 밝아진 강조색 위에 쓸 어두운 후보(배경색)가 필요하다
        cands = [(WHITE, contrast_ratio(WHITE, rgb_)), (text_rgb, contrast_ratio(text_rgb, rgb_))]
        cands.append((bg_rgb, contrast_ratio(bg_rgb, rgb_)))
        return max(cands, key=lambda t: t[1])

    on, on_c = on_accent(rgb)
    guard = 0
    while on_c < ON_ACCENT_CONTRAST and guard < 200:
        # 강조색 위 글자 대비가 모자라면 배경 대비 조건을 지키는 쪽으로 밝기를 더 옮긴다
        l = float(np.clip(l + 0.005 * direction, 0.0, 1.0))
        rgb = _lch_rgb(l, c, h)
        adjusted = True
        on, on_c = on_accent(rgb)
        guard += 1
        if l in (0.0, 1.0):
            break
    sw = Swatch(
        "accent",
        rgb,
        src_rgb,
        _refs_for(pick, labels, src, ws, ids),
        adjusted,
        cluster,
        "palette.accent",
        note="채도가 가장 높고 배경과 색차 0.15 이상인 색"
        if far
        else "배경과 색차 0.15 이상인 색이 없어 가장 먼 색을 씀",
    )
    sw.checks = {
        "contrast_vs_background": contrast_ratio(rgb, bg_rgb),
        "on_accent_contrast": on_c,
        "delta_e_vs_background": float(delta_e_ok(_lab(rgb), bg_lab)),
    }
    sw.extra_on = on  # type: ignore[attr-defined]
    return sw


@dataclass
class Palette:
    swatches: dict[str, Swatch]
    centers: list[dict[str, Any]]

    def rgb(self, role: str) -> NDArray[np.float64]:
        return self.swatches[role].rgb

    def to_dict(self) -> dict[str, Any]:
        return {"swatches": {k: v.to_dict() for k, v in self.swatches.items()}, "centers": self.centers}


def _mix(a: NDArray[np.float64], b: NDArray[np.float64], t: float) -> NDArray[np.float64]:
    return _lab_rgb(_lab(a) * (1 - t) + _lab(b) * t)


def build_palette(
    palettes: NDArray[np.float32],
    ids: list[str],
    primary: tuple[str, list[int], list[float]],
    secondary: tuple[str, list[int], list[float]] | None = None,
    border_strength: float = 0.24,
) -> Palette:
    key, rows, weights = primary
    x, ws, src = pool(palettes, rows, weights)
    centers, area, labels = weighted_kmeans(x, K, ws, seed=0)
    centers_info = [
        {
            "hex": to_hex(_lab_rgb(c)),
            "area": round(float(a), 4),
            "references": _refs_for(i, labels, src, ws, ids),
        }
        for i, (c, a) in enumerate(zip(centers, area, strict=True))
    ]
    # 1) 배경: 면적이 가장 넓은 색. 밝기가 중간이면 가까운 끝으로 밝기만 옮긴다
    bg_src = _lab_rgb(centers[0])
    lch = oklab_to_oklch(centers[0])
    l, c, h = float(lch[0]), float(lch[1]), float(lch[2])
    bg_adjusted = False
    if MID_LO <= l <= MID_HI:
        l = DARK_END if (l - MID_LO) < (MID_HI - l) else LIGHT_END
        bg_adjusted = True
    bg_rgb = _lch_rgb(l, c, h)
    bg_lab = _lab(bg_rgb)
    bg = Swatch(
        "background",
        bg_rgb,
        bg_src,
        _refs_for(0, labels, src, ws, ids),
        bg_adjusted,
        key,
        "palette.background",
        note="면적이 가장 넓은 색",
    )
    # 2) 글자: 배경과 같은 색상, 채도 0.02 이하, 대비 7:1 이상이 될 때까지 밝기 이동
    bl = float(oklab_to_oklch(bg_lab)[0])
    direction = -1 if bl >= 0.5 else 1
    start_l = 0.30 if direction < 0 else 0.80
    text_rgb, _ = _shift_lightness_until(start_l, min(c, TEXT_CHROMA), h, bg_rgb, TEXT_CONTRAST, direction)
    text = Swatch(
        "text",
        text_rgb,
        bg_src,
        bg.references,
        True,
        key,
        "palette.text",
        note="배경과 같은 색상, 채도 0.02 이하, 대비 7:1 이상",
    )
    text.checks = {"contrast_vs_background": contrast_ratio(text_rgb, bg_rgb)}
    # 3) 강조: 주 군집, 또는 보조 군집이 있으면 보조 군집의 팔레트에서
    if secondary is not None:
        skey, srows, sweights = secondary
        sx, sws, ssrc = pool(palettes, srows, sweights)
        sc, sa, sl = weighted_kmeans(sx, K, sws, seed=0)
        accent = _accent_from(sc, sa, sl, ssrc, sws, ids, bg_lab, bg_rgb, text_rgb, skey)
    else:
        accent = _accent_from(centers, area, labels, src, ws, ids, bg_lab, bg_rgb, text_rgb, key)
    on_rgb = accent.extra_on  # type: ignore[attr-defined]
    on_accent = Swatch(
        "on-accent",
        on_rgb,
        None,
        [],
        False,
        accent.cluster,
        "palette.on_accent",
        note="흰색, 글자색, 배경색 중 강조색과 대비가 가장 높은 쪽",
    )
    on_accent.checks = {"contrast_vs_accent": contrast_ratio(on_rgb, accent.rgb)}
    # 4) 표면, 옅은 글자, 선: 배경과 글자를 OKLab에서 섞는다
    surface_rgb = _mix(bg_rgb, text_rgb, 0.05)
    t = 0.40
    muted_rgb = _mix(bg_rgb, text_rgb, t)
    while (
        contrast_ratio(muted_rgb, bg_rgb) < MUTED_CONTRAST
        or contrast_ratio(muted_rgb, surface_rgb) < MUTED_CONTRAST
    ) and t < 1.0:
        t = round(t + 0.02, 4)
        muted_rgb = _mix(bg_rgb, text_rgb, t)
    border_rgb = _mix(bg_rgb, text_rgb, float(np.clip(border_strength, 0.05, 1.0)))
    surface = Swatch(
        "surface", surface_rgb, None, bg.references, True, key, "palette.surface", note="배경 95%, 글자 5%"
    )
    surface.checks = {"text_contrast": contrast_ratio(text_rgb, surface_rgb)}
    muted = Swatch(
        "text-muted",
        muted_rgb,
        None,
        bg.references,
        True,
        key,
        "palette.text_muted",
        note=f"배경과 글자를 {round(t * 100)}%로 섞음",
    )
    muted.checks = {
        "contrast_vs_background": contrast_ratio(muted_rgb, bg_rgb),
        "contrast_vs_surface": contrast_ratio(muted_rgb, surface_rgb),
    }
    border = Swatch(
        "border",
        border_rgb,
        None,
        bg.references,
        True,
        key,
        "palette.border",
        note="배경과 글자를 선 진하기 비율로 섞음",
    )
    border.checks = {"contrast_vs_background": contrast_ratio(border_rgb, bg_rgb)}
    bg.checks = {"lightness": float(oklab_to_oklch(bg_lab)[0])}
    sw = {s.role: s for s in (bg, surface, text, muted, border, accent, on_accent)}
    return Palette(sw, centers_info)


def lightness_of(rgb: NDArray[np.float64]) -> float:
    return float(oklab_to_oklch(_lab(rgb))[0])


def oklch_of(rgb: NDArray[np.float64]) -> tuple[float, float, float]:
    lch = oklab_to_oklch(_lab(rgb))
    return float(lch[0]), float(lch[1]), float(lch[2])


__all__ = ["Palette", "Swatch", "build_palette", "lightness_of", "oklch_of", "oklch_to_oklab"]
