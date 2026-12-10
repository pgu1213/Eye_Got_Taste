"""GP 말고 다른 선호 모델 (실험 1). 같은 응답을 받아 모든 참조의 점수를 낸다.

검토 문서의 가설: 평가 30개 안팎이면 강하게 정규화한 단순 모델이 GP만큼 맞힐 수 있다.

- ridge_style / ridge_attr / ridge_both: 릿지 회귀. 특징은 양식 벡터(48차원), 계측 속성(12개), 둘 다.
  비교 응답은 '고른 쪽 특징 − 다른 쪽 특징 → +0.5' 행으로 넣는다(선형 브래들리-테리와 같은 꼴).
  정규화 세기는 하나 빼고 맞히기(닫힌 식)로 {0.1, 1, 10, 100} 중 고른다.
- rocchio: 좋아한 양식 벡터 평균 − 0.5 × 싫어한 평균 방향과의 내적.
- knn: 보정 유사도로 가장 가까운 평가 7장의 가중 평균.
- logit: 양식+속성 로지스틱 회귀로 '좋아요일 확률'.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
from numpy.typing import NDArray

from engine.config import EngineConfig
from engine.preference import observations, pair_observations
from engine.release import Release
from engine.session import effective_ratings, like_thresholds
from engine.types import Response

ALPHAS: tuple[float, ...] = (0.1, 1.0, 10.0, 100.0)


def features(release: Release, which: str) -> NDArray[np.float64]:
    key = f"feat:{which}"
    cache = release._cache  # noqa: SLF001 (실험용 캐시)
    if key not in cache:
        style = release.style.astype(np.float64)
        attr = release.centered_attributes()[:, release.measured_columns()]
        attr = attr / (attr.std(axis=0, keepdims=True) + 1e-9) / np.sqrt(attr.shape[1])
        if which == "style":
            f = style
        elif which == "attr":
            f = attr
        elif which == "both":
            f = np.concatenate([style, attr], axis=1)
        else:
            raise ValueError(which)
        cache[key] = f
    return cache[key]


def _design(
    release: Release, responses: list[Response], config: EngineConfig, f: NDArray[np.float64]
) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    rows, y = observations(release, responses, config)
    diffs, points = pair_observations(release, responses, set(rows.tolist()), config)
    xs = [f[rows]]
    ys = [y]
    if points:
        xs.append(f[[r for r, _ in points]])
        ys.append(np.array([v for _, v in points]))
    if diffs:
        xs.append(f[[a for a, _, _ in diffs]] - f[[b for _, b, _ in diffs]])
        ys.append(np.array([v for _, _, v in diffs]))
    return np.concatenate(xs, axis=0), np.concatenate(ys)


def ridge_fit(x: NDArray[np.float64], y: NDArray[np.float64]) -> NDArray[np.float64]:
    """하나 빼고 맞히기로 세기를 고른 릿지 계수 (절편 없음: y는 이미 세션 평균을 뺀 값)."""
    best: tuple[float, NDArray[np.float64]] | None = None
    for a in ALPHAS:
        # 표본이 특징보다 적으므로 이중형으로 푼다: w = Xᵀ (XXᵀ + aI)⁻¹ y
        g = x @ x.T
        inv = np.linalg.inv(g + a * np.eye(len(y)))
        alpha = inv @ y
        loo = alpha / np.diag(inv)
        err = float(np.mean(loo * loo))
        if best is None or err < best[0]:
            best = (err, x.T @ alpha)
    assert best is not None
    return best[1]


def ridge_scorer(which: str) -> Callable[[Release, list[Response], EngineConfig], NDArray[np.float64]]:
    def score(release: Release, responses: list[Response], config: EngineConfig) -> NDArray[np.float64]:
        f = features(release, which)
        x, y = _design(release, responses, config, f)
        if len(y) == 0:
            return np.zeros(len(release.references))
        return f @ ridge_fit(x, y)

    return score


def _liked_disliked(
    release: Release, responses: list[Response], config: EngineConfig
) -> tuple[list[int], list[int]]:
    ratings = effective_ratings(release, responses)
    up, down = like_thresholds(ratings, config)
    liked = [r for r, (v, _) in ratings.items() if v >= up]
    disliked = [r for r, (v, _) in ratings.items() if v <= down]
    return liked, disliked


def rocchio(release: Release, responses: list[Response], config: EngineConfig) -> NDArray[np.float64]:
    f = release.style.astype(np.float64)
    liked, disliked = _liked_disliked(release, responses, config)
    v = np.zeros(f.shape[1])
    if liked:
        v += f[liked].mean(axis=0)
    if disliked:
        v -= 0.5 * f[disliked].mean(axis=0)
    return f @ v


def knn(release: Release, responses: list[Response], config: EngineConfig, k: int = 7) -> NDArray[np.float64]:
    rows, y = observations(release, responses, config)
    if len(rows) == 0:
        return np.zeros(len(release.references))
    s = release.sim64()[:, rows]
    kk = min(k, len(rows))
    idx = np.argpartition(-s, kk - 1, axis=1)[:, :kk]
    w = np.take_along_axis(s, idx, axis=1)
    w = np.exp(w - w.max(axis=1, keepdims=True))
    return (w * y[idx]).sum(axis=1) / w.sum(axis=1)


def logit(release: Release, responses: list[Response], config: EngineConfig) -> NDArray[np.float64]:
    from sklearn.linear_model import LogisticRegression  # type: ignore[import-untyped]

    f = features(release, "both")
    liked, disliked = _liked_disliked(release, responses, config)
    rows, _ = observations(release, responses, config)
    lab = np.array([1 if r in set(liked) else 0 for r in rows.tolist()])
    if len(rows) == 0 or lab.min() == lab.max():
        return np.zeros(len(release.references))
    clf = LogisticRegression(C=1.0, max_iter=1000).fit(f[rows], lab)
    return np.asarray(clf.decision_function(f), dtype=np.float64)


MODEL_SCORERS: dict[str, Callable[[Release, list[Response], EngineConfig], NDArray[np.float64]]] = {
    "ridge_style": ridge_scorer("style"),
    "ridge_attr": ridge_scorer("attr"),
    "ridge_both": ridge_scorer("both"),
    "rocchio": rocchio,
    "knn": knn,
    "logit": logit,
}
