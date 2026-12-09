"""계측 속성 12개의 정답을 아는 합성 이미지 검사 (구현 명세 W1 완료 기준 2)."""

from __future__ import annotations

import numpy as np
import pytest

from engine.color import oklch_to_srgb_gamut
from pipeline.measure import measure_array

S = 256


def solid(rgb: tuple[float, float, float], h: int = S, w: int = S) -> np.ndarray:
    return np.ones((h, w, 3)) * np.array(rgb)


def lch(l: float, c: float, h: float) -> tuple[float, float, float]:
    r = oklch_to_srgb_gamut(np.array([l, c, h]))
    return float(r[0]), float(r[1]), float(r[2])


def v(img: np.ndarray, key: str) -> float:
    return measure_array(img).values[key]


def test_lightness_white_black() -> None:
    assert v(solid((1, 1, 1)), "attr.color.lightness") == pytest.approx(1.0, abs=1e-3)
    assert v(solid((0, 0, 0)), "attr.color.lightness") == pytest.approx(0.0, abs=1e-3)


def test_chroma_gray_is_zero_and_red_is_high() -> None:
    assert v(solid((0.5, 0.5, 0.5)), "attr.color.chroma") < 1e-4
    assert v(solid((1, 0, 0)), "attr.color.chroma") > 0.2


def test_warmth_orange_warm_blue_cool() -> None:
    assert v(solid(lch(0.7, 0.15, 50)), "attr.color.warmth") > 0.95
    assert v(solid(lch(0.6, 0.15, 230)), "attr.color.warmth") < -0.95


def test_hue_spread_single_vs_opposite() -> None:
    assert v(solid(lch(0.7, 0.12, 30)), "attr.color.hue_spread") < 0.01
    img = solid(lch(0.7, 0.12, 30))
    img[:, S // 2 :] = lch(0.7, 0.12, 210)
    assert v(img, "attr.color.hue_spread") > 0.9


def test_contrast_half_black_white() -> None:
    img = solid((0, 0, 0))
    img[:, S // 2 :] = 1.0
    assert v(img, "attr.color.contrast") == pytest.approx(1.0, abs=1e-3)
    assert v(solid((0.4, 0.4, 0.4)), "attr.color.contrast") == pytest.approx(0.0, abs=1e-6)


def test_palette_size_counts_stripes() -> None:
    img = solid((1, 0, 0))
    img[:, S // 3 : 2 * S // 3] = (0, 0.4, 1)
    img[:, 2 * S // 3 :] = (1, 1, 0.2)
    assert v(img, "attr.color.palette_size") == 3
    assert v(solid((0.2, 0.6, 0.3)), "attr.color.palette_size") == 1


def test_emptiness_solid_and_small_square() -> None:
    assert v(solid((0.9, 0.9, 0.85)), "attr.space.emptiness") == pytest.approx(1.0)
    img = solid((0.9, 0.9, 0.85))
    img[96:160, 96:160] = (0.1, 0.1, 0.1)
    assert v(img, "attr.space.emptiness") == pytest.approx(1 - (64 * 64) / (S * S), abs=0.01)


def checker(cell: int) -> np.ndarray:
    yy, xx = np.mgrid[0:S, 0:S]
    m = ((yy // cell + xx // cell) % 2).astype(float)
    return np.repeat(m[..., None], 3, axis=2)


def test_density_solid_zero_fine_checker_high() -> None:
    assert v(solid((0.3, 0.3, 0.3)), "attr.form.density") == 0.0
    assert v(checker(2), "attr.form.density") > 0.8


def test_straightness_grid_vs_circles() -> None:
    img = solid((1, 1, 1))
    img[::16, :] = 0
    img[:, ::16] = 0
    assert v(img, "attr.form.straightness") >= 0.9
    yy, xx = np.mgrid[0:S, 0:S]
    r = np.hypot(yy - S / 2, xx - S / 2)
    rings = ((r // 10) % 2).astype(float)
    assert v(np.repeat(rings[..., None], 3, axis=2), "attr.form.straightness") < 0.5


def test_coarseness_large_blocks_beat_fine_pattern() -> None:
    assert v(checker(64), "attr.form.coarseness") > 5 * v(checker(2), "attr.form.coarseness")


def test_symmetry_mirror_is_one() -> None:
    rng = np.random.default_rng(0)
    half = rng.random((S, S // 2, 3))
    img = np.concatenate([half, half[:, ::-1]], axis=1)
    assert v(img, "attr.composition.symmetry") == pytest.approx(1.0, abs=1e-6)
    lopsided = solid((0, 0, 0))
    lopsided[:, S // 2 :] = 1.0
    assert v(lopsided, "attr.composition.symmetry") == pytest.approx(0.0, abs=1e-6)


def test_grain_smooth_vs_noisy() -> None:
    assert v(solid((0.5, 0.5, 0.5)), "attr.texture.grain") < 1e-6
    rng = np.random.default_rng(1)
    noisy = np.clip(solid((0.5, 0.5, 0.5)) + rng.normal(0, 0.03, (S, S, 1)), 0, 1)
    assert v(noisy, "attr.texture.grain") > 0.01
