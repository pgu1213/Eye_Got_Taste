"""색 계산: sRGB, OKLab, OKLCH, WCAG 대비.

식이 짧고 검산 가능해서 외부 의존성 없이 직접 구현한다.
OKLab 행렬은 Björn Ottosson의 원 정의(2020)를 그대로 쓴다.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

FloatArray = NDArray[np.float64]

_M1 = np.array(
    [
        [0.4122214708, 0.5363325363, 0.0514459929],
        [0.2119034982, 0.6806995451, 0.1073969566],
        [0.0883024619, 0.2817188376, 0.6299787005],
    ]
)
_M2 = np.array(
    [
        [0.2104542553, 0.7936177850, -0.0040720468],
        [1.9779984951, -2.4285922050, 0.4505937099],
        [0.0259040371, 0.7827717662, -0.8086757660],
    ]
)
_M2_INV = np.linalg.inv(_M2)
_M1_INV = np.linalg.inv(_M1)


def srgb_to_linear(c: FloatArray) -> FloatArray:
    c = np.asarray(c, dtype=np.float64)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def linear_to_srgb(c: FloatArray) -> FloatArray:
    c = np.asarray(c, dtype=np.float64)
    c = np.clip(c, 0.0, None)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(c, 1 / 2.4) - 0.055)


def srgb_to_oklab(rgb: FloatArray) -> FloatArray:
    """sRGB(0~1, 마지막 축 3) → OKLab."""
    lin = srgb_to_linear(rgb)
    lms = lin @ _M1.T
    lms_ = np.cbrt(lms)
    return lms_ @ _M2.T


def oklab_to_linear_srgb(lab: FloatArray) -> FloatArray:
    lab = np.asarray(lab, dtype=np.float64)
    lms_ = lab @ _M2_INV.T
    lms = lms_**3
    return lms @ _M1_INV.T


def oklab_to_srgb(lab: FloatArray) -> FloatArray:
    """OKLab → sRGB(0~1). 색역 밖 값은 자르지 않고 그대로 돌려준다."""
    lin = oklab_to_linear_srgb(lab)
    sign = np.sign(lin)
    mag = np.abs(lin)
    return sign * np.where(mag <= 0.0031308, mag * 12.92, 1.055 * np.power(mag, 1 / 2.4) - 0.055)


def oklab_to_oklch(lab: FloatArray) -> FloatArray:
    lab = np.asarray(lab, dtype=np.float64)
    c = np.hypot(lab[..., 1], lab[..., 2])
    h = np.degrees(np.arctan2(lab[..., 2], lab[..., 1])) % 360.0
    return np.stack([lab[..., 0], c, h], axis=-1)


def oklch_to_oklab(lch: FloatArray) -> FloatArray:
    lch = np.asarray(lch, dtype=np.float64)
    h = np.radians(lch[..., 2])
    return np.stack([lch[..., 0], lch[..., 1] * np.cos(h), lch[..., 1] * np.sin(h)], axis=-1)


def in_gamut(rgb: FloatArray, eps: float = 1e-6) -> bool:
    rgb = np.asarray(rgb)
    return bool(np.all(rgb >= -eps) and np.all(rgb <= 1 + eps))


def oklch_to_srgb_gamut(lch: FloatArray) -> FloatArray:
    """OKLCH 한 색을 sRGB 색역 안으로. 밝기와 색상은 두고 채도만 이분 탐색으로 줄인다."""
    lch = np.asarray(lch, dtype=np.float64).copy()
    lch[0] = float(np.clip(lch[0], 0.0, 1.0))
    rgb = oklab_to_srgb(oklch_to_oklab(lch))
    if in_gamut(rgb):
        return np.clip(rgb, 0.0, 1.0)
    lo, hi = 0.0, float(lch[1])
    for _ in range(40):
        mid = (lo + hi) / 2
        test = np.array([lch[0], mid, lch[2]])
        if in_gamut(oklab_to_srgb(oklch_to_oklab(test))):
            lo = mid
        else:
            hi = mid
    out = oklab_to_srgb(oklch_to_oklab(np.array([lch[0], lo, lch[2]])))
    return np.clip(out, 0.0, 1.0)


def relative_luminance(rgb: FloatArray) -> float:
    """WCAG 2.2 상대 휘도. sRGB 0~1."""
    lin = srgb_to_linear(np.clip(np.asarray(rgb, dtype=np.float64), 0.0, 1.0))
    return float(0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2])


def contrast_ratio(rgb_a: FloatArray, rgb_b: FloatArray) -> float:
    la = relative_luminance(rgb_a)
    lb = relative_luminance(rgb_b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def delta_e_ok(lab_a: FloatArray, lab_b: FloatArray) -> FloatArray:
    """OKLab 유클리드 색차."""
    return np.linalg.norm(np.asarray(lab_a) - np.asarray(lab_b), axis=-1)


def to_hex(rgb: FloatArray) -> str:
    vals = np.clip(np.round(np.asarray(rgb, dtype=np.float64) * 255.0), 0, 255).astype(int)
    return "#{:02X}{:02X}{:02X}".format(*vals.tolist())


def from_hex(code: str) -> FloatArray:
    code = code.lstrip("#")
    return np.array([int(code[i : i + 2], 16) / 255.0 for i in (0, 2, 4)])


def quantize_srgb(rgb: FloatArray) -> FloatArray:
    """8비트로 반올림한 sRGB. 토큰 값과 대비 계산을 같은 값으로 맞추기 위해 쓴다."""
    return np.clip(np.round(np.asarray(rgb, dtype=np.float64) * 255.0), 0, 255) / 255.0
