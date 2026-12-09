"""같은 응답, 같은 릴리스, 같은 설정으로 다시 계산한 스냅숏은 저장된 것과 바이트 단위로 같다."""

from __future__ import annotations

from api.models import ProfileVersion, TasteSession
from api.testing import API, make_client, preference, run_ratings, snapshot_digest
from engine.release import Release
from engine.session import build_snapshot
from engine.version import canonical_json
from tests.conftest import FIXTURE


def test_replay_is_byte_identical(client, fixture_release: Release) -> None:
    sid = client.post(f"{API}/sessions", json={"entry_path": "new"}).json()["id"]
    run_ratings(client, sid, 40, preference(fixture_release))
    # 고친 답이 있어도 같아야 한다
    hist = client.get(f"{API}/sessions/{sid}/history").json()["items"]
    rated = next(h for h in hist if h["kind"] == "rating")
    client.put(f"{API}/sessions/{sid}/responses/{rated['id']}", json={"rating": -2})
    vid = client.post(f"{API}/sessions/{sid}/finish").json()["profile_version_id"]
    st = client.app.state.egt  # type: ignore[attr-defined]
    db = client.app.state.session_factory()
    try:
        v = db.get(ProfileVersion, vid)
        sess = db.get(TasteSession, sid)
        assert v is not None and sess is not None
        resps = st.to_engine(st.effective_rows(db, sid))
        again = build_snapshot(fixture_release, resps, st.config, st.context(db, sess))
        assert canonical_json(again) == canonical_json(v.snapshot)
        # 서버를 다시 띄운 것과 같은 상황(캐시 없음)에서도 같다
        fresh = make_client(FIXTURE, release=fixture_release)
        st2 = fresh.app.state.egt  # type: ignore[attr-defined]
        again2 = build_snapshot(fixture_release, resps, st2.config, st2.context(db, sess))
        assert snapshot_digest(again2) == snapshot_digest(v.snapshot)
    finally:
        db.close()
