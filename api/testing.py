"""검사와 데모가 함께 쓰는 도구: 메모리 데이터베이스로 앱을 띄우고, 가상 사용자로 평가를 진행한다."""

from __future__ import annotations

import dataclasses
import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from api.main import create_app
from api.settings import Settings, get_settings
from engine.release import Release, load_release

API = "/api/v1"


def testing_settings(release_dir: Path | str | None = None, **over: Any) -> Settings:
    base = get_settings()
    s = dataclasses.replace(
        base,
        db_url="sqlite://",
        secret="test-secret-" + "x" * 32,
        release_dir=Path(release_dir) if release_dir else base.release_dir,
        admin_emails=frozenset({"admin@example.com"}),
        cookie_secure=False,
    )
    return dataclasses.replace(s, **over) if over else s


def make_client(
    release_dir: Path | str | None = None, *, release: Release | None = None, **over: Any
) -> TestClient:
    s = testing_settings(release_dir, **over)
    app = create_app(s, release=release, create_tables=True)
    return TestClient(app)


def preference(release: Release, liked_rows: set[int] | None = None) -> Callable[[str], int]:
    """참조 식별자 → 평가(−2~+2). 기본은 스타일 공간의 첫 두 주성분 방향을 좋아하는 가상 사용자."""
    import numpy as np

    style = np.asarray(release.style, dtype=np.float64)
    if liked_rows:
        center = style[sorted(liked_rows)].mean(axis=0)
    else:
        center = style[0]
    score = style @ center
    qs = np.quantile(score, [0.2, 0.45, 0.65, 0.85])

    def rate(reference_id: str) -> int:
        s = score[release.ref_index[reference_id]]
        return int(np.searchsorted(qs, s)) - 2

    return rate


def answer_next(
    client: TestClient, sid: str, nxt: dict[str, Any], rate: Callable[[str], int]
) -> dict[str, Any] | None:
    if nxt["kind"] == "reference":
        rid = nxt["reference"]["id"]
        r = rate(rid)
        body: dict[str, Any] = {"kind": "rating", "reference_id": rid, "rating": r}
        if r > 0 and nxt.get("chips"):
            ch = nxt["chips"][0]
            body["reasons"] = [{"attribute": ch["attribute"], "pole": ch["pole"]}]
    elif nxt["kind"] == "pair":
        a, b = nxt["pair"]["a"]["id"], nxt["pair"]["b"]["id"]
        ra, rb = rate(a), rate(b)
        body = {
            "kind": "pair",
            "pair_id": nxt["pair"]["id"],
            "choice": "a" if ra > rb else ("b" if rb > ra else "neither"),
        }
    else:
        return None
    resp = client.post(f"{API}/sessions/{sid}/responses", json=body)
    resp.raise_for_status()
    return resp.json()


def run_ratings(
    client: TestClient, sid: str, steps: int, rate: Callable[[str], int], collect: list[str] | None = None
) -> int:
    done = 0
    for _ in range(steps):
        r = client.get(f"{API}/sessions/{sid}/next")
        r.raise_for_status()
        nxt = r.json()
        if collect is not None:
            collect.append(r.text)
        if answer_next(client, sid, nxt, rate) is None:
            break
        done += 1
        if collect is not None and done % 5 == 0:
            for path in ("", "/interim", "/history?limit=10"):
                rr = client.get(f"{API}/sessions/{sid}{path}")
                if rr.status_code == 200:
                    collect.append(rr.text)
    return done


def rating_phase_texts(path: Path | str, steps: int = 45) -> list[str]:
    """평가 중 API 응답(next, interim, history, 세션 상태)의 본문을 모은다. 양식 이름 누출 검사용."""
    rel = load_release(path, verify=False)
    client = make_client(path, release=rel)
    r = client.post(f"{API}/sessions", json={"entry_path": "new", "domain": "domain.web"})
    r.raise_for_status()
    texts = [r.text]
    run_ratings(client, r.json()["id"], steps, preference(rel), texts)
    return texts


def snapshot_digest(snapshot: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
