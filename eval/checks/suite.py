"""무결성 검사 묶음 (구현 명세 W10)."""

from __future__ import annotations

from pathlib import Path


def run(which: str, path: str, *, rebuild: bool = True) -> dict[str, list[str]]:
    from eval.checks.integrity import check_isolation, check_leak, check_provenance, check_rights
    from eval.checks.release import check_release

    p = Path(path)
    table = {
        "release": lambda: check_release(p, rebuild=rebuild),
        "rights": lambda: check_rights(p),
        "provenance": lambda: check_provenance(p),
        "leak": lambda: check_leak(p),
        "isolation": lambda: check_isolation(),
    }
    names = list(table) if which == "all" else [which]
    return {n: table[n]() for n in names}
