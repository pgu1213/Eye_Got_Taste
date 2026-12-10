"""python -m pipeline <명령>"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m pipeline")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_fx = sub.add_parser("fixture", help="합성 이미지 120장으로 견본 릴리스 만들기")
    p_fx.add_argument("--out", default="data/release/fixture")
    sub.add_parser("kb-lint", help="kb/ 원본 검사")
    p_vlm = sub.add_parser("vlm", help="VLM 단계 (허가 전에는 --dry-run만)")
    p_vlm.add_argument("--dry-run", action="store_true")
    p_vlm.add_argument("--release", default="data/release/fixture")
    p_vlm.add_argument("--images", type=int, default=None, help="대상 이미지 수를 직접 지정")
    p_as = sub.add_parser("annotation-sample", help="주석 표본 고정")
    p_as.add_argument("--n", type=int, default=150)
    p_as.add_argument("--seed", type=int, default=1)
    p_as.add_argument("--round", type=int, default=1, dest="round_")
    p_as.add_argument("--release", default="data/release/fixture")
    p_ag = sub.add_parser("agreement", help="주석 일치도 계산")
    p_ag.add_argument("--round", type=int, default=1, dest="round_")
    p_ag.add_argument("--annotations", default=None, help="주석 JSONL (기본: 데이터베이스)")
    p_pr = sub.add_parser("promote", help="승격 변경 파일 만들기")
    p_pr.add_argument("--round", type=int, default=1, dest="round_")
    p_pb = sub.add_parser("probes", help="H 주석으로 프로브 재학습")
    p_pb.add_argument("--labels", default="r1")
    p_pb.add_argument("--release", default="data/release/fixture")
    # ---- 데이터 갈래 W2~W4 (Eye_Got_Taste 환경에서 실행) ----
    p_st = sub.add_parser("source-types", help="출처 API의 실제 유형 목록 받기 (strata.yaml 대조용)")
    p_st.add_argument("--offline", action="store_true")
    p_co = sub.add_parser("collect", help="참조 이미지 수집과 권리 장부")
    p_co.add_argument("--target", type=int, default=1000)
    p_co.add_argument("--pages", type=int, default=4, help="선택자마다 받을 페이지 수(100건씩)")
    p_co.add_argument("--seed", type=int, default=20261209)
    p_co.add_argument("--offline", action="store_true", help="저장된 응답과 이미지만 사용")
    p_cm = sub.add_parser("collect-modern", help="1950년 이후 현대 이미지(Wikimedia Commons) 추가 수집")
    p_cm.add_argument("--seed", type=int, default=20261209)
    p_cm.add_argument("--offline", action="store_true", help="저장된 응답과 이미지만 사용")
    p_rs = sub.add_parser("review-sheets", help="현대 참조 검수용 묶음 그림 (data/review/)")
    p_rs.add_argument("--all", action="store_true", help="이미 검수한 것도 다시 그림")
    p_rs.add_argument("--lane", choices=["modern", "style", "ui"], default="modern", help="style: 양식 보강, ui: 화면")
    p_cs = sub.add_parser("collect-styles", help="양식 용어 기준 미술관 이미지 보강 (KB 0.3.0)")
    p_cs.add_argument("--offline", action="store_true")
    p_cg = sub.add_parser("collect-generated", help="Codex로 만든 추상 이미지(generated_refs.jsonl)를 수집 목록에 넣기 (KB 0.5.0)")
    p_cg.add_argument("--images", required=True, help="generated-refs 압축을 푼 폴더 (g0000a_960.webp 등)")
    p_cu = sub.add_parser("capture-ui", help="디자인 시스템 화면과 WebSight 표본을 Chromium으로 찍기 (KB 0.4.0)")
    p_cu.add_argument("--offline", action="store_true", help="WebSight는 저장된 행만 사용")
    p_cu.add_argument("--no-websight", action="store_true")
    p_ci = sub.add_parser("collect-ui", help="찍은 화면을 권리 장부와 수집 목록에 넣기 (KB 0.4.0)")
    p_ci.add_argument("--offline", action="store_true")
    p_ri = sub.add_parser("restore-images", help="장부의 주소로 이미지를 되살리고 sha256 확인")
    p_ri.add_argument("--sources", default="", help="쉼표로 구분한 출처만 (기본: 전부)")
    p_vr = sub.add_parser("verify-rights", help="장부 표본의 근거 주소를 다시 조회")
    p_vr.add_argument("--sample", type=int, default=30)
    p_vr.add_argument("--sources", default="", help="쉼표로 구분한 출처만 (기본: 전부)")
    p_sy = sub.add_parser("styles", help="기관 양식 용어 → AAT 정확 일치 → kb/concepts/styles/")
    p_sy.add_argument("--offline", action="store_true")
    p_em = sub.add_parser("embed", help="계측과 CSD, SigLIP 2, CLIP 임베딩")
    p_em.add_argument("--models", default="csd,siglip2,clip")
    p_em.add_argument("--batch", type=int, default=16)
    p_re = sub.add_parser("release", help="진짜 릴리스 만들기")
    p_re.add_argument("--version", required=True)
    p_re.add_argument("--style-space", default="auto", choices=["auto", "csd+siglip2", "siglip2-only"])
    p_re.add_argument("--out", default=None)
    p_re.add_argument("--domain-rounds", type=int, default=None, help="갈래 방향 제거 횟수를 고정 (기본: 자동)")
    args = ap.parse_args(argv)

    if args.cmd in {"source-types", "collect", "collect-modern", "collect-styles", "collect-generated", "capture-ui", "collect-ui", "review-sheets", "restore-images", "verify-rights", "styles", "embed", "release"}:
        return _data_lane(args)

    if args.cmd == "fixture":
        from pipeline.fixture import build_fixture, fixture_inputs
        from pipeline.release import build_release

        inputs = fixture_inputs()
        inputs.created_at = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
        m = build_release(inputs, Path(args.out))
        _ = build_fixture  # 재현 검사에서 쓰는 진입점
        c = m["metrics"]["counts"]
        print(
            f"견본 릴리스: {args.out} 참조 {c['references']}장, 쌍 {c['pairs']}개, 쌍이 있는 속성 {c['attributes_with_pairs']}개"
        )
        return 0
    if args.cmd == "kb-lint":
        from pipeline.kb import lint, load_kb

        errors = lint(load_kb())
        for e in errors:
            print(e)
        print("kb-lint 통과" if not errors else f"kb-lint 실패 {len(errors)}건")
        return 0 if not errors else 1
    if args.cmd == "vlm":
        from pipeline.vlm import main as vlm_main

        return vlm_main(dry_run=args.dry_run, release=args.release, images=args.images)
    if args.cmd in {"annotation-sample", "agreement", "promote", "probes"}:
        from pipeline import annotation

        return annotation.cli(args)
    return 2


def _data_lane(args: argparse.Namespace) -> int:
    import json

    from pipeline.http import PoliteClient
    from pipeline.ledger import COLLECTION, LEDGER, MANIFESTS, read_jsonl

    def dump(obj: object) -> str:
        return json.dumps(obj, ensure_ascii=False, indent=1, sort_keys=True)

    if args.cmd == "source-types":
        from pipeline.collect import probe_source_types

        with PoliteClient(offline=args.offline) as client:
            data = probe_source_types(client)
        print("시카고 유형:")
        for t in data["aic"]["artwork_types"]:
            print(f"  {t['title']}: {t['public_domain_with_image']}")
        print("클리블랜드 유형:")
        for t in data["cleveland"]["types"]:
            print(f"  {t['title']}: {t['cc0_with_image']}")
        print(f"저장: {MANIFESTS / 'source_types.json'}")
        return 0
    if args.cmd == "collect":
        from pipeline.collect import collect

        with PoliteClient(offline=args.offline) as client:
            rep = collect(client, args.target, pages=args.pages, seed=args.seed)
        print(
            dump(
                {
                    k: v
                    for k, v in rep.items()
                    if k not in {"queries", "duplicates_dropped", "download_failures"}
                }
            )
        )
        print(
            f"장부 {rep['accepted']}행, 새로 받은 이미지 {rep['downloaded_now']}장, 보낸 요청 {rep['requests_sent']}회"
        )
        ok = rep["accepted"] >= 800 and rep["checks"]["ok"] and set(rep["licenses"]) == {"CC0"}
        print("W2 완료 기준 1, 3: " + ("통과" if ok else "미달"))
        return 0 if ok else 1
    if args.cmd == "collect-modern":
        from pipeline.modern import collect_modern

        with PoliteClient(offline=args.offline) as client:
            rep = collect_modern(client, seed=args.seed)
        print(
            dump(
                {
                    k: v
                    for k, v in rep.items()
                    if k not in {"queries", "duplicates_dropped", "download_failures", "rejected_by_selector"}
                }
            )
        )
        for f in rep["download_failures"][:20]:
            print(f"  내려받기 실패 {f['id']}: {f['error']}")
        ok = rep["checks"]["ok"] and not rep["shortfall"] and not rep["pending"]
        print(f"현대 {rep['modern']}장 추가, 전체 {rep['total']}장, 보낸 요청 {rep['requests_sent']}회")
        if rep["pending"]:
            print(f"429로 대기 중인 이미지 {rep['pending']}장: 10분쯤 뒤 다시 실행하면 이어서 받습니다")
        print("상한과 중복 검사: " + ("통과" if rep["checks"]["ok"] else "위반"))
        if rep["shortfall"]:
            print(f"선택자별 모자람: {rep['shortfall']}")
        return 0 if ok else 1
    if args.cmd == "collect-styles":
        from pipeline.style_lane import collect_styles

        with PoliteClient(offline=args.offline) as client:
            rep = collect_styles(client)
        for term, st in rep["per_style"].items():
            print(f"  {term}: 있던 {st['had']} + 추가 {st['added']} = {st['now']}" + (f" (모자람 {st['short']})" if st["short"] else ""))
        for f in rep["download_failures"][:20]:
            print(f"  내려받기 실패 {f['id']}: {f['error']}")
        short = {t: st["short"] for t, st in rep["per_style"].items() if st["short"]}
        print(f"양식 보강 {rep['added']}장 추가, 전체 {rep['total']}장, 보낸 요청 {rep['requests_sent']}회")
        print("상한과 중복 검사: " + ("통과" if rep["checks"]["ok"] else "위반"))
        if short:
            print(f"양식별 모자람: {short}")
        return 0 if rep["checks"]["ok"] and not short else 1
    if args.cmd == "collect-generated":
        from pipeline.generated_lane import collect_generated

        rep = collect_generated(Path(args.images))
        print(dump(rep))
        return 0
    if args.cmd == "capture-ui":
        from pipeline.ui_lane import capture

        with PoliteClient(offline=args.offline) as client:
            got = capture(client, websight_too=not args.no_websight)
        print(f"찍은 화면: {dump(got)}")
        return 0
    if args.cmd == "collect-ui":
        from pipeline.ui_lane import collect_ui

        with PoliteClient(offline=args.offline) as client:
            rep = collect_ui(client)
        print(dump({k: v for k, v in rep.items() if k not in {"duplicates_dropped"}}))
        for d in rep["duplicates_dropped"][:20]:
            print(f"  중복으로 뺌 {d[0]} ≈ {d[1]} (거리 {d[2]})")
        print(f"화면 {rep['ui']}장 추가, 전체 {rep['total']}장")
        print("상한과 중복 검사: " + ("통과" if rep["checks"]["ok"] else "위반"))
        if rep["shortfall"]:
            print(f"묶음별 모자람: {rep['shortfall']}")
        return 0 if rep["checks"]["ok"] and not rep["shortfall"] else 1
    if args.cmd == "review-sheets":
        from pipeline.modern import review_sheets

        paths = review_sheets(only_new=not args.all, lane=args.lane)
        print(f"묶음 그림 {len(paths)}장: data/review/")
        return 0
    if args.cmd == "restore-images":
        from pipeline.collect import restore_images

        rows = read_jsonl(LEDGER)
        only = {s.strip() for s in args.sources.split(",") if s.strip()}
        if only:
            rows = [r for r in rows if r["source"] in only]
        with PoliteClient() as client:
            rep = restore_images(client, rows)
        print(dump({k: v for k, v in rep.items() if k not in {"mismatched", "failures"}}))
        for m in rep["mismatched"][:20]:
            print(f"  sha256 다름 {m['id']}")
        for f in rep["failures"][:20]:
            print(f"  실패 {f['id']}: {f['error']}")
        ok = not rep["mismatched"] and not rep["failures"]
        print(f"이미지 {rep['rows']}장 " + ("모두 장부와 일치" if ok else f"중 다름 {len(rep['mismatched'])}, 실패 {len(rep['failures'])}"))
        return 0 if ok else 1
    if args.cmd == "verify-rights":
        from pipeline.ledger import verify_rights

        rows = read_jsonl(LEDGER)
        only = {s.strip() for s in args.sources.split(",") if s.strip()}
        if only:
            rows = [r for r in rows if r["source"] in only]
        with PoliteClient() as client:
            rep = verify_rights(client, rows, args.sample)
        (MANIFESTS / "verify_rights.json").write_text(dump(rep) + "\n", encoding="utf-8")
        for r in rep["results"]:
            if not r["ok"]:
                print(f"  실패 {r['id']}: {r['detail']}")
        print(f"권리 재확인 {rep['passed']}/{rep['sample']} 통과")
        return 0 if rep["passed"] == rep["sample"] and rep["sample"] > 0 else 1
    if args.cmd == "styles":
        from pipeline.styles import run as styles_run

        refs = read_jsonl(COLLECTION)
        with PoliteClient(offline=args.offline) as client:
            rep = styles_run(client, refs)
        print(dump({k: v for k, v in rep.items() if k != "top_terms"}))
        print(f"양식 후보 {rep['candidates']}개 중 reviewed {rep['reviewed']}개")
        return 0
    if args.cmd == "embed":
        from pipeline.collect import image_path
        from pipeline.embed import CACHE
        from pipeline.embed import run as embed_run
        from pipeline.kb import load_kb

        refs = read_jsonl(COLLECTION)
        models = [m.strip() for m in args.models.split(",") if m.strip()]
        rep = embed_run(refs, [image_path(r["id"]) for r in refs], models, kb=load_kb(), batch=args.batch)
        (CACHE / "embed_report.json").write_text(dump(rep) + "\n", encoding="utf-8")
        failed = [m for m in models if "error" in rep.get(m, {})]
        if failed:
            print(f"실패한 모델: {failed} (CSD만 실패했다면 release --style-space siglip2-only로 진행)")
        return 0 if not failed else 1
    if args.cmd == "release":
        from pipeline.release import build_release
        from pipeline.release_inputs import assemble

        out = Path(args.out or f"data/release/{args.version}")
        rel_args = {"version": args.version, "style_space": args.style_space}
        if args.domain_rounds is not None:
            rel_args["domain_rounds"] = args.domain_rounds
        inputs = assemble(rel_args)
        inputs.created_at = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
        m = build_release(inputs, out)
        c = m["metrics"]["counts"]
        print(
            f"릴리스 {out}: 참조 {c['references']}장, 스타일 공간 {m['style_space']}, reviewed 양식 {c['reviewed_styles']}개, "
            f"reviewed 속성 {c['reviewed_attributes']}개, 쌍이 있는 속성 {c['attributes_with_pairs']}개"
        )
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
