"""가중 k-평균. 결정적(고정 씨앗의 k-means++ 시작)이라 같은 입력이면 같은 결과가 나온다."""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray


def weighted_kmeans(
    x: NDArray[np.float64],
    k: int,
    weights: NDArray[np.float64] | None = None,
    *,
    seed: int = 0,
    iters: int = 30,
) -> tuple[NDArray[np.float64], NDArray[np.float64], NDArray[np.int64]]:
    """(중심, 중심별 가중 면적 비율, 점별 소속)을 돌려준다. 중심은 면적이 큰 순서."""
    x = np.asarray(x, dtype=np.float64)
    n = x.shape[0]
    w = np.ones(n) if weights is None else np.asarray(weights, dtype=np.float64)
    if n == 0:
        raise ValueError("빈 입력")
    k = max(1, min(k, n))
    rng = np.random.default_rng(seed)
    # k-means++ 시작점
    centers = np.empty((k, x.shape[1]))
    first = int(np.argmax(w)) if weights is not None else int(rng.integers(n))
    centers[0] = x[first]
    d2 = np.sum((x - centers[0]) ** 2, axis=1)
    for i in range(1, k):
        p = d2 * w
        total = p.sum()
        if total <= 0:
            centers[i:] = centers[0]
            break
        idx = int(rng.choice(n, p=p / total))
        centers[i] = x[idx]
        d2 = np.minimum(d2, np.sum((x - centers[i]) ** 2, axis=1))
    labels = np.zeros(n, dtype=np.int64)
    for _ in range(iters):
        dist = ((x[:, None, :] - centers[None, :, :]) ** 2).sum(axis=2)
        new_labels = np.argmin(dist, axis=1)
        new_centers = centers.copy()
        for j in range(k):
            m = new_labels == j
            ws = w[m].sum()
            if ws > 0:
                new_centers[j] = (x[m] * w[m, None]).sum(axis=0) / ws
        converged = np.array_equal(new_labels, labels) and np.allclose(new_centers, centers)
        labels, centers = new_labels, new_centers
        if converged:
            break
    area = np.array([w[labels == j].sum() for j in range(k)]) / w.sum()
    order = np.lexsort((np.arange(k), -area))
    remap = np.empty(k, dtype=np.int64)
    remap[order] = np.arange(k)
    return centers[order], area[order], remap[labels]
