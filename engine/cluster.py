"""복수 취향 군집 (구현 명세 9장).

평균 연결 계층 군집을 보정 유사도(sim.npy)로 만들고, 풀 전체 쌍 유사도의 85백분위 높이에서 자른다.
가중치(+2는 2, +1은 1)는 항목을 가중치만큼 복제해 평균 연결에 반영한다(복제 UPGMA = 가중 UPGMA).
군집끼리는 어떤 경우에도 합치거나 평균하지 않는다.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray
from scipy.cluster.hierarchy import linkage
from scipy.spatial.distance import squareform

from engine.config import EngineConfig
from engine.release import Release


@dataclass(frozen=True)
class Group:
    rows: tuple[int, ...]  # 릴리스 행 번호 (오름차순)
    weights: tuple[float, ...]


def _cut(z: NDArray[np.float64], n: int, height: float) -> list[int]:
    """연결 행렬을 높이 height 이하의 합치기만 적용해 자른다 (fcluster의 distance 기준과 같음)."""
    parent = list(range(2 * n - 1))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(z.shape[0]):
        if z[i, 2] <= height + 1e-12:
            a, b = int(z[i, 0]), int(z[i, 1])
            parent[find(a)] = n + i
            parent[find(b)] = n + i
    return [find(i) for i in range(n)]


def _groups_from_items(
    sim: NDArray[np.float64], rows: list[int], counts: list[int], threshold: float
) -> list[list[int]]:
    """rows[i]를 counts[i]번 복제해 평균 연결로 묶고, 행 번호 묶음 목록을 돌려준다."""
    if len(rows) == 0:
        return []
    if len(rows) == 1:
        return [[rows[0]]]
    expanded = [i for i, c in enumerate(counts) for _ in range(c)]
    sub = sim[np.ix_([rows[i] for i in expanded], [rows[i] for i in expanded])]
    top = float(np.max(sub)) + 1.0
    dist = top - sub
    same = np.array(expanded)[:, None] == np.array(expanded)[None, :]
    dist[same] = 0.0
    dist = (dist + dist.T) / 2.0
    np.fill_diagonal(dist, 0.0)
    z = linkage(squareform(dist, checks=False), method="average")
    labels = _cut(z, len(expanded), top - threshold)
    groups: dict[int, set[int]] = {}
    for idx, lab in zip(expanded, labels, strict=True):
        groups.setdefault(int(lab), set()).add(rows[idx])
    out = [sorted(g) for g in groups.values()]
    out.sort(key=lambda g: g[0])
    return out


def cluster_rows(
    release: Release, rows: list[int], weights: list[float], config: EngineConfig
) -> list[Group]:
    threshold = release.cluster_threshold(config.cluster_percentile)
    order = sorted(range(len(rows)), key=lambda i: rows[i])
    rows_s = [rows[i] for i in order]
    w_s = [weights[i] for i in order]
    counts = [max(1, int(round(w))) for w in w_s]
    groups = _groups_from_items(release.sim64(), rows_s, counts, threshold)
    wmap = dict(zip(rows_s, w_s, strict=True))
    return [Group(rows=tuple(g), weights=tuple(wmap[r] for r in g)) for g in groups]


def seed_from(text: str) -> int:
    return int.from_bytes(hashlib.sha256(text.encode("utf-8")).digest()[:8], "little")


def stability(
    release: Release,
    rows: list[int],
    weights: list[float],
    groups: list[Group],
    config: EngineConfig,
    seed_text: str,
) -> list[float]:
    """복원 추출 200번으로 다시 군집했을 때, 각 군집과 가장 겹치는 묶음의 자카드 평균."""
    if not groups or not rows:
        return []
    threshold = release.cluster_threshold(config.cluster_percentile)
    rng = np.random.default_rng(seed_from(seed_text))
    n = len(rows)
    order = sorted(range(n), key=lambda i: rows[i])
    rows_s = np.array([rows[i] for i in order])
    w_s = np.array([max(1, int(round(weights[i]))) for i in order])
    sim = release.sim64()
    sums = np.zeros(len(groups))
    hits = np.zeros(len(groups))
    gsets = [set(g.rows) for g in groups]
    for _ in range(config.bootstrap_rounds):
        draw = rng.integers(0, n, size=n)
        mult = np.bincount(draw, minlength=n)
        present = np.nonzero(mult)[0]
        b_rows = rows_s[present].tolist()
        b_counts = (mult[present] * w_s[present]).tolist()
        b_groups = [set(g) for g in _groups_from_items(sim, b_rows, b_counts, threshold)]
        pset = set(b_rows)
        for gi, gs in enumerate(gsets):
            c = gs & pset
            if not c:
                continue
            best = max(len(c & bg) / len(c | bg) for bg in b_groups)
            sums[gi] += best
            hits[gi] += 1
    return [float(s / h) if h > 0 else 0.0 for s, h in zip(sums, hits, strict=True)]
