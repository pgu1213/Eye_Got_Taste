"""남의 세션, 프로필, 가이드는 404. 관리자 경로는 관리자가 아니면 403(로그인 전 401)."""

from __future__ import annotations

from api.testing import API
from engine.release import Release
from tests.api.conftest import finished_profile, other_browser


def test_other_users_resources_are_404(client, fixture_release: Release) -> None:
    mine = finished_profile(client, fixture_release)
    cid = mine["clusters"][0]["id"]
    g = client.post(f"{API}/guides", json={"profile_version_id": mine["vid"], "primary_cluster_id": cid})
    assert g.status_code == 201, g.text
    gid = g.json()["id"]
    stranger = other_browser(client)
    stranger.post(f"{API}/sessions", json={"entry_path": "new"})
    paths = [
        f"/sessions/{mine['sid']}",
        f"/sessions/{mine['sid']}/next",
        f"/sessions/{mine['sid']}/interim",
        f"/sessions/{mine['sid']}/history",
        f"/profile-versions/{mine['vid']}",
        f"/profile-versions/{mine['vid']}/diff",
        f"/profile-versions/{mine['vid']}/clusters/{cid}",
        f"/profile-versions/{mine['vid']}/guides",
        f"/guides/{gid}",
        f"/guides/{gid}/brief",
        f"/guides/{gid}/tokens",
    ]
    for p in paths:
        r = stranger.get(API + p)
        assert r.status_code == 404, (p, r.status_code)
        assert r.json()["error"]["code"] == "not_found"
    assert stranger.post(f"{API}/sessions/{mine['sid']}/finish").status_code == 404
    assert (
        stranger.post(
            f"{API}/profile-versions/{mine['vid']}/decision", json={"decision": "reject"}
        ).status_code
        == 404
    )
    assert (
        stranger.post(
            f"{API}/guides", json={"profile_version_id": mine["vid"], "primary_cluster_id": cid}
        ).status_code
        == 404
    )
    # 로그인한 다른 계정도 마찬가지
    stranger.post(f"{API}/auth/signup", json={"email": "other@example.com", "password": "password123"})
    assert stranger.get(f"{API}/profile-versions/{mine['vid']}").status_code == 404
    # 주인은 볼 수 있다
    assert client.get(f"{API}/guides/{gid}").status_code == 200


def test_admin_requires_admin(client) -> None:
    assert client.get(f"{API}/admin/overview").status_code == 401
    client.post(f"{API}/auth/signup", json={"email": "user@example.com", "password": "password123"})
    for p in (
        "/admin/overview",
        "/admin/concepts",
        "/admin/references",
        "/admin/annotation/next",
        "/admin/agreement",
        "/admin/export/kb-changes",
    ):
        r = client.get(API + p)
        assert r.status_code == 403, p
        assert r.json()["error"]["code"] == "forbidden"
    admin = other_browser(client)
    r = admin.post(f"{API}/auth/signup", json={"email": "admin@example.com", "password": "password123"})
    assert r.json()["user"]["role"] == "admin"
    for p in (
        "/admin/overview",
        "/admin/concepts",
        "/admin/references",
        "/admin/annotation/next",
        "/admin/agreement",
        "/admin/export/kb-changes",
    ):
        assert admin.get(API + p).status_code == 200, p
