"""API 계약 (구현 명세 6장). 이 모델에서 docs/openapi.json을 뽑고, 화면은 그 타입만 쓴다."""

from __future__ import annotations

import datetime as dt
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

EntryPath = Literal["new", "transfer", "deepen"]
Pole = Literal["low", "high"]
Strength = Literal["strong", "medium", "weak"]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---- 공통 --------------------------------------------------------------
class ErrorBody(Model):
    code: str
    message: str
    detail: Any | None = None


class ErrorResponse(Model):
    error: ErrorBody


class LocalText(Model):
    ko: str
    en: str


class ImageRef(Model):
    id: str
    url_480: str
    url_960: str
    width: int | None = None
    height: int | None = None
    source: str | None = None
    source_url: str | None = None
    # 저작자 표시가 필요한 라이선스일 때만: "작가 · CC BY 4.0"
    attribution: str | None = None


class Ok(Model):
    ok: bool = True


# ---- 메타 --------------------------------------------------------------
class DomainOut(Model):
    id: str
    label: LocalText
    open: bool


class ReleaseInfo(Model):
    references: int
    style_space: str
    reviewed_styles: int
    reviewed_attributes: int
    is_fixture: bool


class Features(Model):
    llm_brief: bool
    email_verification: bool
    password_reset: bool


class ShowcaseNote(Model):
    attribute: str
    pole: Pole
    text: LocalText
    pole_label: LocalText
    attribute_label: LocalText
    tier: str
    tier_label: str


class ShowcaseItem(Model):
    image: ImageRef
    stratum: str
    year: int | None = None
    notes: list[ShowcaseNote]


class MetaOut(Model):
    kb_version: str
    engine_config_version: str
    domains: list[DomainOut]
    features: Features
    release: ReleaseInfo
    rating_limit: int
    finish_min_ratings: int
    showcase: list[ShowcaseItem] = Field(default_factory=list)


# ---- 세션 --------------------------------------------------------------
class SessionCreate(Model):
    entry_path: EntryPath = "new"
    domain: str = "domain.web"
    focus_cluster_id: str | None = None


class Counts(Model):
    ratings: int
    likes: int
    skips: int
    pairs: int


class GuidanceOut(Model):
    interim_available: bool
    interim_recommended: bool
    finish_available: bool
    finish_recommended: bool
    compare_next: bool
    limit_reached: bool
    exhausted: bool
    next_step: Literal["rate", "compare", "interim", "finish", "guide", "done"]


class SessionOut(Model):
    id: str
    entry_path: EntryPath
    domain: str
    state: Literal["active", "paused", "finished"]
    kb_version: str
    created_at: dt.datetime
    updated_at: dt.datetime
    counts: Counts
    guidance: GuidanceOut
    finished_version_id: str | None = None
    base_profile_version_id: str | None = None
    rating_limit: int
    finish_min_ratings: int


class ChipOut(Model):
    attribute: str
    pole: Pole
    text: LocalText


class PairOut(Model):
    id: str
    a: ImageRef
    b: ImageRef


class NextOut(Model):
    kind: Literal["reference", "pair", "done"]
    slot: str | None = None
    reference: ImageRef | None = None
    chips: list[ChipOut] = Field(default_factory=list)
    pair: PairOut | None = None
    reason: str | None = None
    position: int


class ReasonIn(Model):
    attribute: str
    pole: Pole


class ResponseCreate(Model):
    kind: Literal["rating", "skip", "pair"]
    reference_id: str | None = None
    rating: int | None = Field(default=None, ge=-2, le=2)
    pair_id: str | None = None
    choice: Literal["a", "b", "both", "neither", "unsure"] | None = None
    reasons: list[ReasonIn] = Field(default_factory=list)
    free_text: str | None = Field(default=None, max_length=2000)


class ResponseUpdate(Model):
    rating: int | None = Field(default=None, ge=-2, le=2)
    choice: Literal["a", "b", "both", "neither", "unsure"] | None = None
    reasons: list[ReasonIn] | None = None
    free_text: str | None = Field(default=None, max_length=2000)


class ResponseOut(Model):
    id: str
    seq: int
    kind: Literal["rating", "skip", "pair"]
    reference_id: str | None = None
    rating: int | None = None
    pair_id: str | None = None
    choice: str | None = None
    reasons: list[ReasonIn]
    free_text: str | None = None
    slot: str | None = None
    answered_at: dt.datetime
    image: ImageRef | None = None
    chips: list[ChipOut] = Field(default_factory=list)


class HistoryOut(Model):
    items: list[ResponseOut]


class InterimAttribute(Model):
    id: str
    pole: Pole
    label: LocalText
    tier: str
    ai_estimate: bool


class InterimGroup(Model):
    key: str
    size: int
    images: list[ImageRef]
    attributes: list[InterimAttribute]


class InterimOut(Model):
    groups: list[InterimGroup]
    unclustered: list[ImageRef]
    likes: int


class FinishOut(Model):
    session_id: str
    profile_version_id: str | None
    status: str


# ---- 프로필 ------------------------------------------------------------
class VersionSummary(Model):
    id: str
    number: int
    status: Literal["draft", "approved", "rejected"]
    created_at: dt.datetime
    decided_at: dt.datetime | None = None
    cluster_count: int
    source_session_id: str | None = None
    parent_version_id: str | None = None


class ProfileSummary(Model):
    profile_id: str | None
    approved: VersionSummary | None
    drafts: list[VersionSummary]
    history: list[VersionSummary]


class ClusterAttr(Model):
    id: str
    label: LocalText
    pole: Pole
    pole_label: LocalText
    effect: float
    agree_share: float
    n: int
    tier: str
    tier_label: str
    ai_estimate: bool
    kind: str


class ClusterSummary(Model):
    id: str
    key: str
    kind: Literal["like", "avoid"]
    title: LocalText
    strength: Strength
    display_tier: Strength
    status: str
    stability: float
    size: int
    mean_rating: float
    ai_only: bool
    carried_over: bool
    images: list[ImageRef]
    attributes: list[ClusterAttr]


class VersionOut(Model):
    version: VersionSummary
    kb_version: str
    entry_path: str
    counts: dict[str, int]
    clusters: list[ClusterSummary]
    avoid: list[ClusterSummary]
    unclustered: list[ImageRef]


class EvidenceImage(Model):
    image: ImageRef
    rating: int
    response_id: str | None
    weight: float


class ReasonCount(Model):
    attribute: str
    pole: Pole
    count: int
    pole_label: LocalText


class StyleLink(Model):
    id: str
    label: LocalText
    members_with_term: int
    members: int
    aat_id: str | None
    aat_url: str | None
    evidence: LocalText


class ClusterDetail(Model):
    cluster: ClusterSummary
    version_id: str
    members: list[EvidenceImage]
    reasons: list[ReasonCount]
    pairs: list[ReasonCount]
    style_concepts: list[StyleLink]


class DiffItem(Model):
    id: str
    kind: Literal["new", "stronger", "weaker", "same", "not_observed"]
    cluster_key: str | None
    previous_key: str | None
    title: LocalText
    strength_before: str | None
    strength_after: str | None
    decision: Literal["accept", "reject"] | None = None
    default_decision: Literal["accept", "reject"]


class DiffOut(Model):
    version_id: str
    parent_version_id: str | None
    status: str
    items: list[DiffItem]


class DecisionItem(Model):
    id: str
    decision: Literal["accept", "reject"]


class DecisionIn(Model):
    decision: Literal["approve", "reject"]
    items: list[DecisionItem] = Field(default_factory=list)


# ---- 개념 --------------------------------------------------------------
class RelationOut(Model):
    id: str
    type: str
    direction: Literal["out", "in"]
    other_id: str
    other_label: LocalText | None
    other_kind: str | None
    tier: str
    params: dict[str, Any] | None = None


class ConceptOut(Model):
    id: str
    kind: str
    label: LocalText
    definition: LocalText
    tier: str
    tier_label: str
    ai_estimate: bool
    sources: list[dict[str, Any]]
    aat_id: str | None
    aat_url: str | None
    wikidata_id: str | None
    poles: dict[str, LocalText] | None
    relations: list[RelationOut]
    examples: list[ImageRef]
    examples_low: list[ImageRef] = Field(default_factory=list)


# ---- 가이드 ------------------------------------------------------------
class GuideCreate(Model):
    profile_version_id: str
    domain: str = "domain.web"
    primary_cluster_id: str
    secondary_cluster_id: str | None = None


class ValidatorResult(Model):
    id: str
    name: str
    passed: bool
    problems: list[str]


class GuideOut(Model):
    id: str
    profile_version_id: str
    domain: str
    primary_cluster_id: str
    secondary_cluster_id: str | None
    tokens: dict[str, Any]
    css: str
    guide_md: str
    evidence: list[dict[str, Any]]
    validation: list[ValidatorResult]
    kb_version: str
    content_hash: str
    created_at: dt.datetime


class BriefOut(Model):
    target: Literal["ai", "designer"]
    lang: Literal["ko", "en"]
    text: str


# ---- 계정 --------------------------------------------------------------
class AuthIn(Model):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=8, max_length=256)


class SessionBrief(Model):
    id: str
    entry_path: str
    state: str
    created_at: dt.datetime
    updated_at: dt.datetime
    ratings: int
    finished_version_id: str | None


class UserOut(Model):
    id: str
    email: str
    role: str
    created_at: dt.datetime


class MeOut(Model):
    user: UserOut | None
    sessions: list[SessionBrief]
    profile: ProfileSummary


class MeSessionsOut(Model):
    sessions: list[SessionBrief]


class FlagIn(Model):
    reason: str = Field(min_length=1, max_length=500)


# ---- 관리자 ------------------------------------------------------------
class AdminOverview(Model):
    release: dict[str, Any]
    metrics: dict[str, Any]
    pending_concepts: int
    open_flags: int
    excluded_references: int
    vlm_calls: int
    vlm_cost_usd: float
    users: int
    sessions: int
    not_measured: list[dict[str, Any]]


class AdminConcept(Model):
    id: str
    kind: str
    label: LocalText
    status: str
    tier: str
    sources: list[dict[str, Any]]
    aat_id: str | None
    reference_count: int | None
    last_decision: str | None


class AdminConceptList(Model):
    items: list[AdminConcept]


class ReviewIn(Model):
    decision: Literal["approve", "hold", "reject"]
    note: str | None = Field(default=None, max_length=2000)


class AdminReference(Model):
    id: str
    image: ImageRef
    source: str
    source_url: str
    title: str
    creator: str
    stratum: str
    license: str
    displayable: bool
    excluded: bool
    flags: int
    attributes: list[dict[str, Any]]


class AdminReferenceList(Model):
    items: list[AdminReference]
    total: int


class ExcludeIn(Model):
    reason: str = Field(min_length=1, max_length=500)


class AnnotationAttribute(Model):
    id: str
    label: LocalText
    definition: LocalText
    poles: dict[str, LocalText]
    guideline: str | None


class AnnotationNext(Model):
    round: int
    guideline_version: int
    done: int
    total: int
    reference: ImageRef | None
    attributes: list[AnnotationAttribute]


class AnnotationValue(Model):
    attribute_id: str
    value: int | None = Field(default=None, ge=1, le=5)


class AnnotationIn(Model):
    reference_id: str
    round: int = 1
    guideline_version: int = 1
    seconds_spent: float | None = None
    values: list[AnnotationValue]


class AgreementOut(Model):
    status: Literal["no_annotations", "insufficient", "ok"]
    round: int
    attributes: list[dict[str, Any]]


class KbChangesOut(Model):
    filename: str
    content: str
