"""next 응답 시간: 참조 1,000장, 응답 60개에서 중앙값 150ms 이하."""

from __future__ import annotations

import statistics
import time

from api.testing import API, answer_next, make_client
from tests.conftest import FIXTURE, make_big_release


def test_next_latency_median_under_150ms() -> None:
    rel, labels = make_big_release()
    c = make_client(FIXTURE, release=rel)
    sid = c.post(f"{API}/sessions", json={"entry_path": "new"}).json()["id"]

    def rate(rid: str) -> int:
        return 2 if labels[rel.ref_index[rid]] in (0, 1) else -1

    for _ in range(60):
        nxt = c.get(f"{API}/sessions/{sid}/next").json()
        answer_next(c, sid, nxt, rate)
    times = []
    for _ in range(7):
        # 캐시를 비우고 매번 다시 계산하는 경우를 잰다
        c.app.state.egt._cache.clear()  # type: ignore[attr-defined]
        t = time.perf_counter()
        r = c.get(f"{API}/sessions/{sid}/next")
        times.append((time.perf_counter() - t) * 1000)
        assert r.status_code == 200
    med = statistics.median(times)
    assert med <= 150, f"중앙값 {med:.0f}ms"
