"""사전 등록 보호: 기준 값이 changes 기록 없이 바뀌었거나 엔진 기본값과 어긋나면 실패한다.

python -m eval.preregistered_guard [비교할 git 기준, 기본 HEAD~1]
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
PATH = "eval/preregistered.yaml"


def _values(doc: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in (doc.get("engine") or {}).items():
        out[f"engine.{k}"] = v.get("value")
    for c in doc.get("criteria") or []:
        out[f"criteria.{c['id']}"] = c.get("threshold")
    return out


def check(base: str = "HEAD~1") -> list[str]:
    problems: list[str] = []
    cur = yaml.safe_load((ROOT / PATH).read_text(encoding="utf-8"))

    from engine.config import DEFAULT_CONFIG

    cfg = DEFAULT_CONFIG.to_dict()
    for k, v in (cur.get("engine") or {}).items():
        want = v.get("value")
        have: Any = cfg.get(k)
        same_number = (
            isinstance(want, (int, float)) and isinstance(have, (int, float)) and float(have) == float(want)
        )
        if k in cfg and have != want and not same_number:
            problems.append(f"엔진 기본값 {k}: EngineConfig {cfg[k]} ≠ 사전 등록 {v.get('value')}")

    try:
        old_text = subprocess.run(
            ["git", "show", f"{base}:{PATH}"], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout
    except Exception:
        return problems
    old = yaml.safe_load(old_text) or {}
    old_v, new_v = _values(old), _values(cur)
    changed = sorted(k for k in old_v if k in new_v and old_v[k] != new_v[k])
    new_changes = len(cur.get("changes") or []) - len(old.get("changes") or [])
    if changed and new_changes < 1:
        problems.append(f"기준 값이 changes 기록 없이 바뀌었습니다: {changed}")
    return problems


def main() -> int:
    base = sys.argv[1] if len(sys.argv) > 1 else "HEAD~1"
    problems = check(base)
    for p in problems:
        print(p)
    print("사전 등록 보호 통과" if not problems else "사전 등록 보호 실패")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
