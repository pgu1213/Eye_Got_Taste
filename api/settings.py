"""설정은 환경 변수로만 받는다 (구현 명세 W6)."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv() -> None:
    p = ROOT / ".env"
    if not p.exists():
        return
    # utf-8-sig: 윈도우 메모장이 앞에 붙이는 BOM이 있어도 첫 줄을 읽는다
    for line in p.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())


@dataclass(frozen=True)
class Settings:
    db_url: str
    release_dir: Path
    kb_version: str
    secret: str
    admin_emails: frozenset[str]
    llm_brief: bool
    cookie_secure: bool
    extra: dict[str, str] = field(default_factory=dict)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    _load_dotenv()
    release_dir = Path(os.environ.get("EGT_RELEASE_DIR", "data/release/fixture"))
    if not release_dir.is_absolute():
        release_dir = ROOT / release_dir
    db_url = os.environ.get("EGT_DB_URL", f"sqlite:///{ROOT / 'data' / 'app.sqlite'}")
    if db_url.startswith("sqlite:///") and not db_url.startswith("sqlite:////"):
        rel = db_url[len("sqlite:///") :]
        if rel and not rel.startswith(":memory:") and not Path(rel).is_absolute():
            db_url = f"sqlite:///{ROOT / rel}"
    secret = os.environ.get("EGT_SECRET") or ""
    if not secret:
        # 개발용: 비밀 값이 없으면 실행마다 새로 만든다(서버를 다시 띄우면 로그인이 풀림)
        secret = secrets.token_urlsafe(32)
    admins = frozenset(
        e.strip().lower() for e in os.environ.get("EGT_ADMIN_EMAILS", "").split(",") if e.strip()
    )
    return Settings(
        db_url=db_url,
        release_dir=release_dir,
        kb_version=os.environ.get("EGT_KB_VERSION", release_dir.name),
        secret=secret,
        admin_emails=admins,
        llm_brief=os.environ.get("EGT_LLM_BRIEF", "off").lower() in {"on", "1", "true"},
        cookie_secure=os.environ.get("EGT_COOKIE_SECURE", "off").lower() in {"on", "1", "true"},
    )
