"""가입, 로그인 제한, 임시 세션 옮기기, 계정 삭제."""

from __future__ import annotations

from sqlalchemy import func, select

from api.models import ProfileVersion, ResponseRow, TasteSession
from api.testing import API, preference, run_ratings
from engine.release import Release
from tests.api.conftest import finished_profile, other_browser


def test_login_rate_limit(client) -> None:
    client.post(f"{API}/auth/signup", json={"email": "rl@example.com", "password": "password123"})
    c2 = other_browser(client)
    codes = [
        c2.post(f"{API}/auth/login", json={"email": "rl@example.com", "password": "wrong-pass"}).status_code
        for _ in range(10)
    ]
    assert codes == [401] * 10
    r = c2.post(f"{API}/auth/login", json={"email": "rl@example.com", "password": "password123"})
    assert r.status_code == 429
    assert r.json()["error"]["code"] == "too_many_attempts"


def test_cookies_are_httponly_lax(client) -> None:
    r = client.post(f"{API}/sessions", json={"entry_path": "new"})
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie


def test_signup_adopts_anonymous_and_new_results_wait_as_draft(client, fixture_release: Release) -> None:
    first = finished_profile(client, fixture_release)
    me = client.post(
        f"{API}/auth/signup", json={"email": "move@example.com", "password": "password123"}
    ).json()
    assert me["profile"]["approved"]["id"] == first["vid"]
    assert any(s["id"] == first["sid"] for s in me["sessions"])
    # 다른 브라우저에서 임시로 새 세션을 끝낸 뒤 로그인하면, 결과는 초안으로 들어가 승인을 기다린다
    b = other_browser(client)
    s = b.post(f"{API}/sessions", json={"entry_path": "new"}).json()
    run_ratings(b, s["id"], 32, preference(fixture_release))
    b.post(f"{API}/sessions/{s['id']}/finish")
    me2 = b.post(f"{API}/auth/login", json={"email": "move@example.com", "password": "password123"}).json()
    assert me2["profile"]["approved"]["id"] == first["vid"]
    assert len(me2["profile"]["drafts"]) == 1
    draft = me2["profile"]["drafts"][0]
    assert draft["parent_version_id"] == first["vid"]
    d = b.get(f"{API}/profile-versions/{draft['id']}/diff").json()
    assert d["status"] == "draft" and d["items"]


def test_delete_me_removes_everything(client, fixture_release: Release) -> None:
    finished_profile(client, fixture_release)
    client.post(f"{API}/auth/signup", json={"email": "bye@example.com", "password": "password123"})
    r = client.delete(f"{API}/me")
    assert r.status_code == 200
    db = client.app.state.session_factory()
    try:
        assert db.execute(select(func.count()).select_from(TasteSession)).scalar_one() == 0
        assert db.execute(select(func.count()).select_from(ResponseRow)).scalar_one() == 0
        assert db.execute(select(func.count()).select_from(ProfileVersion)).scalar_one() == 0
    finally:
        db.close()
    assert client.get(f"{API}/me").json()["user"] is None
