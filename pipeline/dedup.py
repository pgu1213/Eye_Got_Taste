"""지각 해시 중복 제거와 갈래·작가·세기 상한 (구현 명세 W2).

- pHash: 32×32 회색조의 2차원 DCT에서 왼쪽 위 8×8 계수를 중앙값과 비교한 64비트.
- 해밍 거리 6 이하인 쌍은 하나만 남긴다.
- 한 갈래가 전체의 20%, 한 작가가 5장, 한 세기가 35%를 넘지 않는다.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from PIL import Image
from scipy.fft import dct

PHASH_MAX_DISTANCE = 6
STRATUM_SHARE = 0.20
CREATOR_MAX = 5
CENTURY_SHARE = 0.35

_UNKNOWN_CREATOR = re.compile(r"^(unknown|anonymous|unidentified|artist unknown)\b", re.IGNORECASE)


def phash(image: Image.Image) -> str:
    g = image.convert("L").resize((32, 32), Image.Resampling.LANCZOS)
    a = np.asarray(g, dtype=np.float64)
    d = np.asarray(dct(dct(a, axis=0, norm="ortho"), axis=1, norm="ortho"), dtype=np.float64)
    low = d[:8, :8]
    bits = (low > np.median(low)).flatten()
    value = 0
    for b in bits:
        value = (value << 1) | int(b)
    return f"{value:016x}"


def hamming(a: str, b: str) -> int:
    return (int(a, 16) ^ int(b, 16)).bit_count()


def creator_key(creator: str | None) -> str | None:
    """작가 상한에 쓰는 열쇠. 작가 미상은 한 사람이 아니므로 None(상한 없음)."""
    if not creator:
        return None
    name = creator.strip()
    if not name or _UNKNOWN_CREATOR.match(name):
        return None
    return name.casefold()


def century(date_start: Any, date_end: Any) -> str:
    """연대의 가운데 해로 세기를 정한다. 기원전은 음수. 연대가 없으면 'unknown'."""
    ys = [int(y) for y in (date_start, date_end) if isinstance(y, int | float) and not math.isnan(y)]
    if not ys:
        return "unknown"
    mid = sum(ys) / len(ys)
    if mid > 0:
        return str(math.floor((mid - 1) / 100) + 1)
    return str(-(math.floor(-mid / 100) + 1))


def caps_for(total: int) -> dict[str, int]:
    return {
        "stratum": max(1, math.floor(STRATUM_SHARE * total)),
        "creator": CREATOR_MAX,
        "century": max(1, math.floor(CENTURY_SHARE * total)),
    }


def group_keys(c: dict[str, Any]) -> dict[str, str | None]:
    return {
        "stratum": c["stratum"],
        "creator": creator_key(c.get("creator")),
        "century": century(c.get("date_start"), c.get("date_end")),
    }


@dataclass
class Selection:
    accepted: list[dict[str, Any]] = field(default_factory=list)
    duplicates: list[tuple[str, str, int]] = field(default_factory=list)  # (버린 것, 남긴 것, 거리)
    skipped_caps: Counter[str] = field(default_factory=Counter)
    trimmed: list[str] = field(default_factory=list)


class Selector:
    """우선순위 순서로 후보를 받아 상한과 중복을 지키며 고른다."""

    def __init__(self, target: int) -> None:
        self.target = target
        self.caps = caps_for(target)
        self.counts: dict[str, Counter[str]] = {k: Counter() for k in self.caps}
        self.sel = Selection()
        self._hashes: list[tuple[str, str]] = []  # (phash, id)
        self._sha: dict[str, str] = {}

    @property
    def full(self) -> bool:
        return len(self.sel.accepted) >= self.target

    def blocked_by_caps(self, c: dict[str, Any]) -> str | None:
        for kind, key in group_keys(c).items():
            if key is not None and self.counts[kind][key] >= self.caps[kind]:
                return kind
        return None

    def duplicate_of(self, c: dict[str, Any]) -> tuple[str, int] | None:
        sha = c["image"]["sha256"]
        if sha in self._sha:
            return self._sha[sha], 0
        best: tuple[str, int] | None = None
        for h, rid in self._hashes:
            d = hamming(h, c["image"]["phash"])
            if d <= PHASH_MAX_DISTANCE and (best is None or d < best[1]):
                best = (rid, d)
        return best

    def accept(self, c: dict[str, Any]) -> None:
        self.sel.accepted.append(c)
        for kind, key in group_keys(c).items():
            if key is not None:
                self.counts[kind][key] += 1
        self._hashes.append((c["image"]["phash"], c["id"]))
        self._sha[c["image"]["sha256"]] = c["id"]

    def finish(self) -> Selection:
        """목표보다 적게 모였으면 실제 수 기준으로 상한을 다시 계산해 넘친 것을 뒤에서부터 뺀다."""
        acc = self.sel.accepted
        while True:
            caps = caps_for(len(acc))
            over = None
            for kind in caps:
                cnt = Counter(k for c in acc if (k := group_keys(c)[kind]) is not None)
                for key, n in cnt.items():
                    if n > caps[kind]:
                        over = (kind, key)
                        break
                if over:
                    break
            if over is None:
                break
            kind, key = over
            for i in range(len(acc) - 1, -1, -1):
                if group_keys(acc[i])[kind] == key:
                    self.sel.trimmed.append(acc[i]["id"])
                    del acc[i]
                    break
        return self.sel


def violations(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """완료 기준 3: 상한 위반과 중복 쌍을 처음부터 다시 센다."""
    n = len(rows)
    caps = caps_for(n)
    out: dict[str, Any] = {"n": n, "caps": caps}
    for kind in caps:
        cnt = Counter(k for r in rows if (k := group_keys(r)[kind]) is not None)
        out[f"{kind}_over"] = {k: v for k, v in cnt.items() if v > caps[kind]}
        out[f"{kind}_max"] = max(cnt.values()) if cnt else 0
    dups = []
    hashes = [(r["image"]["phash"], r["id"]) for r in rows]
    for i in range(len(hashes)):
        for j in range(i + 1, len(hashes)):
            d = hamming(hashes[i][0], hashes[j][0])
            if d <= PHASH_MAX_DISTANCE:
                dups.append((hashes[i][1], hashes[j][1], d))
    out["duplicate_pairs"] = dups
    out["ok"] = not dups and not any(out[f"{k}_over"] for k in caps)
    return out


def interleave(groups: dict[str, list[dict[str, Any]]], order: Iterable[str]) -> list[dict[str, Any]]:
    """갈래마다 정해진 순서의 목록을 번갈아 하나씩 꺼내 한 줄로 만든다."""
    order = [g for g in order if g in groups]
    idx = dict.fromkeys(order, 0)
    out: list[dict[str, Any]] = []
    while True:
        moved = False
        for g in order:
            if idx[g] < len(groups[g]):
                out.append(groups[g][idx[g]])
                idx[g] += 1
                moved = True
        if not moved:
            return out
