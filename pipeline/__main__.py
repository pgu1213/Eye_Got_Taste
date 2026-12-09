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
    args = ap.parse_args(argv)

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


if __name__ == "__main__":
    sys.exit(main())
