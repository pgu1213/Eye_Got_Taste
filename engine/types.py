"""엔진의 입출력 데이터 클래스.

구현 명세 4장(릴리스)과 9장(엔진)의 계약을 코드로 옮긴 것이다.
엔진은 이 클래스와 넘파이 배열만 주고받는다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np
from numpy.typing import NDArray

Tier = Literal["M", "C", "A", "H"]
ConceptKind = Literal["attribute", "style", "technique", "perception", "composition", "domain"]
ConceptStatus = Literal["draft", "reviewed", "held"]
Pole = Literal["low", "high"]
Slot = Literal["seed", "fit", "info", "novel", "diverse", "pair", "focus"]
ResponseKind = Literal["rating", "skip", "pair"]
# both(둘 다 좋아요), neither(둘 다 별로예요), unsure(잘 모르겠어요)는 방향 정보가 없어 선호 계산에 쓰지 않는다
PairChoice = Literal["a", "b", "both", "neither", "unsure"]
EntryPath = Literal["new", "transfer", "deepen"]

STRATA: tuple[str, ...] = (
    "painting",
    "print",
    "drawing",
    "textile",
    "design",
    "architecture",
    "photograph",
    "poster_book",
    "interface",  # KB 0.4.0: 웹과 앱 화면 (디자인 시스템 캡처, WebSight)
    # "generated"(KB 0.5.0, Codex로 만든 추상 이미지)는 릴리스에서 바로 읽는다.
    # 합성 테스트 데이터가 이 목록을 돌려 쓰므로 여기에는 넣지 않는다.
)


@dataclass(frozen=True)
class Text:
    ko: str
    en: str

    def to_dict(self) -> dict[str, str]:
        return {"ko": self.ko, "en": self.en}

    @staticmethod
    def from_dict(d: dict[str, Any] | None) -> Text:
        d = d or {}
        return Text(ko=str(d.get("ko", "")), en=str(d.get("en", "")))


@dataclass(frozen=True)
class Concept:
    id: str
    kind: ConceptKind
    label: Text
    definition: Text
    status: ConceptStatus
    tier: Tier
    sources: tuple[dict[str, Any], ...]
    poles: dict[str, Text] | None = None
    chips: dict[str, Text] | None = None
    prompts: dict[str, tuple[str, ...]] | None = None
    aat_id: str | None = None
    wikidata_id: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def reviewed(self) -> bool:
        return self.status == "reviewed"


@dataclass(frozen=True)
class Relation:
    id: str
    type: str
    source: str
    target: str
    tier: str
    sources: tuple[dict[str, Any], ...]
    params: dict[str, Any] | None = None


@dataclass(frozen=True)
class Rights:
    license: str
    storable: bool
    displayable: bool
    ai_analyzable: bool
    evidence_url: str
    checked_at: str
    # CC BY 같은 라이선스에서만 채워진다 (0.2.0부터, Wikimedia Commons)
    author: str = ""
    license_url: str = ""
    attribution: str = ""


@dataclass(frozen=True)
class Reference:
    id: str
    source: str
    source_url: str
    title: str
    creator: str
    date_start: int | None
    date_end: int | None
    stratum: str
    image: dict[str, Any]
    rights: Rights
    institution_terms: dict[str, tuple[str, ...]]
    concepts: tuple[dict[str, Any], ...]
    row: int


@dataclass(frozen=True)
class Chip:
    attribute: str
    pole: Pole
    text: Text


@dataclass(frozen=True)
class Pair:
    id: str
    a: str
    b: str
    attribute: str
    delta: float
    style_distance: float
    tier: str


@dataclass(frozen=True)
class AttributeInfo:
    id: str
    column: int
    tier: Tier
    method: str
    status: ConceptStatus
    r2: float | None = None


@dataclass(frozen=True)
class Response:
    """엔진이 보는 유효 응답 하나. 고친 답은 원래 자리에 새 값으로 들어온다."""

    id: str
    kind: ResponseKind
    reference_id: str | None = None
    rating: int | None = None
    pair_id: str | None = None
    choice: PairChoice | None = None
    reasons: tuple[tuple[str, Pole], ...] = ()
    slot: Slot | None = None


@dataclass(frozen=True)
class SessionContext:
    """세션마다 고정되는 입력."""

    session_id: str
    seed_set: int
    entry_path: EntryPath = "new"
    focus_reference_ids: tuple[str, ...] = ()
    excluded_reference_ids: frozenset[str] = frozenset()


@dataclass(frozen=True)
class NextItem:
    kind: Literal["reference", "pair", "done"]
    slot: Slot | None = None
    reference_id: str | None = None
    chips: tuple[Chip, ...] = ()
    pair: Pair | None = None
    reason: str | None = None


@dataclass(frozen=True)
class Guidance:
    """다음 단계 안내. 권유일 뿐 강제하지 않는다."""

    ratings: int
    likes: int
    skips: int
    pairs: int
    interim_available: bool
    interim_recommended: bool
    finish_available: bool
    finish_recommended: bool
    compare_next: bool
    limit_reached: bool
    exhausted: bool
    max_info_gain_share: float | None


@dataclass
class GPResult:
    mu: NDArray[np.float64]
    var: NDArray[np.float64]
    info_gain: NDArray[np.float64]
    total_var: float
    attribute_weights: NDArray[np.float64]
    observed_rows: NDArray[np.int64]


@dataclass(frozen=True)
class ClusterResult:
    """군집 하나. members는 릴리스 행 번호, 순서는 결정적."""

    key: str
    kind: Literal["like", "avoid"]
    members: tuple[int, ...]
    weights: tuple[float, ...]


Snapshot = dict[str, Any]
