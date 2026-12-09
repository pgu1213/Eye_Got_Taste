"""디자인 시스템 패키지(npm 레지스트리)의 라이선스 근거.

화면 참조(source: design_system)는 npm 패키지의 CSS와 컴포넌트로 우리가 직접 그린 것이다.
근거 주소는 그 버전의 레지스트리 메타데이터이고, license 필드가 수집 때(ui.yaml의 npm_license)와
같은지 다시 본다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from pipeline.http import PoliteClient

SOURCE = "design_system"
REGISTRY = "https://registry.npmjs.org"
UI_FILE = Path(__file__).resolve().parent / "ui.yaml"


def evidence_url(package: str, version: str) -> str:
    return f"{REGISTRY}/{package.replace('/', '%2F')}/{version}"


def expected_npm_license(evidence: str, ui_file: Path = UI_FILE) -> str | None:
    spec = yaml.safe_load(ui_file.read_text(encoding="utf-8"))
    for s in spec["systems"].values():
        if evidence_url(s["package"], str(s["version"])) == evidence:
            return str(s["npm_license"])
    return None


def check_rights(client: PoliteClient, row: dict[str, Any]) -> tuple[bool, str]:
    """레지스트리의 license 필드가 수집 때와 같은지 새로 묻는다."""
    want = expected_npm_license(row["evidence_url"])
    if want is None:
        return False, "ui.yaml에 없는 패키지"
    got: Any = client.get_json(SOURCE, row["evidence_url"], use_cache=False).data.get("license")
    if isinstance(got, dict):
        got = got.get("type")
    if got != want:
        return False, f"패키지 라이선스가 바뀜 {want} → {got}"
    return True, f"{row['license']} (npm: {got})"
