"""API의 업무 논리. 엔진 결과는 요청마다 응답 목록에서 다시 계산하고, (세션, 응답 수)를 키로 한 작은 캐시만 둔다."""

from __future__ import annotations

import hashlib
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from api.errors import ApiError
from api.models import (
    ClusterEvidence,
    Profile,
    ProfileVersion,
    ReferenceFlag,
    ResponseRow,
    TasteCluster,
    TasteSession,
    new_id,
    now,
)
from engine.config import EngineConfig
from engine.release import Release, image_key
from engine.session import Analysis, analyze, build_snapshot, compute_next, guidance, interim
from engine.types import Guidance, NextItem, Response, SessionContext
from engine.version import diff, merge_for_approval

TIER_LABEL = {"M": "계측", "C": "기관 기록", "A": "AI 추정", "H": "전문가 합의"}

# 랜딩에 먼저 보여줄 이미지 (릴리스 0.1.0에서 갈래가 겹치지 않게 고름)


# 저작자 표시가 필요 없는 라이선스 (그 밖의 것은 작가와 라이선스를 이미지 곁에 보여 준다)
NO_ATTRIBUTION = {"cc0", "pd", "public domain", "public-domain", "pdm", "cc-pd", "cc-pdm", "ai-generated"}


def attribution(creator: str, license_name: str, changed: bool = False) -> str | None:
    """CC BY, MIT, Apache 같은 라이선스면 '작가 · 라이선스'를 돌려준다. 퍼블릭 도메인이면 None.
    changed: 원본 코드를 우리가 화면으로 그린 참조(KB 0.4.0 화면 갈래). CC BY 4.0은 변경 표시가 필요하다."""
    lic = (license_name or "").strip()
    if not lic or lic.lower() in NO_ATTRIBUTION:
        return None
    who = (creator or "").strip()
    text = f"{who} · {lic}" if who else lic
    return f"{text} · 다시 그림" if changed else text


def _era(year: int | None) -> int:
    """랜딩에서 시대를 고르게 섞기 위한 구간 번호."""
    if year is None:
        return 0
    for i, edge in enumerate((1700, 1850, 1900, 1950, 2000)):
        if year < edge:
            return i
    return 5


# 출처 표시용 기관 이름 (PRD: 모든 이미지에 출처 표시)
SOURCE_NAMES = {
    "generated": "AI 생성 이미지",  # KB 0.5.0: Codex로 만든 추상 이미지
    "aic": "시카고 미술관",
    "cleveland": "클리블랜드 미술관",
    "met": "메트로폴리탄 미술관",
    "wikimedia": "Wikimedia Commons",
    "commons": "Wikimedia Commons",
    "unsplash": "Unsplash",
    "websight": "WebSight",
    "fixture": "견본",
}
# 출처 이름을 참조마다 만드는 경우: 디자인 시스템은 시스템 이름(예: Carbon Design System (IBM))을 쓴다
SOURCE_FROM_CREATOR = {"design_system"}


def source_name(ref: Any) -> str:
    if ref.source in SOURCE_FROM_CREATOR and ref.creator:
        return str(ref.creator)
    return SOURCE_NAMES.get(ref.source) or str(ref.source)


def rendered(ref: Any) -> bool:
    """원본 코드를 우리가 화면으로 그린 참조인지 (권리 표기에 'rendered by'가 들어 있다)."""
    return "rendered by" in (ref.rights.attribution or "").lower()


@dataclass
class EngineView:
    analysis: Analysis
    next: NextItem
    guidance: Guidance


class AppState:
    def __init__(self, release: Release, config: EngineConfig) -> None:
        self.release = release
        self.config = config
        self._cache: OrderedDict[tuple[str, int, str, str], EngineView] = OrderedDict()
        self._showcase: list[dict[str, Any]] | None = None
        self.llm_brief = False

    # ---- 이미지 ----------------------------------------------------------
    def image(self, reference_id: str) -> dict[str, Any]:
        ref = self.release.reference(reference_id)
        img = ref.image if ref else {}
        return {
            "id": reference_id,
            "url_480": f"/api/v1/media/{reference_id}?w=480",
            "url_960": f"/api/v1/media/{reference_id}?w=960",
            "width": img.get("width"),
            "height": img.get("height"),
            "source": source_name(ref) if ref else None,
            "source_url": (ref.source_url or None) if ref else None,
            "attribution": attribution(ref.rights.author or ref.creator, ref.rights.license, rendered(ref))
            if ref
            else None,
        }

    def media_path(self, reference_id: str, width: int) -> Any:
        return self.release.path / "images" / f"{image_key(reference_id)}_{width}.webp"

    # ---- 응답 목록 -------------------------------------------------------
    @staticmethod
    def effective_rows(db: Session, session_id: str) -> list[ResponseRow]:
        rows = list(
            db.execute(
                select(ResponseRow).where(ResponseRow.session_id == session_id).order_by(ResponseRow.seq)
            ).scalars()
        )
        by_id = {r.id: r for r in rows}
        replacements = {r.superseded_by for r in rows if r.superseded_by}
        out = []
        for r in rows:
            if r.id in replacements:
                continue
            cur = r
            guard = 0
            while cur.superseded_by and cur.superseded_by in by_id and guard < 1000:
                cur = by_id[cur.superseded_by]
                guard += 1
            out.append(cur)
        return out

    @staticmethod
    def to_engine(rows: list[ResponseRow]) -> list[Response]:
        return [
            Response(
                id=r.id,
                kind=r.kind,  # type: ignore[arg-type]
                reference_id=r.reference_id,
                rating=r.rating,
                pair_id=r.pair_id,
                choice=r.choice,  # type: ignore[arg-type]
                reasons=tuple((x["attribute"], x["pole"]) for x in (r.reasons or [])),
                slot=r.slot,  # type: ignore[arg-type]
            )
            for r in rows
        ]

    @staticmethod
    def excluded(db: Session) -> frozenset[str]:
        flagged = db.execute(
            select(ReferenceFlag.reference_id).where(
                (ReferenceFlag.resolved_at.is_(None)) | (ReferenceFlag.resolution == "exclude")
            )
        ).scalars()
        return frozenset(flagged)

    def context(self, db: Session, sess: TasteSession) -> SessionContext:
        focus: tuple[str, ...] = ()
        if sess.entry_path == "deepen" and sess.base_profile_version_id and sess.focus_cluster_key:
            v = db.get(ProfileVersion, sess.base_profile_version_id)
            if v is not None:
                for c in v.snapshot.get("clusters", []):
                    if c["key"] == sess.focus_cluster_key:
                        focus = tuple(m["reference_id"] for m in c["members"])
        return SessionContext(
            session_id=sess.id,
            seed_set=sess.seed_set,
            entry_path=sess.entry_path,  # type: ignore[arg-type]
            focus_reference_ids=focus,
            excluded_reference_ids=self.excluded(db),
        )

    def view(self, db: Session, sess: TasteSession) -> tuple[EngineView, list[ResponseRow], SessionContext]:
        rows = self.effective_rows(db, sess.id)
        resps = self.to_engine(rows)
        ctx = self.context(db, sess)
        excl = hashlib.sha256(",".join(sorted(ctx.excluded_reference_ids)).encode()).hexdigest()[:16]
        key = (sess.id, len(resps), resps[-1].id + str(resps[-1].rating) if resps else "", excl)
        if key in self._cache:
            self._cache.move_to_end(key)
            return self._cache[key], rows, ctx
        a = analyze(self.release, resps, self.config)
        nxt = compute_next(self.release, resps, self.config, ctx, a)
        g = guidance(self.release, resps, self.config, ctx, a, nxt)
        v = EngineView(a, nxt, g)
        self._cache[key] = v
        while len(self._cache) > 256:
            self._cache.popitem(last=False)
        return v, rows, ctx

    # ---- 화면용 변환 -----------------------------------------------------
    def showcase(self, n: int = 72) -> list[dict[str, Any]]:
        """랜딩 이미지 후보. 갈래(분야)마다 시대 구간을 최근부터 돌아가며 고르게 채운다.

        화면이 새로고침마다 이 안에서 무작위로 뽑으므로, 후보는 넉넉하고 고르게 둔다.
        특징 설명이 두 개 이상인 이미지를 먼저 쓴다 (세 장 골라 보기에 필요).
        """
        if self._showcase is not None:
            return self._showcase
        rel = self.release
        info = rel.attribute_info
        lanes: dict[str, dict[int, list[str]]] = {}
        for r in sorted(rel.references, key=lambda r: hashlib.sha1(r.id.encode()).hexdigest()):
            if not r.rights.displayable:
                continue
            lanes.setdefault(r.stratum, {}).setdefault(_era(r.date_start), []).append(r.id)
        for eras in lanes.values():
            for k in eras:
                eras[k].sort(key=lambda rid: len(rel.chips.get(rid, ())) < 2)
        ids: list[str] = []
        turn = 0
        while len(ids) < n and any(any(v) for v in lanes.values()):
            for stratum in sorted(lanes):
                eras = lanes[stratum]
                keys = [k for k in sorted(eras, reverse=True) if eras[k]]
                if not keys or len(ids) >= n:
                    continue
                ids.append(eras[keys[turn % len(keys)]].pop(0))
            turn += 1
        out = []
        for rid in ids[:n]:
            ref = rel.reference(rid)
            notes = []
            for c in rel.chips.get(rid, ())[:4]:
                tier = info[c.attribute].tier if c.attribute in info else "A"
                concept = rel.concepts.get(c.attribute)
                pole = (
                    concept.poles[c.pole].to_dict()
                    if concept and concept.poles
                    else {"ko": c.pole, "en": c.pole}
                )
                label = concept.label.to_dict() if concept else {"ko": c.attribute, "en": c.attribute}
                notes.append(
                    {
                        "attribute": c.attribute,
                        "pole": c.pole,
                        "text": c.text.to_dict(),
                        "pole_label": pole,
                        "attribute_label": label,
                        "tier": tier,
                        "tier_label": tier_label(tier),
                    }
                )
            out.append(
                {
                    "image": self.image(rid),
                    "stratum": ref.stratum if ref else "",
                    "year": ref.date_start if ref else None,
                    "notes": notes,
                }
            )
        self._showcase = out
        return out

    def chips_out(self, reference_id: str) -> list[dict[str, Any]]:
        return [
            {"attribute": c.attribute, "pole": c.pole, "text": c.text.to_dict()}
            for c in self.release.chips.get(reference_id, ())
        ]

    def next_out(self, nxt: NextItem, position: int) -> dict[str, Any]:
        out: dict[str, Any] = {
            "kind": nxt.kind,
            "slot": nxt.slot,
            "reason": nxt.reason,
            "position": position,
            "chips": [],
        }
        if nxt.kind == "reference" and nxt.reference_id:
            out["reference"] = self.image(nxt.reference_id)
            out["chips"] = self.chips_out(nxt.reference_id)
        if nxt.kind == "pair" and nxt.pair:
            out["pair"] = {"id": nxt.pair.id, "a": self.image(nxt.pair.a), "b": self.image(nxt.pair.b)}
        return out

    def guidance_out(self, g: Guidance, sess: TasteSession) -> dict[str, Any]:
        if sess.state == "finished":
            step = "guide" if sess.entry_path == "transfer" else "done"
        elif g.compare_next:
            step = "compare"
        elif g.limit_reached or g.exhausted or g.finish_recommended:
            step = "finish"
        elif g.interim_recommended:
            step = "interim"
        else:
            step = "rate"
        return {
            "interim_available": g.interim_available,
            "interim_recommended": g.interim_recommended,
            "finish_available": g.finish_available,
            "finish_recommended": g.finish_recommended,
            "compare_next": g.compare_next,
            "limit_reached": g.limit_reached,
            "exhausted": g.exhausted,
            "next_step": step,
        }

    def interim_out(self, resps: list[Response], a: Analysis) -> dict[str, Any]:
        data = interim(self.release, resps, self.config, a)
        return {
            "groups": [
                {
                    "key": g["key"],
                    "size": g["size"],
                    "images": [self.image(r) for r in g["representatives"]],
                    "attributes": [
                        {
                            "id": x["id"],
                            "pole": x["pole"],
                            "label": x["pole_label"],
                            "tier": x["tier"],
                            "ai_estimate": x["tier"] == "A",
                        }
                        for x in g["attributes"]
                    ],
                }
                for g in data["groups"]
            ],
            "unclustered": [self.image(r) for r in data["unclustered"]],
            "likes": data["likes"],
        }

    # ---- 프로필과 버전 ---------------------------------------------------
    @staticmethod
    def profile_for(
        db: Session,
        user_id: str | None,
        anon_hash: str | None,
        *,
        create_for_session: TasteSession | None = None,
    ) -> Profile | None:
        if user_id:
            p = db.execute(select(Profile).where(Profile.user_id == user_id)).scalar_one_or_none()
            if p is None and create_for_session is not None:
                p = Profile(user_id=user_id)
                db.add(p)
                db.flush()
            return p
        if anon_hash:
            sids = list(
                db.execute(
                    select(TasteSession.id).where(
                        TasteSession.anon_token_hash == anon_hash, TasteSession.user_id.is_(None)
                    )
                ).scalars()
            )
            if sids:
                p = (
                    db.execute(
                        select(Profile)
                        .where(Profile.session_id.in_(sids), Profile.user_id.is_(None))
                        .order_by(Profile.created_at)
                    )
                    .scalars()
                    .first()
                )
                if p is not None:
                    return p
        if create_for_session is not None:
            p = Profile(session_id=create_for_session.id)
            db.add(p)
            db.flush()
            return p
        return None

    def write_clusters(self, db: Session, version: ProfileVersion) -> None:
        old = list(
            db.execute(select(TasteCluster).where(TasteCluster.profile_version_id == version.id)).scalars()
        )
        # 같은 묶음 키는 같은 식별자를 유지한다(승인 뒤에도 화면 주소가 깨지지 않게)
        keep_ids = {c.key: c.id for c in old}
        if old:
            db.execute(delete(ClusterEvidence).where(ClusterEvidence.cluster_id.in_([c.id for c in old])))
        for c in old:
            db.delete(c)
        db.flush()
        for block in list(version.snapshot.get("clusters", [])) + list(version.snapshot.get("avoid", [])):
            tc = TasteCluster(
                id=keep_ids.get(block["key"]) or new_id(),
                profile_version_id=version.id,
                key=block["key"],
                title=block["title"],
                strength=block["strength"],
                status=block.get("status", "candidate"),
                stability=float(block["stability"]),
                kind=block["kind"],
                attributes=block["attributes"],
                style_concepts=block.get("style_concepts", []),
                display_tier=block["display_tier"],
            )
            db.add(tc)
            db.flush()
            for ev in block.get("evidence", []):
                db.add(
                    ClusterEvidence(
                        cluster_id=tc.id,
                        reference_id=ev.get("reference_id"),
                        response_id=ev.get("response_id"),
                        weight=float(ev.get("weight", 1.0)),
                        role=ev["role"],
                    )
                )

    def finish(self, db: Session, sess: TasteSession, user_id: str | None) -> ProfileVersion | None:
        if sess.state == "finished" and sess.finished_version_id:
            return db.get(ProfileVersion, sess.finished_version_id)
        view, rows, ctx = self.view(db, sess)
        resps = self.to_engine(rows)
        if not any(r.kind == "rating" for r in resps):
            raise ApiError(409, "no_ratings", "평가가 하나도 없어 결과를 만들 수 없습니다")
        profile = self.profile_for(db, user_id, sess.anon_token_hash, create_for_session=sess)
        assert profile is not None
        v = self.make_draft(db, profile, sess, resps, ctx, view.analysis)
        sess.state = "finished"
        sess.finished_version_id = v.id
        return v

    def make_draft(
        self,
        db: Session,
        profile: Profile,
        sess: TasteSession,
        resps: list[Response],
        ctx: SessionContext,
        a: Analysis | None = None,
    ) -> ProfileVersion:
        """세션 응답으로 스냅숏을 만들고, 프로필의 승인된 버전과 비교한 초안 버전을 저장한다."""
        parent = db.get(ProfileVersion, profile.approved_version_id) if profile.approved_version_id else None
        snap = build_snapshot(
            self.release, resps, self.config, ctx, previous=parent.snapshot if parent else None, a=a
        )
        items = diff(parent.snapshot if parent else None, snap)
        number = (
            db.execute(
                select(ProfileVersion.number)
                .where(ProfileVersion.profile_id == profile.id)
                .order_by(ProfileVersion.number.desc())
            )
            .scalars()
            .first()
            or 0
        ) + 1
        v = ProfileVersion(
            profile_id=profile.id,
            number=number,
            status="draft",
            parent_version_id=parent.id if parent else None,
            source_session_id=sess.id,
            snapshot=snap,
            diff={"items": items},
        )
        db.add(v)
        db.flush()
        self.write_clusters(db, v)
        return v

    def adopt_anonymous(self, db: Session, user_id: str, anon_hash: str | None) -> dict[str, int]:
        """가입이나 로그인 때 쿠키의 임시 세션과 그 프로필을 계정으로 옮긴다.

        계정에 승인된 버전이 없으면 임시 프로필의 버전을 그대로 옮기고, 있으면 임시 세션의 결과를
        계정의 승인된 버전과 비교한 새 초안으로 넣어 승인을 기다리게 한다."""
        moved = {"sessions": 0, "versions": 0, "drafts": 0}
        if not anon_hash:
            return moved
        sessions = list(
            db.execute(
                select(TasteSession).where(
                    TasteSession.anon_token_hash == anon_hash, TasteSession.user_id.is_(None)
                )
            ).scalars()
        )
        if not sessions:
            return moved
        sids = [s.id for s in sessions]
        anon_profiles = list(
            db.execute(
                select(Profile).where(Profile.session_id.in_(sids), Profile.user_id.is_(None))
            ).scalars()
        )
        for s in sessions:
            s.user_id = user_id
            moved["sessions"] += 1
        user_profile = db.execute(select(Profile).where(Profile.user_id == user_id)).scalar_one_or_none()
        for ap in anon_profiles:
            versions = list(
                db.execute(
                    select(ProfileVersion)
                    .where(ProfileVersion.profile_id == ap.id)
                    .order_by(ProfileVersion.number)
                ).scalars()
            )
            if user_profile is None:
                ap.user_id = user_id
                user_profile = ap
                moved["versions"] += len(versions)
                continue
            if user_profile.approved_version_id is None:
                start = (
                    db.execute(
                        select(ProfileVersion.number)
                        .where(ProfileVersion.profile_id == user_profile.id)
                        .order_by(ProfileVersion.number.desc())
                    )
                    .scalars()
                    .first()
                    or 0
                )
                for i, v in enumerate(versions, start=1):
                    v.profile_id = user_profile.id
                    v.number = start + i
                    moved["versions"] += 1
                if ap.approved_version_id:
                    user_profile.approved_version_id = ap.approved_version_id
                db.delete(ap)
                continue
            # 계정에 이미 승인된 버전이 있다: 임시 결과의 근거가 된 세션마다 새 초안을 만든다
            latest = versions[-1] if versions else None
            if latest is None or not latest.source_session_id:
                continue
            src = db.get(TasteSession, latest.source_session_id)
            if src is None:
                continue
            rows = self.effective_rows(db, src.id)
            resps = self.to_engine(rows)
            if not any(r.kind == "rating" for r in resps):
                continue
            self.make_draft(db, user_profile, src, resps, self.context(db, src))
            moved["drafts"] += 1
        db.flush()
        return moved

    def decide(
        self, db: Session, version: ProfileVersion, decision: str, items: dict[str, str]
    ) -> ProfileVersion:
        if version.status != "draft":
            raise ApiError(409, "already_decided", "이미 결정된 버전입니다. 승인된 버전은 고칠 수 없습니다")
        profile = db.get(Profile, version.profile_id)
        assert profile is not None
        if decision == "reject":
            version.status = "rejected"
            version.decided_at = now()
            version.diff = {**version.diff, "decision": "reject"}
            return version
        parent = db.get(ProfileVersion, profile.approved_version_id) if profile.approved_version_id else None
        if parent is not None and version.parent_version_id != parent.id:
            # 초안을 만든 뒤 다른 버전이 승인됐다면, 새 기준으로 다시 비교한다
            pass
        merged, applied = merge_for_approval(parent.snapshot if parent else None, version.snapshot, items)
        version.snapshot = merged
        version.diff = {
            "items": applied,
            "decision": "approve",
            "parent_version_id": parent.id if parent else None,
        }
        version.parent_version_id = parent.id if parent else None
        version.status = "approved"
        version.decided_at = now()
        profile.approved_version_id = version.id
        db.flush()
        self.write_clusters(db, version)
        return version


def tier_label(tier: str) -> str:
    return TIER_LABEL.get(tier, tier)
