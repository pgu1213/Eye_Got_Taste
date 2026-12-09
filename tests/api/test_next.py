"""next는 같은 상태에서 몇 번을 불러도 같은 항목. 응답을 저장해야 넘어간다."""

from __future__ import annotations

from api.testing import API, answer_next, preference
from engine.release import Release


def test_next_is_idempotent_and_advances_only_on_answer(client, fixture_release: Release) -> None:
    sid = client.post(f"{API}/sessions", json={"entry_path": "new"}).json()["id"]
    rate = preference(fixture_release)
    seen = []
    for _ in range(20):
        a = client.get(f"{API}/sessions/{sid}/next").json()
        b = client.get(f"{API}/sessions/{sid}/next").json()
        c = client.get(f"{API}/sessions/{sid}/next").json()
        assert a == b == c
        seen.append(a)
        answer_next(client, sid, a, rate)
    ids = [x["reference"]["id"] for x in seen if x["kind"] == "reference"]
    assert len(ids) == len(set(ids)), "이미 본 이미지가 다시 나왔습니다"


def test_stale_answer_is_rejected(client, fixture_release: Release) -> None:
    sid = client.post(f"{API}/sessions", json={"entry_path": "new"}).json()["id"]
    nxt = client.get(f"{API}/sessions/{sid}/next").json()
    other = next(r.id for r in fixture_release.references if r.id != nxt["reference"]["id"])
    r = client.post(
        f"{API}/sessions/{sid}/responses", json={"kind": "rating", "reference_id": other, "rating": 1}
    )
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "stale_item"


def test_edit_previous_answer_keeps_history(client, fixture_release: Release) -> None:
    sid = client.post(f"{API}/sessions", json={"entry_path": "new"}).json()["id"]
    rate = preference(fixture_release)
    first = client.get(f"{API}/sessions/{sid}/next").json()
    saved = answer_next(client, sid, first, rate)
    assert saved is not None
    r = client.put(f"{API}/sessions/{sid}/responses/{saved['id']}", json={"rating": 2})
    assert r.status_code == 200, r.text
    hist = client.get(f"{API}/sessions/{sid}/history").json()
    assert hist["items"][0]["rating"] == 2
    st = client.get(f"{API}/sessions/{sid}").json()
    assert st["counts"]["ratings"] == 1
