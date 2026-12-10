# Eye Got Taste

추상적인 시각 취향을 구체적인 디자인 명세로 바꾸는 서비스입니다. 이미지 평가로 취향을 찾고, 지식 베이스와 연결해 웹·앱 디자인 토큰과 요청서로 내보냅니다.

설계 문서는 `docs/`에 있습니다.

- `docs/build-plan.md`: 구축 계획
- `docs/implementation-plan.md`: 1차 구현 명세 (작업 묶음 W0~W11, 계약, 완료 기준)
- `docs/annotation-pipeline.md`: 사람 주석 파이프라인 (인수인계용)
- `docs/data-lane-handoff.md`: 데이터 갈래(W2~W4) 인수인계

## 준비

Python 3.13과 [uv](https://docs.astral.sh/uv/), Node 22와 pnpm이 필요합니다.

```bash
uv sync
cp .env.example .env   # EGT_SECRET 등 값을 채움
```

## 견본 릴리스와 검사

네트워크 없이 합성 이미지 120장으로 진짜 릴리스와 같은 형식의 견본을 만듭니다.

```bash
uv run python -m pipeline kb-lint                 # 지식 베이스 원본 검사
uv run python -m pipeline fixture                 # data/release/fixture 생성 (약 1분)
uv run python -m eval.checks release data/release/fixture   # 릴리스 조건 7가지 (재현 검사 포함)
uv run python -m eval.checks all data/release/fixture       # 권리, 출처, 노출, 격리 검사 전체
```

## 서비스 띄우기

API(8000)와 화면(3000)을 각각 띄웁니다. 화면은 `/api` 요청을 API로 넘기므로 브라우저에서는 `http://localhost:3000`만 엽니다.

```bash
# .env에 EGT_SECRET(아무 긴 문자열)과 EGT_ADMIN_EMAILS(관리자 이메일)를 채운 뒤
uv run uvicorn api.main:app --port 8000      # 터미널 1: API (처음 뜰 때 데이터베이스를 만듭니다)

cd web && pnpm install && pnpm build && pnpm start   # 터미널 2: 화면
```

개발 중에는 `pnpm build && pnpm start` 대신 `pnpm dev`를 씁니다. API 주소가 다르면 `EGT_API_ORIGIN`으로 바꿉니다.

화면 없이 전체 흐름(세션, 평가, 마무리, 승인, 가이드, 요청서)을 확인하려면 다음을 씁니다.

```bash
uv run python -m api.demo                       # 견본 릴리스
uv run python -m api.demo data/release/0.5.0    # 진짜 릴리스
```

## 진짜 릴리스 0.5.0

진짜 릴리스는 git에 넣지 않고 프로젝트 파일 `kb-release/0.5.0.tar`로 전달합니다. 미술관 CC0 이미지 1,144장(시카고, 클리블랜드), Wikimedia Commons의 1950년 이후 현대 이미지 243장(CC0, PD, CC BY, CC BY-SA), 웹·앱 화면 40장(디자인 시스템 4종을 직접 그린 20장과 WebSight 20장, MIT, Apache-2.0, CC BY 4.0, CC0), Codex로 만든 추상 이미지 171장(갈래 `generated`, 라이선스 `AI-generated`), 모두 1,598장이고 검수된 양식은 19개입니다. 화면 이미지는 원본 코드를 우리가 그린 것이라 저작자 표시 끝에 '다시 그림'을 붙입니다. CC BY 계열과 MIT, Apache 이미지는 화면에 작가와 라이선스를 함께 보여 줘야 하며, API의 `attribution` 항목이 그 문구입니다. AI 생성 이미지는 표기 의무가 없고 출처를 'AI 생성 이미지'로만 보여 줍니다. 참조와 장부에 `ai_generated`와 만든 과정(`provenance`)이 남아 있어 언제든 따로 떼어낼 수 있습니다. 이전 릴리스(0.1.0~0.4.0)도 같은 폴더에 있습니다.

```bash
mkdir -p data/release && tar -xf 0.5.0.tar -C data/release   # data/release/0.5.0
uv run python -m eval.checks all data/release/0.5.0 --skip-rebuild
```

`.env`의 `EGT_RELEASE_DIR=data/release/0.5.0`, `EGT_KB_VERSION=0.5.0`으로 바꾸고 API를 다시 띄우면 서비스가 진짜 릴리스를 씁니다.

윈도우 PowerShell에서는 다음처럼 합니다. `tar`는 윈도우 10 이후에 기본으로 들어 있습니다.

```powershell
New-Item -ItemType Directory -Force data\release | Out-Null
tar -xf 0.5.0.tar -C data\release
Copy-Item .env.example .env    # 메모장으로 열어 EGT_RELEASE_DIR, EGT_KB_VERSION, EGT_SECRET을 채웁니다
uv run uvicorn api.main:app --port 8000
```

## 코드 검사

```bash
uv run ruff check . && uv run pyright && uv run pytest -q
cd web && pnpm typecheck && pnpm test           # 화면 단위 검사
```

종단 검사는 API와 화면을 직접 띄워서 돕니다. 처음 한 번 브라우저를 설치합니다.

```bash
cd web && pnpm exec playwright install chromium
pnpm build && pnpm exec playwright test                                  # 견본 릴리스
EGT_RELEASE_DIR=data/release/0.5.0 pnpm exec playwright test             # 진짜 릴리스
```

선택 규칙의 효과는 가상 사용자 시뮬레이터로 잽니다. 격자 27개 조합을 돌려 `eval/reports/sim-<날짜>.json`에 남깁니다.

```bash
uv run python -m eval.simulator data/release/0.5.0 --users 200 --workers 3   # 4코어에서 약 1시간
uv run python -m eval.simulator data/release/0.5.0 --quick                   # 백분위 하나만 (약 20분)
```

## 폴더

| 폴더 | 내용 |
| --- | --- |
| `kb/` | 사람이 고치는 지식 베이스 원본 (속성, 감상, 분야 개념, 웹 적용 규칙, 글꼴) |
| `pipeline/` | 오프라인 구축 (`python -m pipeline <명령>`) |
| `engine/` | 취향 엔진과 가이드 컴파일러. 순수 함수 |
| `api/` | FastAPI 앱 |
| `eval/` | 사전 등록 기준, 무결성 검사, 시뮬레이터 |
| `web/` | Next.js 화면 |
| `data/` | git 제외. 릴리스, 캐시, 데이터베이스 (`data/manifests/`만 git 포함) |
