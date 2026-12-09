"""주석 파이프라인 명령 (docs/annotation-pipeline.md). 다음 커밋에서 채운다."""

from __future__ import annotations

import argparse


def cli(args: argparse.Namespace) -> int:
    raise NotImplementedError(f"{args.cmd}는 아직 구현 전입니다")
