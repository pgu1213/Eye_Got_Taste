"""계측 속성 12개 (구현 명세 W1 표).

이미지의 긴 변을 512로 줄이고 OKLab으로 바꾼 뒤 계산한다.
값은 원값이며, 풀 안 백분위로 바꾸는 일은 attributes.py가 한다.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray
from PIL import Image
from scipy import ndimage

from engine.color import oklab_to_oklch, srgb_to_oklab
from engine.kmeans import weighted_kmeans

MEASURED_ATTRIBUTES: tuple[str, ...] = (
    "attr.color.lightness",
    "attr.color.chroma",
    "attr.color.warmth",
    "attr.color.hue_spread",
    "attr.color.contrast",
    "attr.color.palette_size",
    "attr.space.emptiness",
    "attr.form.density",
    "attr.form.straightness",
    "attr.form.coarseness",
    "attr.composition.symmetry",
    "attr.texture.grain",
)

METHODS: dict[str, str] = {
    "attr.color.lightness": "oklch_lightness_mean",
    "attr.color.chroma": "oklch_chroma_mean",
    "attr.color.warmth": "chroma_weighted_cos_hue_minus_50",
    "attr.color.hue_spread": "chroma_weighted_circular_variance",
    "attr.color.contrast": "lightness_p95_minus_p5",
    "attr.color.palette_size": "oklab_kmeans8_area3_de008_count",
    "attr.space.emptiness": "dominant_color_de004_share",
    "attr.form.density": "sobel_magnitude_over_008_share",
    "attr.form.straightness": "orientation_energy_0_90_pm10",
    "attr.form.coarseness": "gradient_energy_ratio_eighth_res",
    "attr.composition.symmetry": "one_minus_mirror_abs_diff_64",
    "attr.texture.grain": "residual_std_gauss15_no_edges",
}

LONG_SIDE = 512
KMEANS_SAMPLE = 16384
EDGE_THRESHOLD = 0.08
PALETTE_K = 8


@dataclass(frozen=True)
class Measurement:
    values: dict[str, float]
    palette: NDArray[np.float64]  # (8, 4): L, a, b, 면적 비율. 면적이 큰 순서


def load_rgb(image: Image.Image) -> NDArray[np.float64]:
    """긴 변을 512로 줄인 sRGB(0~1) 배열."""
    img = image.convert("RGB")
    w, h = img.size
    scale = LONG_SIDE / max(w, h)
    if scale < 1.0:
        img = img.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.Resampling.LANCZOS)
    return np.asarray(img, dtype=np.float64) / 255.0


def _sobel_magnitude(
    lum: NDArray[np.float64],
) -> tuple[NDArray[np.float64], NDArray[np.float64], NDArray[np.float64]]:
    # 소벨 가중치 합(4)으로 나눠, 밝기 차 ΔL 계단의 크기가 ΔL이 되게 맞춘다
    gx = ndimage.sobel(lum, axis=1, mode="reflect") / 4.0
    gy = ndimage.sobel(lum, axis=0, mode="reflect") / 4.0
    return np.hypot(gx, gy), gx, gy


def _sample_rows(n: int, k: int) -> NDArray[np.int64]:
    if n <= k:
        return np.arange(n)
    return np.linspace(0, n - 1, k).round().astype(np.int64)


def measure_array(rgb: NDArray[np.float64]) -> Measurement:
    lab = srgb_to_oklab(rgb)
    lch = oklab_to_oklch(lab)
    lum = lab[..., 0]
    chroma = lch[..., 1]
    hue = np.radians(lch[..., 2])
    flat_lab = lab.reshape(-1, 3)

    values: dict[str, float] = {}
    values["attr.color.lightness"] = float(lum.mean())
    values["attr.color.chroma"] = float(chroma.mean())

    wsum = float(chroma.sum())
    if wsum < 1e-6:
        values["attr.color.warmth"] = 0.0
        values["attr.color.hue_spread"] = 0.0
    else:
        values["attr.color.warmth"] = float((chroma * np.cos(hue - np.radians(50.0))).sum() / wsum)
        resultant = np.hypot((chroma * np.cos(hue)).sum(), (chroma * np.sin(hue)).sum()) / wsum
        values["attr.color.hue_spread"] = float(1.0 - resultant)

    values["attr.color.contrast"] = float(np.percentile(lum, 95) - np.percentile(lum, 5))

    sample = flat_lab[_sample_rows(flat_lab.shape[0], KMEANS_SAMPLE)]
    centers, area, _ = weighted_kmeans(sample, PALETTE_K, seed=0)
    accepted: list[NDArray[np.float64]] = []
    for c, a in zip(centers, area, strict=True):
        if a < 0.03:
            continue
        if all(np.linalg.norm(c - other) >= 0.08 for other in accepted):
            accepted.append(c)
    values["attr.color.palette_size"] = float(len(accepted))

    dominant = centers[0]
    de = np.linalg.norm(flat_lab - dominant, axis=1)
    values["attr.space.emptiness"] = float((de < 0.04).mean())

    mag, gx, gy = _sobel_magnitude(lum)
    edges = mag > EDGE_THRESHOLD
    values["attr.form.density"] = float(edges.mean())

    if edges.sum() >= 16:
        theta = np.degrees(np.arctan2(gy[edges], gx[edges])) % 180.0
        e = mag[edges] ** 2
        near = (theta <= 10.0) | (theta >= 170.0) | (np.abs(theta - 90.0) <= 10.0)
        values["attr.form.straightness"] = float(e[near].sum() / e.sum())
    else:
        # 윤곽이 거의 없으면 방향을 말할 수 없으므로 무작위 방향의 기댓값(40/180)을 쓴다
        values["attr.form.straightness"] = 40.0 / 180.0

    full_energy = float((mag**2).mean())
    h, w = lum.shape
    h8, w8 = max(2, h // 8), max(2, w // 8)
    small = np.asarray(
        Image.fromarray(lum.astype(np.float32)).resize((w8, h8), Image.Resampling.BOX), dtype=np.float64
    )
    small_mag, _, _ = _sobel_magnitude(small)
    small_energy = float((small_mag**2).mean())
    values["attr.form.coarseness"] = float(small_energy / full_energy) if full_energy > 1e-9 else 0.0

    l64 = np.asarray(
        Image.fromarray(lum.astype(np.float32)).resize((64, 64), Image.Resampling.BOX), dtype=np.float64
    )
    values["attr.composition.symmetry"] = float(1.0 - np.abs(l64 - l64[:, ::-1]).mean())

    blurred = ndimage.gaussian_filter(lum, sigma=1.5, mode="reflect")
    resid = lum - blurred
    bmag, _, _ = _sobel_magnitude(blurred)
    keep = bmag <= 0.05
    values["attr.texture.grain"] = float(resid[keep].std()) if keep.sum() >= 16 else float(resid.std())

    palette = np.zeros((PALETTE_K, 4))
    palette[: len(centers), :3] = centers
    palette[: len(centers), 3] = area
    return Measurement(values=values, palette=palette)


def measure_image(image: Image.Image) -> Measurement:
    return measure_array(load_rgb(image))
