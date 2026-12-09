"""API 검사 공용: 견본 릴리스로 띄운 앱과 가상 사용자."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from api.testing import API, make_client, preference, run_ratings
from engine.release import Release
from tests.conftest import FIXTURE


@pytest.fixture()
def client(fixture_release: Release) -> TestClient:
    return make_client(FIXTURE, release=fixture_release)


def new_client(release: Release) -> TestClient:
    """같은 앱(같은 데이터베이스)을 쓰는 새 브라우저(쿠키 없음)."""
    return make_client(FIXTURE, release=release)


def other_browser(c: TestClient) -> TestClient:
    return TestClient(c.app)


def finished_profile(c: TestClient, release: Release, steps: int = 36) -> dict[str, Any]:
    """세션을 만들고 평가한 뒤 마무리하고 승인한다. {sid, vid, clusters}."""
    s = c.post(f"{API}/sessions", json={"entry_path": "new", "domain": "domain.web"}).json()
    run_ratings(c, s["id"], steps, preference(release))
    fin = c.post(f"{API}/sessions/{s['id']}/finish").json()
    vid = fin["profile_version_id"]
    r = c.post(f"{API}/profile-versions/{vid}/decision", json={"decision": "approve"})
    assert r.status_code == 200, r.text
    v = c.get(f"{API}/profile-versions/{vid}").json()
    return {"sid": s["id"], "vid": vid, "clusters": v["clusters"]}
