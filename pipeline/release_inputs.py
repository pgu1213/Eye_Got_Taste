"""진짜 릴리스의 입력 모으기 (데이터 갈래 W2~W4가 구현).

해야 할 일: data/manifests/의 장부와 수집 목록, data/cache/의 계측값과 임베딩에서
pipeline.release.ReleaseInputs를 만들고 build_release를 부른다.
eval.checks release의 재현 검사(조건 7)가 rebuild_release를 부른다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any


def rebuild_release(args: dict[str, Any], out_dir: Path) -> dict[str, Any]:
    raise NotImplementedError("진짜 릴리스 입력 조립은 데이터 갈래(W2~W4)가 구현합니다")
