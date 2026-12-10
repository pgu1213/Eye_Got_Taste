"""가상 사용자 시뮬레이터 (구현 명세 W10). 서비스와 같은 engine/ 코드를 그대로 부른다.

가상 사용자는 정답을 가진다: 풀에서 고른 이미지 1~3장을 중심으로 한 취향 영역
(중심과의 보정 유사도가 군집 임계값 이상인 이미지), 싫어하는 속성 0~2개,
평가 잡음(표준편차 0.5), 건너뛰기 확률 5%.

이 기본 사용자는 엔진과 같은 유사도·임계값으로 영역을 정하므로 엔진에 유리하다.
속성으로 취향을 정한 사용자, 점수가 매겨진 사용자, 척도 습관이 다른 사용자는
eval/simulator/kinds.py에 있다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np
from numpy.typing import NDArray

from engine.config import EngineConfig
from engine.release import Release
from engine.select import eligible_mask, seen_rows
from engine.session import analyze, compute_next
from engine.types import NextItem, PairChoice, Response, SessionContext

Policy = Literal["engine", "random", "similarity"]


@dataclass
class VirtualUser:
    centers: list[int]
    regions: list[set[int]]
    dislike_attrs: list[int]
    noise: float = 0.5
    skip_prob: float = 0.05
    seed: int = 0
    # 점수형 사용자: 참조마다 속마음 점수(−2~+2 근처). 있으면 영역 대신 이것으로 평가한다
    utility: NDArray[np.float64] | None = None
    # 척도 습관: 평가 = shift + squeeze × 속마음 + 잡음
    shift: float = 0.0
    squeeze: float = 1.0
    rng: np.random.Generator = field(init=False)

    def __post_init__(self) -> None:
        self.rng = np.random.default_rng(self.seed + 7919)

    def region_of(self, row: int) -> int | None:
        for i, r in enumerate(self.regions):
            if row in r:
                return i
        return None

    def rate(self, release: Release, row: int) -> int | None:
        if self.skip_prob > 0 and self.rng.random() < self.skip_prob:
            return None
        if self.utility is not None:
            base = float(self.utility[row])
        elif self.region_of(row) is not None:
            base = 2.0
        elif any(
            not np.isnan(release.attributes[row, k]) and release.attributes[row, k] >= 0.8
            for k in self.dislike_attrs
        ):
            base = -2.0
        else:
            base = 0.0
        noisy = (
            self.shift + self.squeeze * base + (self.rng.normal(0.0, self.noise) if self.noise > 0 else 0.0)
        )
        return int(np.clip(np.round(noisy), -2, 2))

    def _value(self, release: Release, row: int) -> float:
        if self.utility is not None:
            return float(self.utility[row])
        if self.region_of(row) is not None:
            return 2.0
        if any(
            not np.isnan(release.attributes[row, k]) and release.attributes[row, k] >= 0.8
            for k in self.dislike_attrs
        ):
            return -2.0
        return 0.0

    def choose_pair(self, release: Release, item: NextItem) -> PairChoice:
        """두 이미지의 속마음 점수(잡음 포함)로 고른다. 차이가 작으면 둘 다 좋음/별로/모르겠음."""
        p = item.pair
        assert p is not None
        ra, rb = release.ref_index[p.a], release.ref_index[p.b]
        va = self._value(release, ra) + (self.rng.normal(0.0, self.noise) if self.noise > 0 else 0.0)
        vb = self._value(release, rb) + (self.rng.normal(0.0, self.noise) if self.noise > 0 else 0.0)
        if va - vb > 1.0:
            return "a"
        if vb - va > 1.0:
            return "b"
        if min(va, vb) >= 1.0:
            return "both"
        if max(va, vb) <= -1.0:
            return "neither"
        return "unsure"


def make_user(
    release: Release,
    config: EngineConfig,
    seed: int,
    n_regions: int | None = None,
    noise: float = 0.5,
    skip: float = 0.05,
) -> VirtualUser:
    rng = np.random.default_rng(seed)
    threshold = release.cluster_threshold(config.cluster_percentile)
    sim = release.sim64()
    n = len(release.references)
    k = n_regions if n_regions is not None else int(rng.integers(1, 4))
    centers: list[int] = []
    regions: list[set[int]] = []
    tries = 0
    while len(centers) < k and tries < 200:
        tries += 1
        c = int(rng.integers(n))
        region = set(np.nonzero(sim[c] >= threshold)[0].tolist()) | {c}
        if len(region) < 4:
            continue
        if any(region & r for r in regions):
            continue
        centers.append(c)
        regions.append(region)
    measured = [i for i, a in enumerate(release.attribute_infos) if a.tier == "M"]
    nd = int(rng.integers(0, 3))
    dislikes = (
        [int(x) for x in rng.choice(measured, size=min(nd, len(measured)), replace=False)] if measured else []
    )
    return VirtualUser(
        centers=centers, regions=regions, dislike_attrs=dislikes, noise=noise, skip_prob=skip, seed=seed
    )


def _random_next(
    release: Release, responses: list[Response], ctx: SessionContext, rng: np.random.Generator
) -> int | None:
    mask = eligible_mask(release, ctx, seen_rows(release, responses))
    idx = np.nonzero(mask)[0]
    return None if len(idx) == 0 else int(rng.choice(idx))


def _similarity_next(
    release: Release,
    responses: list[Response],
    ctx: SessionContext,
    liked: list[int],
    rng: np.random.Generator,
) -> int | None:
    """단순 기준선: 좋아요가 있으면 그와 가장 비슷한 것, 없으면 무작위."""
    mask = eligible_mask(release, ctx, seen_rows(release, responses))
    if not mask.any():
        return None
    if not liked:
        return _random_next(release, responses, ctx, rng)
    score = release.sim64()[:, liked].max(axis=1)
    return int(np.argmax(np.where(mask, score, -np.inf)))


def found_regions(
    release: Release, user: VirtualUser, responses: list[Response], config: EngineConfig
) -> int:
    """영역을 '찾았다' = 그 영역 이미지가 과반인 군집(3장 이상)이 있다."""
    a = analyze(release, responses, config)
    found = set()
    for g in a.like_groups:
        if len(g.rows) < config.cluster_min_size:
            continue
        regs = [user.region_of(r) for r in g.rows]
        for ri in range(len(user.regions)):
            if sum(1 for x in regs if x == ri) * 2 > len(g.rows):
                found.add(ri)
    return len(found)


@dataclass
class SessionResult:
    responses: list[Response]
    ratings_to_find_all: int | None
    finish_recommended_at: int | None


def run_session(
    release: Release,
    user: VirtualUser,
    config: EngineConfig,
    *,
    policy: Policy = "engine",
    max_ratings: int = 80,
    seed: int = 0,
    track_found: bool = True,
    exclude: tuple[str, ...] = (),
) -> SessionResult:
    """exclude: 이 세션에서 절대 보여 주지 않을 참조(고정 검증 이미지)."""
    from engine.session import guidance

    ctx = SessionContext(
        session_id=f"sim-{seed}",
        seed_set=seed % max(1, len(release.seeds)),
        excluded_reference_ids=frozenset(exclude),
    )
    rng = np.random.default_rng(seed + 104729)
    responses: list[Response] = []
    found_at: int | None = None
    finish_at: int | None = None
    ratings = 0
    step = 0
    while ratings < max_ratings and step < max_ratings * 3:
        step += 1
        a = analyze(release, responses, config)
        if policy == "engine":
            item = compute_next(release, responses, config, ctx, a)
            if item.kind == "done":
                break
            if item.kind == "pair":
                responses.append(
                    Response(
                        id=f"r{step}",
                        kind="pair",
                        pair_id=item.pair.id if item.pair else None,
                        choice=user.choose_pair(release, item),
                        slot="pair",
                    )
                )  # type: ignore[arg-type]
                continue
            row = release.ref_index[item.reference_id or ""]
            slot = item.slot
        else:
            row_opt = (
                _random_next(release, responses, ctx, rng)
                if policy == "random"
                else _similarity_next(release, responses, ctx, a.liked, rng)
            )
            if row_opt is None:
                break
            row, slot = row_opt, "fit"
        rid = release.references[row].id
        rating = user.rate(release, row)
        if rating is None:
            responses.append(Response(id=f"r{step}", kind="skip", reference_id=rid, slot=slot))  # type: ignore[arg-type]
            continue
        reasons: tuple[tuple[str, str], ...] = ()
        if rating >= 2 and policy == "engine":
            chips = release.chips.get(rid, ())
            if chips:
                reasons = ((chips[0].attribute, chips[0].pole),)
        responses.append(
            Response(
                id=f"r{step}", kind="rating", reference_id=rid, rating=rating, reasons=reasons, slot=slot
            )
        )  # type: ignore[arg-type]
        ratings += 1
        if (
            track_found
            and found_at is None
            and found_regions(release, user, responses, config) >= len(user.regions)
        ):
            found_at = ratings
        if policy == "engine" and finish_at is None and ratings >= config.finish_min_ratings:
            g = guidance(release, responses, config, ctx, with_stability=False)
            if g.finish_recommended:
                finish_at = ratings
        if found_at is not None and not track_found:
            break
    return SessionResult(responses=responses, ratings_to_find_all=found_at, finish_recommended_at=finish_at)


def adjusted_rand(labels_a: NDArray[np.int64], labels_b: NDArray[np.int64]) -> float:
    def comb(x: Any, k: int = 2) -> NDArray[np.float64]:
        x = np.asarray(x, dtype=np.float64)
        return x * (x - 1) / 2.0

    a_vals, a_inv = np.unique(labels_a, return_inverse=True)
    b_vals, b_inv = np.unique(labels_b, return_inverse=True)
    table = np.zeros((len(a_vals), len(b_vals)))
    np.add.at(table, (a_inv, b_inv), 1)
    sum_comb = comb(table, 2).sum()
    a_comb = comb(table.sum(axis=1), 2).sum()
    b_comb = comb(table.sum(axis=0), 2).sum()
    total = float(comb(len(labels_a), 2))
    if total == 0:
        return 1.0
    expected = a_comb * b_comb / total
    maximum = (a_comb + b_comb) / 2
    if maximum == expected:
        return 1.0
    return float((sum_comb - expected) / (maximum - expected))


def cluster_quality(
    release: Release, user: VirtualUser, responses: list[Response], config: EngineConfig
) -> dict[str, float]:
    """(조정 랜드 지수, 섞인 군집 비율). 좋아요 이미지만 대상."""
    a = analyze(release, responses, config)
    if not a.liked:
        return {"ari": 0.0, "mixing": 0.0}
    truth = np.array([(user.region_of(r) if user.region_of(r) is not None else -1) for r in a.liked])
    pred_map = {}
    for gi, g in enumerate(a.like_groups):
        for r in g.rows:
            pred_map[r] = gi
    pred = np.array([pred_map.get(r, -1) for r in a.liked])
    big = [g for g in a.like_groups if len(g.rows) >= config.cluster_min_size]
    mixed = 0
    for g in big:
        regs = [user.region_of(r) for r in g.rows if user.region_of(r) is not None]
        if not regs:
            continue
        counts = np.asarray(np.bincount(np.array(regs, dtype=np.int64), minlength=len(user.regions)))
        if counts.sum() > 0 and (counts.sum() - counts.max()) / len(g.rows) > 0.10:
            mixed += 1
    return {"ari": adjusted_rand(truth, pred), "mixing": mixed / len(big) if big else 0.0}
