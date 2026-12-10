"""스타일 공간 만들기 (구현 명세 W3의 3~6단계).

입력 임베딩(CSD, SigLIP 2, 또는 견본용 손 특징)을 받아
결합 → 분야 방향 제거 → PCA 48차원 → 단위 길이 → CSLS 보정 유사도를 만든다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
from numpy.typing import NDArray
from scipy import ndimage
from sklearn.decomposition import PCA
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import StratifiedKFold, cross_val_score

from engine.color import srgb_to_oklab
from pipeline.measure import load_rgb

DIM = 48
CSLS_K = 10
MAX_REMOVAL_ROUNDS = 3


def _unit(x: NDArray[np.float64]) -> NDArray[np.float64]:
    n = np.linalg.norm(x, axis=1, keepdims=True)
    n[n == 0] = 1.0
    return x / n


def prepare_block(x: NDArray[np.float64], weight: float) -> NDArray[np.float64]:
    """평균을 빼고 길이를 1로 맞춘 뒤 가중치를 곱한다."""
    x = np.asarray(x, dtype=np.float64)
    return _unit(x - x.mean(axis=0, keepdims=True)) * weight


def combine(blocks: list[tuple[NDArray[np.float64], float]]) -> NDArray[np.float64]:
    return np.concatenate([prepare_block(x, w) for x, w in blocks], axis=1)


def handcrafted_features(image: Any) -> NDArray[np.float64]:
    """견본 릴리스와 모델이 없을 때를 위한 손 특징.

    OKLab 색 히스토그램(4×4×4), 기울기 방향 히스토그램(8), 다중 해상도 윤곽 에너지(3).
    """
    rgb = load_rgb(image)
    lab = srgb_to_oklab(rgb).reshape(-1, 3)
    lb = np.clip((lab[:, 0] * 4).astype(int), 0, 3)
    ab = np.clip(((lab[:, 1] + 0.2) / 0.4 * 4).astype(int), 0, 3)
    bb = np.clip(((lab[:, 2] + 0.2) / 0.4 * 4).astype(int), 0, 3)
    hist = np.bincount(lb * 16 + ab * 4 + bb, minlength=64).astype(np.float64)
    hist = np.sqrt(hist / hist.sum())
    lum = srgb_to_oklab(rgb)[..., 0]
    gx = ndimage.sobel(lum, axis=1) / 4.0
    gy = ndimage.sobel(lum, axis=0) / 4.0
    mag = np.hypot(gx, gy)
    theta = np.degrees(np.arctan2(gy, gx)) % 180.0
    obins = np.clip((theta / 22.5).astype(int), 0, 7)
    ohist = np.bincount(obins.ravel(), weights=mag.ravel(), minlength=8)
    ohist = ohist / max(ohist.sum(), 1e-9)
    energies = []
    for f in (1, 4, 16):
        small = lum[::f, ::f]
        sg = np.hypot(ndimage.sobel(small, axis=1), ndimage.sobel(small, axis=0)) / 4.0
        energies.append(float((sg > 0.08).mean()))
    sym = float(1.0 - np.abs(lum - lum[:, ::-1]).mean())
    return np.concatenate([hist, ohist * 2.0, np.array(energies) * 2.0, [sym]])


def domain_accuracy(x: NDArray[np.float64], strata: NDArray[np.str_], seed: int = 0) -> tuple[float, float]:
    """(5겹 교차검증 갈래 분류 정확도, 기회 수준)."""
    labels, counts = np.unique(strata, return_counts=True)
    chance = float(counts.max() / counts.sum())
    folds = int(min(5, counts.min()))
    if len(labels) < 2 or folds < 2:
        return chance, chance
    clf = LogisticRegression(max_iter=2000, C=1.0)
    cv = StratifiedKFold(n_splits=folds, shuffle=True, random_state=seed)
    acc = float(cross_val_score(clf, x, strata, cv=cv).mean())
    return acc, chance


def style_purity(x: NDArray[np.float64], style_terms: list[tuple[str, ...]], k: int = 10) -> float | None:
    """기관 양식 용어 기준 이웃 순도: 가까운 10장 중 같은 양식 용어를 가진 비율의 평균."""
    has = [i for i, t in enumerate(style_terms) if t]
    if len(has) < 2:
        return None
    xu = _unit(x)
    cos = xu @ xu.T
    np.fill_diagonal(cos, -np.inf)
    scores = []
    for i in has:
        nn = np.argsort(-cos[i], kind="stable")[:k]
        mine = set(style_terms[i])
        scores.append(float(np.mean([bool(mine & set(style_terms[j])) for j in nn])))
    return float(np.mean(scores))


def remove_domain(
    x: NDArray[np.float64],
    strata: NDArray[np.str_],
    style_terms: list[tuple[str, ...]],
    rounds: int | None = None,
) -> tuple[NDArray[np.float64], dict[str, Any]]:
    """갈래 판별 방향을 투영으로 지운다. 최대 3회, 기회 수준+10%p 이하면 멈추고 순도가 10% 넘게 떨어지면 되돌린다.

    rounds를 주면 멈춤과 되돌림 없이 정확히 그 횟수만 지운다(KB 0.5.0은 2회로 고정).
    """
    acc0, chance = domain_accuracy(x, strata)
    pur0 = style_purity(x, style_terms)
    history: list[dict[str, Any]] = [{"round": 0, "domain_accuracy": acc0, "style_purity": pur0}]
    current = x.copy()
    labels = np.unique(strata)
    for rnd in range(1, (rounds or MAX_REMOVAL_ROUNDS) + 1):
        acc, _ = domain_accuracy(current, strata)
        if rounds is None and acc <= chance + 0.10:
            break
        clf = LogisticRegression(max_iter=2000, C=1.0).fit(current, strata)
        w = clf.coef_ if len(labels) > 2 else clf.coef_.reshape(1, -1)
        q, _ = np.linalg.qr(w.T)
        candidate = current - (current @ q) @ q.T
        pur = style_purity(candidate, style_terms)
        acc_new, _ = domain_accuracy(candidate, strata)
        history.append({"round": rnd, "domain_accuracy": acc_new, "style_purity": pur})
        if rounds is None and pur0 is not None and pur is not None and pur < pur0 * 0.9:
            history[-1]["reverted"] = True
            break
        current = candidate
    acc_final, _ = domain_accuracy(current, strata)
    pur_final = style_purity(current, style_terms)
    return current, {
        "domain_accuracy_before": acc0,
        "domain_accuracy_after": acc_final,
        "domain_chance": chance,
        "style_purity_before": pur0,
        "style_purity_after": pur_final,
        "removal_history": history,
        "removal_rounds_fixed": rounds,
    }


def csls(style: NDArray[np.float64], k: int = CSLS_K) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """sim(a,b) = 2·cos(a,b) − r(a) − r(b). r(x)는 가장 가까운 k장의 평균 코사인."""
    cos = style @ style.T
    c = cos.copy()
    np.fill_diagonal(c, -np.inf)
    kk = min(k, c.shape[0] - 1)
    r = np.sort(c, axis=1)[:, -kk:].mean(axis=1)
    sim = 2.0 * cos - r[:, None] - r[None, :]
    return sim, cos


def hubness(score: NDArray[np.float64], k: int = 10) -> float:
    """각 이미지가 남의 k-이웃에 등장한 횟수의 왜도."""
    s = score.copy()
    np.fill_diagonal(s, -np.inf)
    kk = min(k, s.shape[0] - 1)
    nn = np.argsort(-s, axis=1, kind="stable")[:, :kk]
    counts = np.bincount(nn.ravel(), minlength=s.shape[0]).astype(np.float64)
    m, sd = counts.mean(), counts.std()
    if sd == 0:
        return 0.0
    return float(np.mean(((counts - m) / sd) ** 3))


@dataclass
class StyleSpace:
    style: NDArray[np.float64]
    sim: NDArray[np.float64]
    metrics: dict[str, Any] = field(default_factory=dict)


def build_style_space(
    combined: NDArray[np.float64],
    strata: NDArray[np.str_],
    style_terms: list[tuple[str, ...]],
    *,
    dim: int = DIM,
    domain_rounds: int | None = None,
) -> StyleSpace:
    x, metrics = remove_domain(combined, strata, style_terms, rounds=domain_rounds)
    n_comp = int(min(dim, x.shape[0] - 1, x.shape[1]))
    pca = PCA(n_components=n_comp, svd_solver="full", random_state=0)
    z = pca.fit_transform(x)
    # 부호를 고정해 같은 입력이면 같은 결과가 나오게 한다
    signs = np.sign(z[np.argmax(np.abs(z), axis=0), np.arange(n_comp)])
    signs[signs == 0] = 1.0
    z = z * signs
    if n_comp < dim:
        z = np.concatenate([z, np.zeros((z.shape[0], dim - n_comp))], axis=1)
    style = _unit(z)
    sim, cos = csls(style)
    metrics["pca_explained_variance"] = float(np.sum(pca.explained_variance_ratio_))
    metrics["hubness_before"] = hubness(cos)
    metrics["hubness_after"] = hubness(sim)
    return StyleSpace(style=style, sim=sim, metrics=metrics)
