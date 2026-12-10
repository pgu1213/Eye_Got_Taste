"""버전 비교와 승인 병합 (구현 명세 9장 '버전과 승인, 진입 경로').

- 군집 대응: 근거 이미지 집합의 자카드 0.3 이상, 또는 두 군집 사이 평균 보정 유사도가 임계값 이상.
- 차이 종류: new, stronger, weaker, same, not_observed.
- 관찰되지 않은 군집은 자동으로 지우지 않는다. 사용자가 지우기를 승인할 때만 빠진다.
"""

from __future__ import annotations

import copy
import hashlib
import json
from typing import Any

import numpy as np

from engine.config import EngineConfig
from engine.release import Release
from engine.types import Snapshot

STRENGTH_ORDER = {"weak": 0, "medium": 1, "strong": 2}


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def content_hash(obj: Any) -> str:
    return hashlib.sha256(canonical_json(obj).encode("utf-8")).hexdigest()


def _member_ids(cluster: dict[str, Any]) -> set[str]:
    return {m["reference_id"] for m in cluster.get("members", [])}


def match_clusters(
    release: Release, previous: Snapshot | None, clusters: list[dict[str, Any]], config: EngineConfig
) -> dict[str, str]:
    """현재 군집 키 → 대응하는 이전 군집 키. 한 이전 군집은 하나에만 대응."""
    if not previous:
        return {}
    prev = previous.get("clusters", [])
    threshold = release.cluster_threshold(config.cluster_percentile)
    sim = release.sim64()
    scored: list[tuple[float, str, str]] = []
    for c in clusters:
        cur = _member_ids(c)
        cur_rows = [release.ref_index[r] for r in cur if r in release.ref_index]
        for p in prev:
            old = _member_ids(p)
            jac = len(cur & old) / len(cur | old) if (cur | old) else 0.0
            old_rows = [release.ref_index[r] for r in old if r in release.ref_index]
            avg = float(sim[np.ix_(cur_rows, old_rows)].mean()) if cur_rows and old_rows else -np.inf
            if jac >= config.match_jaccard or avg >= threshold:
                scored.append((-(jac + max(avg, -1.0) * 1e-3), c["key"], p["key"]))
    scored.sort()
    out: dict[str, str] = {}
    used: set[str] = set()
    for _, ck, pk in scored:
        if ck in out or pk in used:
            continue
        out[ck] = pk
        used.add(pk)
    return out


def _shown(cluster: dict[str, Any]) -> str:
    """사용자에게 보이는 강도. 예전 스냅숏에는 display_tier가 없을 수 있어 strength로 대신한다."""
    return str(cluster.get("display_tier") or cluster["strength"])


def diff(previous: Snapshot | None, draft: Snapshot) -> list[dict[str, Any]]:
    prev_by_key = {c["key"]: c for c in (previous or {}).get("clusters", [])}
    items: list[dict[str, Any]] = []
    matched_prev: set[str] = set()
    for c in draft.get("clusters", []):
        pk = c.get("previous_key")
        if pk and pk in prev_by_key:
            matched_prev.add(pk)
            # 화면에 보이는 강도(근거가 AI 추정뿐이면 한 단계 낮춘 값)로 비교한다. 도감과 검토 화면이 같은 말을 쓴다
            before = _shown(prev_by_key[pk])
            after = _shown(c)
            d = STRENGTH_ORDER[after] - STRENGTH_ORDER[before]
            kind = "stronger" if d > 0 else "weaker" if d < 0 else "same"
            items.append(
                {
                    "id": f"{kind}:{c['key']}",
                    "kind": kind,
                    "cluster_key": c["key"],
                    "previous_key": pk,
                    "title": c["title"],
                    "strength_before": before,
                    "strength_after": after,
                }
            )
        else:
            items.append(
                {
                    "id": f"new:{c['key']}",
                    "kind": "new",
                    "cluster_key": c["key"],
                    "previous_key": None,
                    "title": c["title"],
                    "strength_before": None,
                    "strength_after": _shown(c),
                }
            )
    for pk, p in sorted(prev_by_key.items()):
        if pk not in matched_prev:
            items.append(
                {
                    "id": f"not_observed:{pk}",
                    "kind": "not_observed",
                    "cluster_key": None,
                    "previous_key": pk,
                    "title": p["title"],
                    "strength_before": _shown(p),
                    "strength_after": None,
                }
            )
    return items


def merge_for_approval(
    previous: Snapshot | None, draft: Snapshot, decisions: dict[str, str] | None = None
) -> tuple[Snapshot, list[dict[str, Any]]]:
    """차이 항목별 결정(accept / reject)을 반영한 승인 스냅숏.

    기본값: new·stronger·weaker·same은 accept, not_observed는 reject(= 지우지 않고 유지).
    """
    decisions = decisions or {}
    items = diff(previous, draft)
    prev_by_key = {c["key"]: c for c in (previous or {}).get("clusters", [])}
    draft_by_key = {c["key"]: c for c in draft.get("clusters", [])}
    kept: list[dict[str, Any]] = []
    applied: list[dict[str, Any]] = []
    for it in items:
        default = "reject" if it["kind"] == "not_observed" else "accept"
        choice = decisions.get(it["id"], default)
        if choice not in ("accept", "reject"):
            choice = default
        applied.append({**it, "decision": choice})
        if it["kind"] == "new":
            if choice == "accept":
                kept.append(copy.deepcopy(draft_by_key[it["cluster_key"]]))
        elif it["kind"] == "not_observed":
            if choice == "reject":
                c = copy.deepcopy(prev_by_key[it["previous_key"]])
                c["status"] = "confirmed"
                c["carried_over"] = True
                kept.append(c)
        else:
            src = draft_by_key[it["cluster_key"]] if choice == "accept" else prev_by_key[it["previous_key"]]
            c = copy.deepcopy(src)
            if choice == "reject":
                c["carried_over"] = True
            kept.append(c)
    merged = copy.deepcopy(draft)
    for i, c in enumerate(kept):
        c["key"] = f"c{i + 1}"
    merged["clusters"] = kept
    return merged, applied
