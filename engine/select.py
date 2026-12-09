"""다음 항목 고르기: 첫 12장, 슬롯 순환, 비교 쌍 (구현 명세 9장)."""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

from engine.cluster import Group
from engine.config import EngineConfig
from engine.release import Release
from engine.types import GPResult, NextItem, Pair, Response, SessionContext


def seen_rows(release: Release, responses: list[Response]) -> set[int]:
    seen: set[int] = set()
    for r in responses:
        if r.kind in ("rating", "skip") and r.reference_id is not None:
            row = release.ref_index.get(r.reference_id)
            if row is not None:
                seen.add(row)
        elif r.kind == "pair" and r.pair_id is not None:
            p = release.pair_index.get(r.pair_id)
            if p is not None:
                for rid in (p.a, p.b):
                    row = release.ref_index.get(rid)
                    if row is not None:
                        seen.add(row)
    return seen


def eligible_mask(release: Release, ctx: SessionContext, seen: set[int]) -> NDArray[np.bool_]:
    mask = release.displayable.copy()
    for rid in ctx.excluded_reference_ids:
        row = release.ref_index.get(rid)
        if row is not None:
            mask[row] = False
    if seen:
        mask[list(seen)] = False
    return mask


def _argmax(score: NDArray[np.float64], mask: NDArray[np.bool_]) -> int | None:
    if not mask.any():
        return None
    s = np.where(mask, score, -np.inf)
    return int(np.argmax(s))  # 동점이면 앞 행(= 식별자 순서가 앞선 참조)


def counts(responses: list[Response]) -> tuple[int, int, int, int]:
    """(평가 수, 건너뛰기 수, 비교 수, 참조 항목 수)."""
    ratings = sum(1 for r in responses if r.kind == "rating")
    skips = sum(1 for r in responses if r.kind == "skip")
    pairs = sum(1 for r in responses if r.kind == "pair")
    return ratings, skips, pairs, ratings + skips


def pair_due(config: EngineConfig, ratings: int, pairs_done: int) -> bool:
    if ratings < config.pair_start_after or pairs_done >= config.pair_max:
        return False
    allowed = min(config.pair_max, 1 + (ratings - config.pair_start_after) // config.pair_every)
    return pairs_done < allowed


def choose_pair(
    release: Release, responses: list[Response], liked: list[int], ctx: SessionContext
) -> Pair | None:
    if len(liked) < 2 or not release.pairs:
        return None
    shown = {r.pair_id for r in responses if r.kind == "pair"}
    excluded = set(ctx.excluded_reference_ids)
    by_attr: dict[str, list[Pair]] = {}
    for p in release.pairs:
        if p.id in shown or p.a in excluded or p.b in excluded:
            continue
        c = release.concept(p.attribute)
        if c is None or c.status != "reviewed":
            continue
        by_attr.setdefault(p.attribute, []).append(p)
    if not by_attr:
        return None
    variances = []
    for attr in sorted(by_attr):
        vals = release.attributes[liked, release.attribute_column[attr]].astype(np.float64)
        vals = vals[~np.isnan(vals)]
        if len(vals) >= 2:
            variances.append((-float(np.var(vals)), attr))
    variances.sort()
    sim = release.sim64()
    for _, attr in variances:
        best: tuple[float, str, Pair] | None = None
        for p in by_attr[attr]:
            ra, rb = release.ref_index[p.a], release.ref_index[p.b]
            score = float((sim[ra, liked].max() + sim[rb, liked].max()) / 2.0)
            key = (-score, p.id, p)
            if best is None or key[:2] < best[:2]:
                best = key
        if best is not None:
            return best[2]
    return None


def focus_mask(release: Release, ctx: SessionContext, threshold: float) -> NDArray[np.bool_] | None:
    rows = [release.ref_index[r] for r in ctx.focus_reference_ids if r in release.ref_index]
    if ctx.entry_path != "deepen" or not rows:
        return None
    return release.sim64()[:, rows].max(axis=1) >= threshold


def next_item(
    release: Release,
    responses: list[Response],
    config: EngineConfig,
    ctx: SessionContext,
    gp: GPResult,
    clusters: list[Group],
    liked: list[int],
) -> NextItem:
    ratings, _skips, pairs_done, ref_items = counts(responses)
    if ratings >= config.rating_limit:
        return NextItem(kind="done", reason="limit")
    seen = seen_rows(release, responses)
    eligible = eligible_mask(release, ctx, seen)
    if not eligible.any():
        return NextItem(kind="done", reason="exhausted")

    def ref_item(row: int, slot: str) -> NextItem:
        rid = release.references[row].id
        return NextItem(kind="reference", slot=slot, reference_id=rid, chips=release.chips.get(rid, ()))  # type: ignore[arg-type]

    # 비교 쌍
    if pair_due(config, ratings, pairs_done) and responses and responses[-1].kind != "pair":
        p = choose_pair(release, responses, liked, ctx)
        if p is not None:
            return NextItem(kind="pair", slot="pair", pair=p)

    # 첫 12장
    if ref_items < config.seed_count and release.seeds:
        seeds = release.seeds[ctx.seed_set % len(release.seeds)]
        for rid in seeds:
            row = release.ref_index.get(rid)
            if row is not None and eligible[row]:
                return ref_item(row, "seed")

    position = max(0, ref_items - config.seed_count)
    cycle = config.slot_cycle
    slot = cycle[position % len(cycle)]
    threshold = release.cluster_threshold(config.cluster_percentile)
    fmask = focus_mask(release, ctx, threshold)
    sim = release.sim64()

    def restricted(mask: NDArray[np.bool_]) -> NDArray[np.bool_]:
        if fmask is None:
            return mask
        m2 = mask & fmask
        return m2 if m2.any() else mask

    if slot == "fit":
        # 아직 3장이 안 된 묶음(아직 묶이지 않은 취향)도 차례에 넣어, 새로 생기는 취향이 굶지 않게 한다
        like_clusters = sorted(clusters, key=lambda g: (-len(g.rows), g.rows[0]))
        base = restricted(eligible)
        if like_clusters and liked:
            fit_turn = sum(1 for i in range(position) if cycle[i % len(cycle)] == "fit")
            liked_arr = np.array(liked)
            nearest = liked_arr[np.argmax(sim[:, liked_arr], axis=1)]
            owner = {r: gi for gi, g in enumerate(like_clusters) for r in g.rows}
            nearest_owner = np.array([owner.get(int(r), -1) for r in nearest])
            for k in range(len(like_clusters)):
                gi = (fit_turn + k) % len(like_clusters)
                members = list(like_clusters[gi].rows)
                close = sim[:, members].max(axis=1) >= threshold
                mask = base & (nearest_owner == gi) & close
                row = _argmax(gp.mu, mask)
                if row is not None:
                    return ref_item(row, "fit")
        row = _argmax(gp.mu, base)
        return ref_item(row, "fit") if row is not None else NextItem(kind="done", reason="exhausted")

    if slot == "info":
        row = _argmax(gp.info_gain, restricted(eligible))
        return ref_item(row, "info") if row is not None else NextItem(kind="done", reason="exhausted")

    if slot == "novel":
        seen_list = sorted(seen)
        closeness = sim[:, seen_list].max(axis=1) if seen_list else np.zeros(len(release.references))
        mask = eligible & (gp.mu >= config.novel_min_mu)
        if not mask.any():
            mask = eligible
        row = _argmax(-closeness, mask)
        return ref_item(row, "novel") if row is not None else NextItem(kind="done", reason="exhausted")

    # diverse
    shown: dict[str, int] = {}
    for row in seen:
        st = release.references[row].stratum
        shown[st] = shown.get(st, 0) + 1
    strata = sorted(set(release.strata.tolist()), key=lambda s: (shown.get(s, 0), s))
    for st in strata:
        mask = eligible & (release.strata == st)
        row = _argmax(gp.mu, mask)
        if row is not None:
            return ref_item(row, "diverse")
    return NextItem(kind="done", reason="exhausted")
