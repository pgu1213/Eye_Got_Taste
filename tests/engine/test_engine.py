"""취향 엔진 검사 (구현 명세 9장 완료 기준)."""

from __future__ import annotations

import time

import numpy as np
from scipy.cluster.hierarchy import fcluster, linkage
from scipy.spatial.distance import squareform

from engine.cluster import _cut
from engine.config import EngineConfig
from engine.release import Release, load_release
from engine.session import analyze, build_snapshot, compute_next, guidance
from engine.types import Pole, Response, SessionContext
from engine.version import canonical_json, diff, merge_for_approval
from eval.checks.integrity import check_isolation
from eval.simulator.core import VirtualUser, cluster_quality, make_user, run_session
from tests.conftest import FIXTURE, family_of, make_big_release

CFG = EngineConfig()


def _family_user(release: Release, families: list[int], noise: float = 0.0) -> VirtualUser:
    regions = [{r.row for r in release.references if family_of(r.id) == f} for f in families]
    return VirtualUser(
        centers=[min(x) for x in regions],
        regions=regions,
        dislike_attrs=[],
        noise=noise,
        skip_prob=0.0,
        seed=1,
    )


def _play(release: Release, user: VirtualUser, n: int, session: str = "t") -> list[Response]:
    ctx = SessionContext(session_id=session, seed_set=0)
    out: list[Response] = []
    step = 0
    while sum(1 for r in out if r.kind == "rating") < n:
        step += 1
        item = compute_next(release, out, CFG, ctx)
        if item.kind == "done":
            break
        if item.kind == "pair":
            assert item.pair is not None
            out.append(
                Response(
                    id=f"r{step:03d}",
                    kind="pair",
                    pair_id=item.pair.id,
                    choice=user.choose_pair(release, item),
                    slot="pair",
                )
            )
            continue
        row = release.ref_index[item.reference_id]  # type: ignore[index]
        rating = user.rate(release, row)
        assert rating is not None
        reasons: tuple[tuple[str, Pole], ...] = (
            ((item.chips[0].attribute, item.chips[0].pole),) if rating == 2 and item.chips else ()
        )
        out.append(
            Response(
                id=f"r{step:03d}",
                kind="rating",
                reference_id=item.reference_id,
                rating=rating,
                reasons=reasons,
                slot=item.slot,
            )
        )
    return out


def test_purity() -> None:
    assert [p for p in check_isolation() if p.startswith("engine/")] == []


def test_cut_matches_fcluster() -> None:
    rng = np.random.default_rng(3)
    x = rng.normal(size=(30, 4))
    d = np.linalg.norm(x[:, None] - x[None, :], axis=2)
    z = linkage(squareform(d, checks=False), method="average")
    for h in (0.5, 1.5, 3.0):
        a = fcluster(z, t=h, criterion="distance")
        b = _cut(z, 30, h)
        pa = {frozenset(np.nonzero(a == v)[0].tolist()) for v in set(a.tolist())}
        pb = {frozenset(i for i, v in enumerate(b) if v == u) for u in set(b)}
        assert pa == pb


def test_next_is_deterministic_and_never_repeats(fixture_release: Release) -> None:
    user = _family_user(fixture_release, [2, 5])
    resps = _play(fixture_release, user, 25)
    ctx = SessionContext(session_id="t", seed_set=0)
    a = compute_next(fixture_release, resps, CFG, ctx)
    b = compute_next(fixture_release, resps, CFG, ctx)
    assert a == b
    shown = [r.reference_id for r in resps if r.kind in ("rating", "skip")]
    assert len(shown) == len(set(shown))
    assert [r.slot for r in resps if r.kind == "rating"][:12] == ["seed"] * 12


def test_excluded_never_shown(fixture_release: Release) -> None:
    excluded = frozenset(r.id for r in fixture_release.references[::3])
    ctx = SessionContext(session_id="x", seed_set=1, excluded_reference_ids=excluded)
    resps: list[Response] = []
    for i in range(40):
        item = compute_next(fixture_release, resps, CFG, ctx)
        if item.kind != "reference":
            break
        assert item.reference_id not in excluded
        resps.append(
            Response(
                id=f"r{i}",
                kind="rating",
                reference_id=item.reference_id,
                rating=1 if i % 2 else 0,
                slot=item.slot,
            )
        )


def test_pairs_are_scheduled(fixture_release: Release) -> None:
    user = _family_user(fixture_release, [2, 5])
    resps = _play(fixture_release, user, 40)
    pair_positions = [
        sum(1 for r in resps[:i] if r.kind == "rating") for i, r in enumerate(resps) if r.kind == "pair"
    ]
    assert pair_positions, "비교 쌍이 한 번도 나오지 않았습니다"
    assert pair_positions[0] == CFG.pair_start_after
    assert len(pair_positions) <= CFG.pair_max


def test_replay_is_byte_identical(fixture_release: Release) -> None:
    user = _family_user(fixture_release, [2, 5])
    resps = _play(fixture_release, user, 35)
    ctx = SessionContext(session_id="replay", seed_set=0)
    s1 = canonical_json(build_snapshot(fixture_release, resps, CFG, ctx))
    s2 = canonical_json(build_snapshot(fixture_release, resps, CFG, ctx))
    assert s1 == s2
    # 이전 답을 고친 결과 = 고친 목록을 새로 불러온 릴리스에서 처음부터 계산한 결과
    edited = list(resps)
    k = next(i for i, r in enumerate(edited) if r.kind == "rating" and r.rating == 2)
    old = edited[k]
    edited[k] = Response(
        id=old.id + "e", kind="rating", reference_id=old.reference_id, rating=-1, slot=old.slot
    )
    s_after = canonical_json(build_snapshot(fixture_release, edited, CFG, ctx))
    fresh = load_release(FIXTURE)
    s_fresh = canonical_json(build_snapshot(fresh, edited, CFG, ctx))
    assert s_after == s_fresh
    assert s_after != s1


def test_multi_taste_preserved(fixture_release: Release) -> None:
    """두 취향 영역을 심은 가상 사용자가 잡음 없이 40번 평가 → 영역마다 F1 0.8 이상의 다른 군집, 섞인 군집 없음."""
    user = _family_user(fixture_release, [2, 5])
    resps = _play(fixture_release, user, 40)
    a = analyze(fixture_release, resps, CFG)
    big = [g for g in a.like_groups if len(g.rows) >= CFG.cluster_min_size]
    best_cluster = []
    for ri, region in enumerate(user.regions):
        liked_in = {r for r in a.liked if r in region}
        assert liked_in, f"영역 {ri}의 좋아요가 없습니다"
        f1s = []
        for gi, g in enumerate(big):
            tp = len(set(g.rows) & liked_in)
            if tp == 0:
                continue
            p, r = tp / len(g.rows), tp / len(liked_in)
            f1s.append((2 * p * r / (p + r), gi))
        assert f1s, f"영역 {ri}가 어떤 군집에도 잡히지 않았습니다"
        f1, gi = max(f1s)
        assert f1 >= 0.8, f"영역 {ri}의 F1 {f1:.2f}"
        best_cluster.append(gi)
    assert best_cluster[0] != best_cluster[1]
    q = cluster_quality(fixture_release, user, resps, CFG)
    assert q["mixing"] == 0.0


def test_fit_never_picks_midpoint(fixture_release: Release) -> None:
    """적합 슬롯의 후보는 항상 한 군집에 임계값 이내로 가깝다."""
    user = _family_user(fixture_release, [2, 5])
    resps = _play(fixture_release, user, 45)
    sim = fixture_release.sim64()
    thr = fixture_release.cluster_threshold(CFG.cluster_percentile)
    checked = 0
    for i, r in enumerate(resps):
        if r.slot != "fit" or r.kind != "rating":
            continue
        a = analyze(fixture_release, resps[:i], CFG)
        groups = a.like_groups  # 3장 미만의 '아직 묶이지 않은 취향'도 한 묶음으로 본다
        if len([g for g in groups if len(g.rows) >= CFG.cluster_min_size]) < 1:
            continue
        row = fixture_release.ref_index[r.reference_id]  # type: ignore[index]
        assert any(sim[row, list(g.rows)].max() >= thr for g in groups)
        checked += 1
    assert checked >= 3


def test_selection_beats_random(fixture_release: Release) -> None:
    """가상 사용자에서 취향 영역을 모두 찾을 때까지의 평가 수 중앙값이 무작위보다 20% 이상 적다."""
    from eval.simulator.grid import selection_gain

    res = selection_gain(fixture_release, CFG, users=200, seed=0)
    assert res["engine_median"] <= 0.8 * res["random_median"], res


def test_speed_full_recompute() -> None:
    rel, lab = make_big_release()
    ctx = SessionContext(session_id="speed", seed_set=0)
    resps: list[Response] = []
    liked = {int(lab[0]), int(lab[1])}
    for i in range(60):
        item = compute_next(rel, resps, CFG, ctx)
        row = rel.ref_index[item.reference_id]  # type: ignore[index]
        rating = 2 if int(lab[row]) in liked else (i % 3) - 1
        resps.append(
            Response(
                id=f"r{i}",
                kind="rating",
                reference_id=item.reference_id,
                rating=rating,
                reasons=(("attr.t.a00", "high"),) if i % 4 == 0 else (),
                slot=item.slot,
            )
        )
    rel.base_kernel(CFG.length_scale)
    rel.cluster_threshold(CFG.cluster_percentile)
    times = []
    for _ in range(5):
        t = time.perf_counter()
        a = analyze(rel, resps, CFG)
        compute_next(rel, resps, CFG, ctx, a)
        guidance(rel, resps, CFG, ctx, a, with_stability=False)
        times.append((time.perf_counter() - t) * 1000)
    assert float(np.median(times)) <= 100.0, times
    t = time.perf_counter()
    build_snapshot(rel, resps, CFG, ctx)
    assert (time.perf_counter() - t) * 1000 <= 500.0


def test_version_diff_and_merge(fixture_release: Release) -> None:
    user = _family_user(fixture_release, [2, 5])
    resps = _play(fixture_release, user, 40)
    ctx = SessionContext(session_id="v1", seed_set=0)
    first = build_snapshot(fixture_release, resps, CFG, ctx)
    assert all(c["status"] in ("new", "candidate") for c in first["clusters"])
    approved, _ = merge_for_approval(None, first)
    # 두 번째 세션: 영역 하나만 다시 보임 → 다른 하나는 not_observed, 기본은 유지
    user2 = _family_user(fixture_release, [2])
    resps2 = _play(fixture_release, user2, 30, session="v2")
    second = build_snapshot(
        fixture_release, resps2, CFG, SessionContext(session_id="v2", seed_set=0), previous=approved
    )
    items = diff(approved, second)
    kinds = {i["kind"] for i in items}
    assert "not_observed" in kinds
    merged, applied = merge_for_approval(approved, second)
    assert len(merged["clusters"]) >= len(second["clusters"])
    nob = next(i for i in applied if i["kind"] == "not_observed")
    assert nob["decision"] == "reject"
    removed, _ = merge_for_approval(approved, second, {nob["id"]: "accept"})
    assert len(removed["clusters"]) == len(merged["clusters"]) - 1


def test_random_users_have_regions(fixture_release: Release) -> None:
    u = make_user(fixture_release, CFG, seed=5, n_regions=2)
    assert len(u.regions) == 2
    res = run_session(fixture_release, u, CFG, max_ratings=30, seed=5)
    assert sum(1 for r in res.responses if r.kind == "rating") == 30
