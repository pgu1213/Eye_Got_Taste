"""주석 모드: 다른 주석자의 값과 모델 값이 응답에 없다. 신고는 즉시 노출에서 빠진다."""

from __future__ import annotations

import json

from api.testing import API
from engine.release import Release
from tests.api.conftest import other_browser


def _admin(c, email: str):
    b = other_browser(c)
    b.post(f"{API}/auth/signup", json={"email": email, "password": "password123"})
    return b


def test_annotation_mode_hides_other_annotators_and_model_values(
    client, fixture_release: Release, monkeypatch
) -> None:
    from api.settings import Settings

    st: Settings = client.app.state.settings
    client.app.state.settings = type(st)(
        **{**st.__dict__, "admin_emails": frozenset({"admin@example.com", "ann2@example.com"})}
    )
    a1 = _admin(client, "admin@example.com")
    a2 = _admin(client, "ann2@example.com")
    n1 = a1.get(f"{API}/admin/annotation/next").json()
    ref = n1["reference"]["id"]
    vals = [{"attribute_id": x["id"], "value": 5} for x in n1["attributes"]]
    assert a1.post(f"{API}/admin/annotation", json={"reference_id": ref, "values": vals}).status_code == 201
    n2 = a2.get(f"{API}/admin/annotation/next").json()
    text = json.dumps(n2, ensure_ascii=False)
    # 모델 값(현재 속성 값)과 다른 주석자의 값, 출처 기록이 없다
    assert '"value"' not in text
    r = fixture_release.reference(n2["reference"]["id"])
    assert r is not None
    assert r.title not in text and r.creator not in text
    assert n1["done"] == 0 and a1.get(f"{API}/admin/annotation/next").json()["done"] == 1
    assert a2.get(f"{API}/admin/annotation/next").json()["done"] == 0


def test_flag_hides_reference_immediately(client, fixture_release: Release) -> None:
    sid = client.post(f"{API}/sessions", json={"entry_path": "new"}).json()["id"]
    nxt = client.get(f"{API}/sessions/{sid}/next").json()
    rid = nxt["reference"]["id"]
    assert client.get(f"{API}/media/{rid}?w=480").status_code == 200
    assert client.post(f"{API}/references/{rid}/flag", json={"reason": "부적절"}).status_code == 201
    assert client.get(f"{API}/media/{rid}?w=480").status_code == 404
    nxt2 = client.get(f"{API}/sessions/{sid}/next").json()
    assert nxt2["reference"]["id"] != rid
