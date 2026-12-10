"""라이선스 정책 (KB 0.2.0 현대 이미지 추가).

0.1.0은 미술관 CC0만 받았다. 0.2.0부터 Wikimedia Commons의 CC0, 퍼블릭 도메인, CC BY, CC BY-SA를 받는다.
- CC0, PD: 저장, 표시, AI 분석 모두 가능. 표기 의무는 없지만 작가와 출처는 그대로 적는다.
- CC BY, CC BY-SA: 저장, 표시, AI 분석 모두 가능. 화면에 보여 줄 때 표기(작가, 라이선스, 출처)가 반드시 붙어야 한다.
- Unsplash: 저장과 표시는 되지만, Unsplash 약관이 머신러닝과 AI 데이터셋에 쓰는 것을 막으므로
  AI 분석 불가로 적는다(2026-12-09 확인). 그래서 임베딩과 릴리스에 들어가지 않는다.
- MIT, Apache-2.0 (KB 0.4.0 화면 참조): 오픈 소스 디자인 시스템 코드로 우리가 직접 그린 화면.
  저장, 표시, AI 분석 모두 가능. 저작권 고지를 남겨야 하므로 표기 필수로 다룬다.
- AI-generated (KB 0.5.0 추상 이미지): 베르니가 Codex CLI(gpt-6-luna)로 직접 만든 이미지.
  저장, 표시, AI 분석 모두 가능. 표기 의무는 없고, 화면에는 출처를 'AI 생성 이미지'로 적는다.
  참조와 장부에 ai_generated와 만든 과정(provenance)을 남겨 언제든 따로 떼어낼 수 있게 한다.
그 밖의 라이선스(GPL, GFDL만, FAL, 비상업 등)는 받지 않는다.
"""

from __future__ import annotations

import re
from typing import Any

UNSPLASH = "Unsplash"
AI_GENERATED = "AI-generated"
CODE_LICENSES = {"MIT": "https://opensource.org/license/mit", "Apache-2.0": "https://www.apache.org/licenses/LICENSE-2.0"}
_CC = re.compile(r"^CC (BY|BY-SA) (\d\.\d)(?: ([A-Za-z]{2,3}))?$")
_CC_CODE = re.compile(r"^cc-(by|by-sa)-(\d\.\d)(?:-([a-z]{2,3}))?$")
_PD_NAMES = {"public domain", "pd"}


def normalize_commons(short_name: str | None, code: str | None) -> str | None:
    """Commons extmetadata의 LicenseShortName과 License 코드를 정규 이름으로. 받지 않는 것은 None."""
    name = (short_name or "").strip()
    c = (code or "").strip().lower()
    if name.upper() in {"CC0", "CC0 1.0"} or c in {"cc0", "cc0-1.0", "cc-zero"}:
        return "CC0"
    if name.lower() in _PD_NAMES or c == "pd":
        return "PD"
    m = _CC.match(name)
    if m:
        kind, ver, port = m.groups()
        return f"CC {kind} {ver}" + (f" {port.upper()}" if port else "")
    m = _CC_CODE.match(c)
    if m:
        kind, ver, port = m.groups()
        return f"CC {kind.upper()} {ver}" + (f" {port.upper()}" if port else "")
    return None


def is_allowed(license_name: str) -> bool:
    return license_name in {"CC0", "PD", UNSPLASH, AI_GENERATED} | set(CODE_LICENSES) or bool(_CC.match(license_name))


def attribution_required(license_name: str) -> bool:
    return bool(_CC.match(license_name)) or license_name in CODE_LICENSES


def rights_for(license_name: str) -> dict[str, bool]:
    """라이선스에서 저장, 표시, AI 분석 가능 여부."""
    if not is_allowed(license_name):
        return {"storable": False, "displayable": False, "ai_analyzable": False}
    if license_name == UNSPLASH:
        return {"storable": True, "displayable": True, "ai_analyzable": False}
    return {"storable": True, "displayable": True, "ai_analyzable": True}


def license_url(license_name: str) -> str:
    if license_name == "CC0":
        return "https://creativecommons.org/publicdomain/zero/1.0/"
    if license_name == "PD":
        return "https://creativecommons.org/publicdomain/mark/1.0/"
    if license_name == UNSPLASH:
        return "https://unsplash.com/license"
    if license_name in CODE_LICENSES:
        return CODE_LICENSES[license_name]
    m = _CC.match(license_name)
    if m:
        kind, ver, port = m.groups()
        tail = f"{port.lower()}/" if port else ""
        return f"https://creativecommons.org/licenses/{kind.lower()}/{ver}/{tail}"
    return ""


def attribution_text(author: str, license_name: str, source_name: str) -> str:
    """화면 표기 문구. 예: 'Jane Doe, CC BY-SA 4.0, via Wikimedia Commons'."""
    who = author.strip() or "작가 미상"
    return f"{who}, {license_name}, via {source_name}"


def check_row(row: dict[str, Any]) -> list[str]:
    """장부 한 행의 권리 기록이 정책과 맞는지. 문제 목록을 돌려준다."""
    problems = []
    lic = row.get("license") or ""
    if not is_allowed(lic):
        problems.append(f"허용하지 않는 라이선스 {lic}")
        return problems
    expect = rights_for(lic)
    for k, v in expect.items():
        if bool(row.get(k)) and not v:
            problems.append(f"{lic}인데 {k}가 참")
    if attribution_required(lic) and not (row.get("attribution") and row.get("author")):
        problems.append(f"{lic}인데 작가 표기(author, attribution)가 없음")
    return problems
