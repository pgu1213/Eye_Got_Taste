"""`uv run python -m api.demo`: 견본 릴리스로 세션 생성부터 요청서까지 한 번에 돌리고 각 단계 요약을 출력한다.

메모리 데이터베이스를 쓰므로 아무것도 남기지 않는다. W6 완료 기준 2번.
"""

from __future__ import annotations

import sys
import time

from api.testing import API, answer_next, make_client, preference
from engine.release import load_release


def main(release_dir: str = "data/release/fixture") -> int:
    t0 = time.perf_counter()
    rel = load_release(release_dir)
    c = make_client(release_dir, release=rel)
    rate = preference(rel)
    meta = c.get(f"{API}/meta").json()
    print(
        f"1. 메타: 지식 베이스 {meta['kb_version']}, 엔진 설정 {meta['engine_config_version']}, 참조 {meta['release']['references']}장"
    )
    s = c.post(f"{API}/sessions", json={"entry_path": "new", "domain": "domain.web"}).json()
    sid = s["id"]
    print(f"2. 세션 생성: {sid[:8]}… 진입 경로 {s['entry_path']}")
    ratings = pairs = 0
    guard = 0
    # 평가 30회와 비교 2회를 채울 때까지 진행한다(비교 쌍은 평가 16회 뒤부터 6회마다 나온다)
    while (ratings < 30 or pairs < 2) and guard < 120:
        guard += 1
        nxt = c.get(f"{API}/sessions/{sid}/next").json()
        if answer_next(c, sid, nxt, rate) is None:
            break
        if nxt["kind"] == "pair":
            pairs += 1
        elif nxt["kind"] == "reference":
            ratings += 1
    st = c.get(f"{API}/sessions/{sid}").json()
    print(
        f"3. 평가 {st['counts']['ratings']}회, 비교 {st['counts']['pairs']}회, 좋아함 {st['counts']['likes']}장. 다음 단계 안내: {st['guidance']['next_step']}"
    )
    interim = c.get(f"{API}/sessions/{sid}/interim").json()
    print(
        f"4. 중간 결과: 묶음 {len(interim['groups'])}개 "
        + ", ".join(
            " · ".join(a["label"]["ko"] for a in g["attributes"][:2]) or "(속성 없음)"
            for g in interim["groups"]
        )
    )
    fin = c.post(f"{API}/sessions/{sid}/finish").json()
    vid = fin["profile_version_id"]
    v = c.get(f"{API}/profile-versions/{vid}").json()
    print(
        f"5. 마무리: 초안 버전 {v['version']['number']}, 취향 묶음 {len(v['clusters'])}개, 피하는 방향 {len(v['avoid'])}개"
    )
    for cl in v["clusters"]:
        print(
            f"   - {cl['key']} {cl['title']['ko']} (강도 {cl['display_tier']}, 상태 {cl['status']}, 이미지 {cl['size']}장)"
        )
    d = c.post(f"{API}/profile-versions/{vid}/decision", json={"decision": "approve"}).json()
    print(f"6. 승인: 상태 {d['status']}, 차이 항목 {len(d['items'])}개")
    v = c.get(f"{API}/profile-versions/{vid}").json()
    if not v["clusters"]:
        print("취향 묶음이 없어 가이드를 만들 수 없습니다")
        return 1
    prim = v["clusters"][0]["id"]
    sec = v["clusters"][1]["id"] if len(v["clusters"]) > 1 else None
    g = c.post(
        f"{API}/guides",
        json={
            "profile_version_id": vid,
            "domain": "domain.web",
            "primary_cluster_id": prim,
            "secondary_cluster_id": sec,
        },
    )
    if g.status_code != 201:
        print(f"7. 가이드 생성 실패: {g.status_code} {g.text[:400]}")
        return 1
    gj = g.json()
    print(
        "7. 가이드 생성: 검증 "
        + ", ".join(f"{x['id']} {'통과' if x['passed'] else '실패'}" for x in gj["validation"])
    )
    col = gj["tokens"]["color"]
    print(
        f"   배경 {col['background']['$value']['hex']}, 글자 {col['text']['$value']['hex']}, 강조 {col['accent']['$value']['hex']}, 해시 {gj['content_hash'][:12]}"
    )
    for target in ("ai", "designer"):
        for lang in ("ko", "en"):
            b = c.get(f"{API}/guides/{gj['id']}/brief", params={"target": target, "lang": lang}).json()
            first = b["text"].splitlines()[0]
            print(f"8. 요청서 {target}/{lang}: {len(b['text'])}자, 첫 줄 '{first}'")
    tok = c.get(f"{API}/guides/{gj['id']}/tokens", params={"format": "css"})
    print(
        f"9. 토큰 CSS {len(tok.text)}자 ({tok.headers.get('content-type')}). 전체 {time.perf_counter() - t0:.1f}초"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
