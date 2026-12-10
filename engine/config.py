"""엔진 설정. 값은 eval/preregistered.yaml의 engine 항목과 같아야 한다.

기본값은 잠정값이며 W10 시뮬레이터가 확정한다. 값을 바꾸면 version도 올린다.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field

DEFAULT_SLOT_CYCLE: tuple[str, ...] = ("fit", "fit", "info", "fit", "novel", "fit", "diverse", "fit")


@dataclass(frozen=True)
class EngineConfig:
    version: str = "0.6.0"
    # 선호 모델 (가우시안 과정)
    length_scale: float = 0.35
    attr_gamma: float = 0.5
    noise_var: float = 0.3
    reason_saturation: float = 3.0
    # 척도 보정: raw(평가/2), center(세션 평균 빼기), rank(세션 안 순서의 정규 점수)
    rating_transform: str = "center"
    rating_prior_n: float = 5.0
    rating_rank_scale: float = 0.6
    # 비교 응답을 선호 모델 관측으로 (차이 관측과 둘 다 좋음/별로의 점 관측)
    pair_observations: bool = True
    pair_diff: float = 0.5
    pair_point: float = 0.5
    pair_noise: float = 0.3
    # 좋아요 판정: fixed(+1 이상), relative(평가 중앙값이 +1 이상인 후한 사람은 +2만 좋아요)
    like_rule: str = "relative"
    like_rule_min_ratings: int = 10
    # 속성 항 고르기 (하나 빼고 맞히기 오차로). attr_kernels를 비우면 끔
    attr_kernels: tuple[str, ...] = ("lin:0.25", "lin:0.5", "lin:1.0", "rbf:0.3", "rbf:0.5", "rbf:0.8")
    attr_select_min_ratings: int = 10
    attr_select_margin: float = 0.02
    # 선택
    seed_count: int = 12
    slot_cycle: tuple[str, ...] = field(default=DEFAULT_SLOT_CYCLE)
    novel_min_mu: float = -0.3
    # 비교 쌍
    pair_start_after: int = 16
    pair_every: int = 6
    pair_max: int = 6
    # 중간 결과와 마무리
    interim_min_ratings: int = 20
    interim_min_likes: int = 6
    interim_every: int = 10
    finish_min_ratings: int = 30
    finish_info_share: float = 0.01
    finish_stability: float = 0.75
    rating_limit: int = 80
    # 군집
    cluster_percentile: float = 85.0
    cluster_min_size: int = 3
    bootstrap_rounds: int = 200
    strong_min_size: int = 6
    strong_min_stability: float = 0.75
    strong_min_mean_rating: float = 1.5
    medium_min_size: int = 4
    medium_min_stability: float = 0.6
    # 군집 설명
    describe_min_effect: float = 0.2
    describe_min_agree: float = 0.7
    describe_max_attributes: int = 5
    describe_min_values: int = 3
    style_min_share: float = 0.4
    style_min_count: int = 3
    # 버전 대응
    match_jaccard: float = 0.3

    def fingerprint(self) -> str:
        data = json.dumps(asdict(self), sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(data.encode("utf-8")).hexdigest()[:12]

    def to_dict(self) -> dict[str, object]:
        d = asdict(self)
        d["slot_cycle"] = list(self.slot_cycle)
        d["attr_kernels"] = list(self.attr_kernels)
        return d


DEFAULT_CONFIG = EngineConfig()
