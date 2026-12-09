"""엔진 설정. 값은 eval/preregistered.yaml의 engine 항목과 같아야 한다.

기본값은 잠정값이며 W10 시뮬레이터가 확정한다. 값을 바꾸면 version도 올린다.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field

DEFAULT_SLOT_CYCLE: tuple[str, ...] = ("fit", "info", "novel", "fit", "info", "diverse", "fit", "novel")


@dataclass(frozen=True)
class EngineConfig:
    version: str = "0.1.0"
    # 선호 모델 (가우시안 과정)
    length_scale: float = 0.35
    attr_gamma: float = 0.5
    noise_var: float = 0.3
    reason_saturation: float = 3.0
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
        return d


DEFAULT_CONFIG = EngineConfig()
