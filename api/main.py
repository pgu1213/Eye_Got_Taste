"""FastAPI 앱. `uv run uvicorn api.main:app` 또는 `create_app()`.

시작할 때 릴리스의 manifest 해시를 대조하고, 어긋나면 뜨지 않는다.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, FastAPI

from api import errors
from api.db import make_engine, session_factory
from api.deps import State
from api.models import Base
from api.routes import admin, concepts, guides, me, profiles, sessions
from api.schemas import ErrorResponse, MetaOut
from api.service import AppState
from api.settings import Settings, get_settings
from engine.config import DEFAULT_CONFIG, EngineConfig
from engine.release import Release, load_release

API_PREFIX = "/api/v1"
DOMAINS = [
    ("domain.web", {"ko": "웹·앱", "en": "Web & app"}, True),
    ("domain.brand", {"ko": "브랜드", "en": "Brand"}, False),
    ("domain.print", {"ko": "인쇄물", "en": "Print"}, False),
    ("domain.space", {"ko": "공간", "en": "Space"}, False),
    ("domain.product", {"ko": "제품", "en": "Product"}, False),
]

meta_router = APIRouter(tags=["meta"])


@meta_router.get("/meta", response_model=MetaOut)
def meta(state: State) -> dict[str, Any]:
    rel = state.release
    reviewed = [c for c in rel.concepts.values() if c.status == "reviewed"]
    ss = rel.manifest.get("style_space")
    return {
        "kb_version": rel.version,
        "engine_config_version": state.config.version,
        "domains": [{"id": d, "label": label, "open": op} for d, label, op in DOMAINS],
        "features": {"llm_brief": state.llm_brief, "email_verification": False, "password_reset": False},
        "release": {
            "references": len(rel.references),
            "style_space": (ss.get("model") if isinstance(ss, dict) else str(ss or "")) or "",
            "reviewed_styles": sum(1 for c in reviewed if c.kind == "style"),
            "reviewed_attributes": sum(1 for c in reviewed if c.kind == "attribute"),
            "is_fixture": bool(rel.manifest.get("fixture", rel.version == "fixture")),
        },
        "rating_limit": state.config.rating_limit,
        "finish_min_ratings": state.config.finish_min_ratings,
        "showcase": state.showcase(),
    }


def create_app(
    settings: Settings | None = None,
    *,
    release: Release | None = None,
    config: EngineConfig | None = None,
    create_tables: bool = False,
) -> FastAPI:
    settings = settings or get_settings()
    # verify=True: 해시가 맞지 않으면 ReleaseError로 시작을 멈춘다
    release = release or load_release(settings.release_dir, verify=True)
    app = FastAPI(
        title="Eye Got Taste API",
        version="0.1.0",
        openapi_url=f"{API_PREFIX}/openapi.json",
        docs_url=f"{API_PREFIX}/docs",
        redoc_url=None,
        responses={404: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
    )
    errors.install(app)
    engine = make_engine(settings.db_url)
    if create_tables:
        Base.metadata.create_all(engine)
    app.state.settings = settings
    app.state.db_engine = engine
    app.state.session_factory = session_factory(engine)
    st = AppState(release, config or DEFAULT_CONFIG)
    st.llm_brief = settings.llm_brief
    app.state.egt = st
    for r in (
        meta_router,
        sessions.router,
        profiles.router,
        concepts.router,
        guides.router,
        me.router,
        admin.router,
    ):
        app.include_router(r, prefix=API_PREFIX)
    return app


def _default_app() -> FastAPI:
    s = get_settings()
    # 개발 편의: SQLite 파일이면 테이블이 없을 때 만든다. 운영은 alembic upgrade head를 쓴다.
    return create_app(s, create_tables=s.db_url.startswith("sqlite"))


def __getattr__(name: str) -> Any:
    # `uvicorn api.main:app`을 위해 처음 접근할 때 앱을 만든다(테스트에서 import만 해도 뜨지 않게)
    if name == "app":
        global app
        app = _default_app()
        return app
    raise AttributeError(name)
