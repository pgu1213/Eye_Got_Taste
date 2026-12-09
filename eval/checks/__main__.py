"""python -m eval.checks <release|rights|provenance|leak|isolation|all> [폴더]"""

from __future__ import annotations

import argparse
import sys


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m eval.checks")
    ap.add_argument("check", choices=["release", "rights", "provenance", "leak", "isolation", "all"])
    ap.add_argument("path", nargs="?", default="data/release/fixture")
    ap.add_argument("--skip-rebuild", action="store_true", help="재현 검사(다시 만들기)를 건너뜀")
    args = ap.parse_args(argv)

    from eval.checks import suite

    results = suite.run(args.check, args.path, rebuild=not args.skip_rebuild)
    failed = 0
    for name, problems in results.items():
        if problems:
            failed += 1
            print(f"[실패] {name} {len(problems)}건")
            for p in problems[:50]:
                print(f"  - {p}")
        else:
            print(f"[통과] {name}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
