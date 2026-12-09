"""`uv run python -m api.openapi`: docs/openapi.json을 실제 앱에서 다시 만든다. 화면 타입은 이 파일에서 생성한다."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "openapi.json"


def build() -> dict[str, Any]:
    from api.testing import make_client

    client = make_client(ROOT / "data" / "release" / "fixture")
    return client.app.openapi()  # type: ignore[attr-defined]


def render(spec: dict[str, Any]) -> str:
    return json.dumps(spec, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def main(argv: list[str]) -> int:
    text = render(build())
    if "--check" in argv:
        if not OUT.exists() or OUT.read_text(encoding="utf-8") != text:
            print("docs/openapi.json이 실제 앱과 다릅니다. uv run python -m api.openapi 로 다시 만드세요")
            return 1
        print("docs/openapi.json 일치")
        return 0
    OUT.write_text(text, encoding="utf-8")
    print(f"{OUT.relative_to(ROOT)} 작성 ({len(text)}자)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
