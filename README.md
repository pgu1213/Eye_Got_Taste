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

## 코드 검사

```bash
uv run ruff check . && uv run pyright && uv run pytest -q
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
