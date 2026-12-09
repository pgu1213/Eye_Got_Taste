"""docs/openapi.json이 실제 앱과 같고, alembic upgrade head가 빈 파일에서 통과한다."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from api.openapi import OUT, build, render

ROOT = Path(__file__).resolve().parents[2]


def test_openapi_matches_committed_file() -> None:
    assert OUT.exists(), "docs/openapi.json이 없습니다"
    assert OUT.read_text(encoding="utf-8") == render(build()), "uv run python -m api.openapi 로 다시 만드세요"


def test_alembic_upgrade_on_empty_sqlite(tmp_path: Path) -> None:
    db = tmp_path / "empty.sqlite"
    env = {**os.environ, "EGT_DB_URL": f"sqlite:///{db}"}
    r = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr
    r = subprocess.run(
        [sys.executable, "-m", "alembic", "check"], cwd=ROOT, env=env, capture_output=True, text=True
    )
    assert r.returncode == 0, r.stdout + r.stderr


def test_demo_runs_end_to_end() -> None:
    from api.demo import main

    assert main() == 0
