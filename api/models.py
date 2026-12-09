"""데이터베이스 테이블 (구현 명세 5장). 지식 베이스는 릴리스 파일에 있고, 여기에는 사용자가 만든 것만 둔다.

JSON 열은 SQLAlchemy JSON 타입이라 PostgreSQL로 옮길 때 JSONB가 된다. SQLite 전용 문법은 쓰지 않는다.
"""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def new_id() -> str:
    return str(uuid.uuid4())


def now() -> dt.datetime:
    return dt.datetime.now(dt.UTC).replace(tzinfo=None)


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: JSON, list[Any]: JSON}


class IdMixin:
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now, nullable=False)


class User(IdMixin, Base):
    __tablename__ = "users"
    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(16), default="user", nullable=False)
    deleted_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)


class TasteSession(IdMixin, Base):
    __tablename__ = "sessions"
    user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True
    )
    anon_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    entry_path: Mapped[str] = mapped_column(String(16), nullable=False)
    domain: Mapped[str] = mapped_column(String(32), nullable=False)
    kb_version: Mapped[str] = mapped_column(String(64), nullable=False)
    engine_config_version: Mapped[str] = mapped_column(String(32), nullable=False)
    seed_set: Mapped[int] = mapped_column(Integer, nullable=False)
    state: Mapped[str] = mapped_column(String(16), default="active", nullable=False)
    base_profile_version_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    # 심화 경로의 대상 군집 키 (2026-12-09 추가)
    focus_cluster_key: Mapped[str | None] = mapped_column(String(16), nullable=True)
    finished_version_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now, onupdate=now, nullable=False)


class ResponseRow(IdMixin, Base):
    __tablename__ = "responses"
    __table_args__ = (UniqueConstraint("session_id", "seq", name="uq_responses_session_seq"),)
    session_id: Mapped[str] = mapped_column(
        ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    reference_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rating: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pair_id: Mapped[str | None] = mapped_column(String(96), nullable=True)
    choice: Mapped[str | None] = mapped_column(String(8), nullable=True)
    reasons: Mapped[list[Any]] = mapped_column(JSON, default=list, nullable=False)
    free_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    slot: Mapped[str | None] = mapped_column(String(16), nullable=True)
    shown_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    answered_at: Mapped[dt.datetime] = mapped_column(DateTime, default=now, nullable=False)
    superseded_by: Mapped[str | None] = mapped_column(String(36), nullable=True)


class Profile(IdMixin, Base):
    __tablename__ = "profiles"
    user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=True, unique=True
    )
    session_id: Mapped[str | None] = mapped_column(
        ForeignKey("sessions.id", ondelete="CASCADE"), nullable=True
    )
    approved_version_id: Mapped[str | None] = mapped_column(String(36), nullable=True)


class ProfileVersion(IdMixin, Base):
    __tablename__ = "profile_versions"
    profile_id: Mapped[str] = mapped_column(
        ForeignKey("profiles.id", ondelete="CASCADE"), nullable=False, index=True
    )
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="draft", nullable=False)
    parent_version_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    source_session_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    diff: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    decided_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)


class TasteCluster(IdMixin, Base):
    __tablename__ = "taste_clusters"
    profile_version_id: Mapped[str] = mapped_column(
        ForeignKey("profile_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    key: Mapped[str] = mapped_column(String(16), nullable=False)
    title: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    strength: Mapped[str] = mapped_column(String(8), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    stability: Mapped[float] = mapped_column(Float, nullable=False)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    attributes: Mapped[list[Any]] = mapped_column(JSON, nullable=False)
    style_concepts: Mapped[list[Any]] = mapped_column(JSON, nullable=False)
    display_tier: Mapped[str] = mapped_column(String(8), nullable=False)


class ClusterEvidence(IdMixin, Base):
    __tablename__ = "cluster_evidence"
    cluster_id: Mapped[str] = mapped_column(
        ForeignKey("taste_clusters.id", ondelete="CASCADE"), nullable=False, index=True
    )
    reference_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    response_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    weight: Mapped[float] = mapped_column(Float, nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)


class DesignGuide(IdMixin, Base):
    __tablename__ = "design_guides"
    profile_version_id: Mapped[str] = mapped_column(
        ForeignKey("profile_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    domain: Mapped[str] = mapped_column(String(32), nullable=False)
    primary_cluster_id: Mapped[str] = mapped_column(String(36), nullable=False)
    secondary_cluster_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    tokens: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    guide_md: Mapped[str] = mapped_column(Text, nullable=False)
    briefs: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    validation: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    kb_version: Mapped[str] = mapped_column(String(64), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class Annotation(IdMixin, Base):
    __tablename__ = "annotations"
    annotator_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    reference_id: Mapped[str] = mapped_column(String(64), nullable=False)
    attribute_id: Mapped[str] = mapped_column(String(96), nullable=False)
    value: Mapped[int | None] = mapped_column(Integer, nullable=True)
    guideline_version: Mapped[int] = mapped_column(Integer, nullable=False)
    round: Mapped[int] = mapped_column(Integer, nullable=False)
    seconds_spent: Mapped[float | None] = mapped_column(Float, nullable=True)


class ConceptReview(IdMixin, Base):
    __tablename__ = "concept_reviews"
    concept_id: Mapped[str] = mapped_column(String(96), nullable=False, index=True)
    reviewer_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    decision: Mapped[str] = mapped_column(String(8), nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    kb_version: Mapped[str] = mapped_column(String(64), nullable=False)


class ReferenceFlag(IdMixin, Base):
    __tablename__ = "reference_flags"
    reference_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    flagged_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    resolved_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)
    resolution: Mapped[str | None] = mapped_column(String(16), nullable=True)


class VlmCall(IdMixin, Base):
    __tablename__ = "vlm_calls"
    purpose: Mapped[str] = mapped_column(String(64), nullable=False)
    model: Mapped[str] = mapped_column(String(64), nullable=False)
    request_count: Mapped[int] = mapped_column(Integer, nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    cost_usd: Mapped[float] = mapped_column(Float, nullable=False)
    approval_ref: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)


class AuditLog(IdMixin, Base):
    __tablename__ = "audit_log"
    actor_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    target: Mapped[str | None] = mapped_column(String(320), nullable=True, index=True)
    detail: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)


__all__ = [
    "Annotation",
    "AuditLog",
    "Base",
    "ClusterEvidence",
    "ConceptReview",
    "DesignGuide",
    "Profile",
    "ProfileVersion",
    "ReferenceFlag",
    "ResponseRow",
    "TasteCluster",
    "TasteSession",
    "User",
    "VlmCall",
]
