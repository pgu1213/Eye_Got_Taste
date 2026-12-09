# Eye Got Taste 1차 구현 명세

2026-12-09 · 마감 2026-12-10 17:00 KST · 구축 계획의 실행 문서

이 문서는 구현을 맡을 모델이 이것만 읽고 바로 실행할 수 있도록 쓴 작업 지시서입니다. 무엇을 만들지는 구축 계획(`docs/build-plan.md`)이 정했고, 여기서는 파일 단위의 산출물, 데이터와 API의 계약, 계산 방법과 기본값, 그리고 작업마다 통과해야 하는 명령과 수치를 정합니다. 아직 구현은 시작하지 않았습니다.

## 1. 실행 규칙

구현은 이 문서를 받은 다른 모델(Opus 5.5 등)의 스레드가 진행합니다. 실행하는 쪽은 아래 규칙을 먼저 읽고, 작업 묶음(W0~W11)을 7장부터의 순서와 13장의 일정에 따라 진행합니다.

### 시작을 막는 관문 세 가지

| 관문 | 막는 범위 | 열리는 조건 |
| --- | --- | --- |
| G1 디자인 skill | W8 프론트엔드, W9 관리자 화면의 모든 화면 작업 | 베르니가 프론트엔드 디자인 skill을 설치했다고 알린 뒤 |
| G2 VLM 허가 | Claude API를 부르는 모든 실행 (W11) | 예상 호출 수와 비용을 보고하고 베르니가 명확히 허가한 뒤 |
| G3 네트워크 | W2 수집, W3 모델 내려받기 | 클라우드 환경 `Eye_Got_Taste`에서 시작한 세션일 때 |

G1과 G2가 닫혀 있는 동안에도 해당 코드의 계약(6장의 API, W11의 호출 코드와 비용 계산)은 만들어 둡니다. 화면을 그리거나 API를 실제로 부르는 일만 기다립니다.

G3에 대해: 미술관 API, 이미지 서버, 모델 허브, Getty, Wikidata는 기본 환경에서 막혀 있습니다(2026-12-09 확인, 프록시가 403으로 거절). 이 호스트 18개를 허용한 개인 환경 `Eye_Got_Taste`를 만들어 두었습니다. 실행 중인 스레드는 환경을 옮길 수 없으므로, 수집과 모델 내려받기를 맡는 스레드는 처음부터 이 환경에서 시작해야 합니다. 다른 작업 묶음은 기본 환경에서도 진행할 수 있습니다.

### 일하는 방식

- 작업 묶음마다 '완료 기준'에 적힌 명령을 실제로 실행해 통과한 뒤에만 끝났다고 보고합니다. 통과하지 못한 항목은 실패한 출력과 함께 그대로 보고합니다.
- 이 문서의 기본값은 다시 논의하지 않습니다. 기본값이 실제 데이터에서 성립하지 않으면 값을 바꾸고, 바꾼 값과 이유를 `eval/preregistered.yaml`의 변경 기록에 남깁니다.
- 계약(4~6장)을 바꿔야 하면 먼저 계약 파일을 고치고 같은 커밋에서 양쪽 코드를 맞춥니다. 계약 파일과 코드가 어긋난 상태로 커밋하지 않습니다.
- 커밋은 프로젝트 지침의 규칙을 따릅니다. 계정은 pgu1213, 제목은 `[FIX]`, `[ADD]`, `[BUG]` 중 하나로 시작하고, 본문은 `##` 대단원과 `*` 항목만 쓰며, 태그를 뺀 전부를 한국어로 쓰고, Claude 서명 줄은 넣지 않습니다.
- 스레드 사이에 큰 파일(지식 베이스 릴리스, 모델 캐시)을 넘길 때는 저장소가 아니라 프로젝트 공유 폴더 `/mnt/project-files/kb-release/`를 씁니다. 저장소에는 다시 만들 수 있는 근거(원본 YAML, 권리 장부, 수집 목록)만 올립니다.
- 비밀 값(API 키, 세션 서명 키)은 `.env`에만 두고 커밋하지 않습니다. `.env.example`에 이름만 적습니다.

## 2. 고정 기본값

버전은 2026-12-09에 npm과 PyPI 레지스트리에서 확인한 최신 안정판입니다. 설치할 때 잠금 파일(`uv.lock`, `pnpm-lock.yaml`)로 고정하고, 주 버전이 달라졌으면 올리지 말고 아래 버전대를 씁니다.

| 영역 | 선택 | 확인한 버전 | 비고 |
| --- | --- | --- | --- |
| 언어 | Python, TypeScript | 3.13, 7.0 | 컨테이너에 Python 3.13.18, Node 22 설치 확인 |
| 패키지 도구 | uv, pnpm | 설치된 것 사용 | 저장소 루트에 `pyproject.toml` 하나, `web/`에 `package.json` 하나 |
| API | FastAPI, Uvicorn, Pydantic | 0.166, 0.56, 2.14 | 응답 모델에서 OpenAPI를 뽑아 프론트 타입을 생성 |
| 저장 | SQLAlchemy, Alembic, SQLite | 2.1, 1.20 | SQLite는 WAL 모드. PostgreSQL로 옮길 수 있게 SQLite 전용 문법을 쓰지 않음 |
| 수치 | NumPy, SciPy, scikit-learn, Pillow | 2.5, 1.18, 1.9, 13.0 | 엔진은 NumPy와 SciPy만 사용 |
| 임베딩 | PyTorch(CPU 휠), Transformers | 2.15, 5.27 | CPU 휠은 `download.pytorch.org`에서 받음. GPU 없음 |
| 스타일 모델 | CSD ViT-L (`tomg-group-umd/CSD-ViT-L`) | CC BY 4.0 | 스타일 공간의 주 재료. 출처 표기 필요 |
| 범용 모델 | SigLIP 2 (`google/siglip2-base-patch16-224`) | Apache 2.0 | 스타일 공간 보조, 문장 대조 채점 |
| 합의용 둘째 모델 | CLIP ViT-B/16 (`openai/clip-vit-base-patch16`) | 실행 시 모델 카드에서 라이선스 재확인 | SigLIP 2와 학습 데이터가 달라 합의 판정에 사용 |
| 색 계산 | 자체 구현(OKLab, OKLCH, WCAG 대비) | 없음 | 식이 짧고 검산 가능해 의존성을 두지 않음 |
| 주석 일치도 | krippendorff | 0.9 | 주석 파이프라인에서 사용 |
| 검사 도구 | ruff, pyright, pytest | 0.17, 1.1.414, 9.2 | CI에서 실행 |
| 웹 | Next.js(App Router), React | 16.5, 19.3 | G1 뒤 시작 |
| 글꼴 | pretendard, @fontsource-variable/manrope, @fontsource/ibm-plex-mono | 1.3.9, 5.3.2, 5.3.2 | npm 패키지로 자체 호스팅. 외부 글꼴 서버를 부르지 않음 |
| 웹 검사 | Playwright, Vitest | 1.65, 5.1 | 컨테이너에 Chromium이 설치돼 있으므로 새로 설치하지 않음 |
| VLM | Anthropic SDK, 모델 `claude-opus-5-5` | 2.18 | G2 뒤에만 실행 |

다시 논의하지 않는 선택은 다음과 같습니다.

- 1차 전이 분야는 웹·앱 하나입니다. 다른 분야는 화면에 '준비 중'으로만 보입니다.
- 데이터베이스는 마감까지 SQLite입니다. 벡터 검색은 넘파이 전수 계산으로 충분합니다(참조 이미지 약 1,000장).
- 취향 판정에는 LLM을 쓰지 않습니다. 요청서도 템플릿으로 만들고, LLM 다듬기는 꺼 둔 선택 기능으로만 둡니다.
- 여러 취향을 평균한 벡터는 어디에도 만들지 않습니다.
- 수집 출처는 시카고 미술관과 클리블랜드 미술관의 CC0 자료입니다. Brave 검색은 쓰지 않고, Unsplash는 자동 수집하지 않습니다.

## 3. 저장소 구조와 모듈 경계

```
Eye_Got_Taste/
  pyproject.toml, uv.lock, .env.example, README.md
  kb/                      사람이 고치는 지식 베이스 원본 (저장소에 올림)
    concepts/              개념 YAML: attributes/, styles/, perceptions/, techniques/, compositions/, domains/
    relations.yaml         12가지 관계
    applications/web.yaml  웹 적용 지식 (속성 값에서 토큰 값으로 가는 규칙)
    applications/fonts.yaml 글꼴 목록과 라이선스
    guidelines/            주석 지침서 (버전 포함)
    exclusions.yaml        노출 제외 참조 목록
  pipeline/                오프라인 구축 (python -m pipeline <명령>)
    sources/aic.py, sources/cleveland.py, sources/synthetic.py
    ledger.py, dedup.py, measure.py, embed.py, style_space.py
    attributes.py, pairs.py, chips.py, seeds.py, release.py, vlm.py, agreement.py
  engine/                  순수 함수. 입출력은 데이터 클래스뿐
    config.py, types.py, release.py(읽기 전용 로더)
    preference.py, select.py, cluster.py, describe.py, version.py
    guide/palette.py, rules.py, tokens.py, brief.py, validate.py, templates/
  api/                     FastAPI 앱
    main.py, settings.py, db.py, models.py, schemas.py, auth.py
    routes/sessions.py, profiles.py, guides.py, concepts.py, media.py, me.py, admin.py
    migrations/            Alembic
  eval/
    preregistered.yaml, checks/, simulator/, reports/
  web/                     Next.js (G1 뒤)
  docs/                    build-plan.md, implementation-plan.md, annotation-pipeline.md, openapi.json
  tests/                   engine/, pipeline/, api/, guide/
  data/                    git 제외. raw/, images/, cache/, release/<버전>/, app.sqlite
    manifests/             git 포함. 수집 목록과 권리 장부(JSONL)
```

### 경계 규칙

| 규칙 | 이유 | 검사 방법 |
| --- | --- | --- |
| `engine/`은 `api/`, `pipeline/`, 데이터베이스, 네트워크, 현재 시각, 전역 난수를 쓰지 않습니다 | 서비스와 시뮬레이터가 같은 코드를 돌려야 설정값이 그대로 옮겨집니다 | `tests/engine/test_purity.py`가 금지된 import를 검사 |
| `api/`는 릴리스 파일을 읽기만 하고 고치지 않습니다 | 릴리스는 한 번 만들면 바뀌지 않아야 결과를 재현할 수 있습니다 | 릴리스 폴더를 읽기 전용으로 열고, 시작할 때 해시를 대조 |
| `web/`은 API만 부릅니다. 릴리스 파일이나 데이터베이스를 직접 읽지 않습니다 | 화면과 판정 로직을 분리합니다 | `docs/openapi.json`에서 생성한 타입만 사용 |
| `pipeline/`의 각 단계는 입력 해시가 같으면 결과를 캐시에서 꺼냅니다 | 임베딩 계산을 반복하지 않습니다 | `data/cache/` 키가 파일 sha256과 모델 이름 |
| VLM 호출은 `pipeline/vlm.py` 한 곳에서만 일어납니다 | 허가와 비용 기록을 한 곳에서 강제합니다 | 저장소 전체에서 `anthropic` import가 이 파일에만 있는지 검사 |

현재 `.gitignore`는 `*.npy`, `*.sqlite`, `*.parquet`와 `data/`를 제외합니다. 그래서 릴리스 산출물은 저장소에 올라가지 않고, `kb/` 원본과 `data/manifests/`에서 다시 만들 수 있어야 합니다. 이 성질 자체가 4장의 재현 검사 대상입니다.

## 4. 계약 1: 지식 베이스 릴리스

릴리스는 `python -m pipeline release --version <버전>`이 만드는 폴더 하나입니다. 서비스와 시뮬레이터는 이 폴더만 읽습니다. 한 번 만든 릴리스는 고치지 않고, 바꿀 일이 생기면 새 버전을 만듭니다.

### 폴더 구성 `data/release/<버전>/`

| 파일 | 내용 | 형식 |
| --- | --- | --- |
| `manifest.json` | 버전, 만든 시각, 파이프라인 커밋, 모델 이름과 가중치 해시, 파일별 sha256, 측정 지표(W3, W4의 수치), 스타일 공간 구성(`csd+siglip2` 또는 `siglip2-only`) | JSON |
| `concepts.json` | 개념 전체 | 아래 개념 필드 |
| `relations.json` | 관계 전체 | `{id, type, from, to, tier, sources[], params?}` |
| `references.jsonl` | 참조 이미지 한 줄에 하나 | 아래 참조 필드 |
| `attributes.npy` | 참조 × 속성 행렬. 풀 안 백분위(0~1), 값이 없으면 NaN | float32 |
| `attribute_tiers.json` | 속성별 등급과 산출 방법, 참조별 예외 | JSON |
| `style.npy` | 참조 × 48 스타일 벡터 (단위 길이) | float32 |
| `sim.npy` | 참조 × 참조 보정 유사도 (W3의 CSLS) | float32 |
| `attr_directions.npy` | 속성 × 48. 스타일 공간에서 속성이 커지는 방향과 교차검증 R² | float32 |
| `pairs.json` | 비교 쌍 | `{id, a, b, attribute, delta, style_distance, tier}` |
| `chips.json` | 참조별 이유 선택지 4~8개 | `{reference_id: [{attribute, pole, text:{ko,en}}]}` |
| `seeds.json` | 첫 12장 묶음 5개 | `[[reference_id × 12] × 5]` |
| `applications.web.json` | 웹 적용 규칙과 글꼴 목록 | W1의 규칙 필드 |
| `palettes.npy` | 참조 × 8 × 4. 참조별 OKLab k-평균(k=8) 대표색(L, a, b)과 면적 비율, 면적이 큰 순서. 가이드 팔레트가 이미지 파일 없이 계산되게 함 (2026-12-09 추가) | float32 |
| `ledger.jsonl` | 릴리스 참조의 권리 장부 사본. 권리 검사가 릴리스 폴더만으로 돌게 함 (2026-12-09 추가) | JSONL |
| `images/<id>_480.webp`, `_960.webp` | 표시용 이미지. `<id>`의 `:`와 `/`는 `_`로 바꿈(윈도 호환) | WebP |

### 개념 필드 (`kb/concepts/**.yaml` 한 파일에 하나)

```yaml
id: attr.color.chroma            # 종류.갈래.이름. 한 번 정하면 바꾸지 않음
kind: attribute                  # attribute | style | technique | perception | composition | domain
label: {ko: 채도, en: Chroma}
definition: {ko: "색이 얼마나 선명한지", en: "..."}
status: reviewed                 # draft | reviewed | held. 사용자 화면에는 reviewed만 나옴
tier: M                          # M 계측 | C 기관 기록 | A 모델 합의 | H 사람 합의
sources:                         # 하나 이상 필수
  - {type: measured, method: oklch_chroma_mean}
poles:                           # attribute에만. 양 끝의 쉬운 말
  low:  {ko: 차분한 색, en: muted}
  high: {ko: 선명한 색, en: vivid}
chips:                           # 이유 선택지 문구. 사람이 쓴 문장만 사용
  low:  {ko: 색이 차분해서, en: "muted colour"}
  high: {ko: 색이 선명해서, en: "vivid colour"}
prompts:                         # tier A 속성에만. 문장 대조 채점용 영어 소문자 문장 3개씩
  low: [...]
  high: [...]
```

`status`를 정하는 규칙은 사람이 아니라 등급이 정합니다. M 등급은 계산식과 단위 검사가 통과하면 `reviewed`입니다. C 등급은 Getty AAT 식별자가 정확히 하나로 확인되고 그 용어가 붙은 참조가 8장 이상이면 `reviewed`입니다. A 등급은 두 모델이 합의한 범위에서만 `reviewed`이며 화면에 'AI 추정'으로 표시합니다. 조건을 채우지 못한 개념은 `held`로 두고 검수 화면의 대기 목록에 올립니다.

### 참조 필드 (`references.jsonl`)

```json
{"id": "aic:27992", "source": "aic", "source_url": "https://www.artic.edu/artworks/27992",
 "title": "...", "creator": "...", "date_start": 1884, "date_end": 1886,
 "stratum": "print",
 "image": {"sha256": "...", "phash": "...", "width": 843, "height": 1123},
 "rights": {"license": "CC0", "storable": true, "displayable": true, "ai_analyzable": true,
            "evidence_url": "https://api.artic.edu/api/v1/artworks/27992", "checked_at": "2026-12-09T..."},
 "institution_terms": {"style": ["Post-Impressionism"], "classification": ["..."], "technique": ["..."]},
 "concepts": [{"id": "style.post_impressionism", "relation": "EXEMPLIFIES", "tier": "C", "source": "aic.style_titles"}],
 "row": 0}
```

`row`는 넘파이 행렬의 행 번호입니다. `stratum`은 수집 갈래(회화, 판화, 드로잉, 직물, 디자인, 건축 도면, 사진, 공예)이며 분야 방향 제거와 다양성 슬롯이 사용합니다.

### 릴리스가 지켜야 하는 조건

`python -m eval.checks release <폴더>`가 아래를 모두 확인하고, 하나라도 어기면 0이 아닌 값으로 끝납니다. `pipeline release`는 마지막에 이 검사를 스스로 실행합니다.

1. 모든 참조에 권리 장부 행이 있고 `displayable`이 참입니다.
2. `reviewed` 개념은 모두 출처가 하나 이상 있고, 스타일 개념은 AAT 식별자가 있습니다.
3. 관계, 쌍, 선택지, 첫 묶음이 가리키는 식별자가 모두 존재합니다.
4. 참조마다 선택지가 4개 이상 8개 이하입니다.
5. 행렬의 행 수가 참조 수와 같고, `style.npy`의 각 행 길이가 1입니다(오차 1e-5).
6. `manifest.json`의 해시가 실제 파일과 같습니다.
7. 같은 입력으로 다시 만들면 `manifest.json`의 파일 해시가 같습니다(만든 시각 제외).

### 견본 릴리스

`python -m pipeline fixture`는 네트워크 없이 합성 이미지 120장으로 같은 형식의 릴리스 `data/release/fixture/`를 만듭니다. 합성 이미지는 색, 여백, 밀도, 직선성 값을 정해 놓고 그린 것이라 정답을 압니다. 엔진, API, 화면 작업은 진짜 릴리스를 기다리지 않고 이 견본으로 시작하고, 테스트와 시뮬레이터도 이것을 씁니다.

## 5. 계약 2: 데이터베이스

지식 베이스는 릴리스 파일에 있고, 데이터베이스에는 사용자가 만든 것만 저장합니다. 모든 테이블은 `id`(UUID 문자열), `created_at`을 가집니다. JSON 열은 SQLAlchemy `JSON` 타입을 써서 PostgreSQL로 옮길 때 그대로 `JSONB`가 되게 합니다.

| 테이블 | 주요 열 | 규칙 |
| --- | --- | --- |
| `users` | `email`(고유), `password_hash`(argon2id), `role`(user, admin), `deleted_at` | 관리자는 환경 변수 `EGT_ADMIN_EMAILS`에 적힌 이메일로 가입한 계정 |
| `sessions` | `user_id`(없을 수 있음), `anon_token_hash`, `entry_path`(new, transfer, deepen), `domain`(web), `kb_version`, `engine_config_version`, `seed_set`, `state`(active, paused, finished), `base_profile_version_id` | 임시 세션은 `user_id` 없이 시작하고 가입이나 로그인 때 계정에 붙음. 릴리스와 설정 버전을 세션에 고정 |
| `responses` | `session_id`, `seq`, `kind`(rating, skip, pair), `reference_id`, `rating`(−2~+2), `pair_id`, `choice`(a, b, neither), `reasons`(JSON: `[{attribute, pole}]`), `free_text`, `slot`(seed, fit, info, novel, diverse, pair), `shown_at`, `answered_at`, `superseded_by` | 이전 답을 고치면 새 행을 만들고 옛 행의 `superseded_by`를 채움. 지우지 않음 |
| `profiles` | `user_id` 또는 `session_id`, `approved_version_id` | 사용자당 하나. 임시 세션에도 하나 |
| `profile_versions` | `profile_id`, `number`, `status`(draft, approved, rejected), `parent_version_id`, `source_session_id`, `snapshot`(JSON: 군집과 근거 전체), `diff`(JSON: 직전 승인 버전과의 차이), `decided_at` | `approved`가 된 버전은 고칠 수 없음. 초안은 사용자의 승인으로만 `approved`가 됨 |
| `taste_clusters` | `profile_version_id`, `key`, `title`(JSON: ko, en), `strength`(strong, medium, weak), `status`(confirmed, candidate, new), `stability`, `kind`(like, avoid), `attributes`(JSON), `style_concepts`(JSON), `display_tier` | 스냅숏을 조회하기 쉽게 풀어 둔 것. 스냅숏과 항상 같아야 함 |
| `cluster_evidence` | `cluster_id`, `reference_id`, `response_id`, `weight`, `role`(liked, disliked, pair, reason) | 군집의 모든 주장은 여기서 근거 행을 찾을 수 있어야 함 |
| `design_guides` | `profile_version_id`, `domain`, `primary_cluster_id`, `secondary_cluster_id`, `tokens`(JSON), `guide_md`, `briefs`(JSON: 대상 × 언어), `validation`(JSON: 검증기별 결과), `kb_version`, `content_hash` | 검증기를 하나라도 통과하지 못하면 저장하지 않음 |
| `annotations` | `annotator_id`, `reference_id`, `attribute_id`, `value`, `guideline_version`, `round`, `seconds_spent` | `docs/annotation-pipeline.md` 참고. 주석자는 다른 주석자의 행을 읽을 수 없음 |
| `concept_reviews` | `concept_id`, `reviewer_id`, `decision`(approve, hold, reject), `note`, `kb_version` | 결정은 `kb/` 원본에 반영할 변경 목록으로 내보냄. 릴리스 파일은 고치지 않음 |
| `reference_flags` | `reference_id`, `reason`, `flagged_by`, `resolved_at` | 신고된 참조는 즉시 노출에서 빠지고 `kb/exclusions.yaml` 변경 후보가 됨 |
| `vlm_calls` | `purpose`, `model`, `request_count`, `input_tokens`, `output_tokens`, `cost_usd`, `approval_ref`, `status` | G2 전에는 비어 있어야 함. 허가 근거가 없는 행은 만들 수 없음 |
| `audit_log` | `actor_id`, `action`, `target`, `detail`(JSON) | 승인, 거절, 삭제, 관리자 결정, 로그인 실패를 기록 |

### 지켜야 하는 성질

- 응답과 승인된 버전은 지우거나 덮어쓰지 않습니다. 고친 내용은 새 행으로 남깁니다. 예외는 사용자가 요청한 계정 삭제 하나이며, 이때 그 사용자의 행을 모두 지웁니다.
- 같은 `responses`, 같은 릴리스, 같은 설정으로 다시 계산한 스냅숏은 저장된 스냅숏과 바이트 단위로 같습니다. `tests/api/test_replay.py`가 확인합니다.
- 자유 입력 이유(`free_text`)는 저장만 하고 어떤 외부 서비스에도 보내지 않습니다.
- 마이그레이션은 Alembic으로만 만듭니다. `alembic upgrade head`가 빈 SQLite 파일에서 통과해야 합니다.

## 6. 계약 3: API

모든 경로는 `/api/v1` 아래에 있고 JSON을 주고받습니다. 인증은 httpOnly 쿠키 두 개로 합니다. `egt_anon`은 임시 세션용 무작위 토큰이고, `egt_auth`는 로그인한 계정용 서명 쿠키입니다. 오류는 `{error: {code, message, detail?}}` 한 가지 모양으로 돌려줍니다. FastAPI가 만든 OpenAPI 문서를 `docs/openapi.json`으로 커밋하고, 화면은 이 파일에서 생성한 타입만 씁니다. CI는 커밋된 파일과 실제 앱이 내놓는 문서가 같은지 대조합니다.

| 메서드와 경로 | 하는 일 | 화면 |
| --- | --- | --- |
| `GET /meta` | 릴리스 버전, 엔진 설정 버전, 열려 있는 분야 목록, 기능 스위치(LLM 다듬기 꺼짐 등) | 전체 |
| `POST /sessions` | 진입 경로와 분야를 받아 세션을 만들고 `egt_anon` 쿠키를 심음 | S02 |
| `GET /sessions/{id}` | 세션 상태, 진행 수, 다음 단계 안내(계속 평가, 비교 권유, 중간 결과 가능, 마무리 권유) | S03~S05 |
| `GET /sessions/{id}/next` | 다음에 보여 줄 항목 하나. 이미지(`reference`, `chips`, `slot`) 또는 비교 쌍(`pair`). 양식 이름과 개념 이름은 응답에 넣지 않음 | S03, S04 |
| `POST /sessions/{id}/responses` | 평가, 건너뛰기, 비교 선택을 저장. 본문 `{kind, reference_id?, rating?, pair_id?, choice?, reasons?, free_text?}` | S03, S04 |
| `PUT /sessions/{id}/responses/{response_id}` | 이전 답 수정. 새 행을 만들고 옛 행을 대체 표시 | S03 |
| `GET /sessions/{id}/history?limit=` | 최근 응답 목록(이전으로 돌아가기용) | S03 |
| `GET /sessions/{id}/interim` | 중간 결과. 묶음별 대표 이미지와 쉬운 말 속성만. 양식 이름 없음 | S04 |
| `POST /sessions/{id}/finish` | 세션을 끝내고 프로필 초안 버전을 만듦 | S04, S05 |
| `GET /profiles/current` | 승인된 버전과 대기 중인 초안의 요약 | S05, S08 |
| `GET /profile-versions/{id}` | 컬렉션: 군집 목록, 강도, 상태(확정, 후보, 새로 발견), 피하는 방향 | S05 |
| `GET /profile-versions/{id}/clusters/{cluster_id}` | 취향 상세: 속성 설명과 등급, 근거 이미지, 고른 이유, 관련 양식 개념과 출처 | S06 |
| `GET /profile-versions/{id}/diff` | 직전 승인 버전과의 차이 목록 | S08 |
| `POST /profile-versions/{id}/decision` | 승인 또는 거절. 본문 `{decision: approve / reject, items?: [...]}` | S08 |
| `GET /concepts/{id}` | 개념 상세: 정의, 등급, 출처(AAT 등), 관계, 예시 참조. `reviewed`가 아니면 404 | S06 |
| `POST /guides` | 가이드 생성. 본문 `{profile_version_id, domain, primary_cluster_id, secondary_cluster_id?}`. 검증기 결과 포함 | S07 |
| `GET /guides/{id}` | 가이드 본문, 토큰, 근거 표, 검증 결과 | S07 |
| `GET /guides/{id}/brief?target=ai / designer&lang=ko / en` | 요청서 글 | S07 |
| `GET /guides/{id}/tokens?format=dtcg / css` | 토큰 파일 내려받기 | S07 |
| `POST /auth/signup`, `POST /auth/login`, `POST /auth/logout` | 가입, 로그인, 로그아웃. 가입과 로그인 때 임시 세션을 계정에 붙임 | S08 |
| `GET /me`, `DELETE /me` | 내 계정, 이어할 세션 목록, 계정과 데이터 삭제 | S08 |
| `GET /me/sessions` | 이어하기 목록 | S08 |
| `POST /references/{id}/flag` | 부적절한 이미지 신고 | S03 |
| `GET /media/{reference_id}?w=480 / 960` | 표시용 이미지. 표시 권리가 없는 참조와 제외 목록은 404 | 전체 |
| `GET /admin/overview` | 릴리스 지표, 검수 대기 수, 신고 수, VLM 사용 기록 | S09 |
| `GET /admin/concepts`, `POST /admin/concepts/{id}/review` | 개념 목록과 검수 결정 | S09 |
| `GET /admin/references`, `POST /admin/references/{id}/exclude` | 참조 목록(권리, 속성, 등급)과 노출 제외 | S09 |
| `GET /admin/annotation/next`, `POST /admin/annotation` | 주석 모드: 다음 항목 받기와 값 저장 | S09 |
| `GET /admin/agreement` | 속성별 일치도 리포트 | S09 |
| `GET /admin/export/kb-changes` | 검수 결정과 제외 목록을 `kb/` 원본에 반영할 변경 파일로 내보냄 | S09 |

### 지켜야 하는 성질

- 평가 중에 쓰는 경로(`next`, `interim`, `history`)의 응답에는 `kind`가 style인 개념의 이름이 들어가지 않습니다. `tests/api/test_no_style_leak.py`가 릴리스의 모든 양식 이름을 응답 글에서 찾아 0건임을 확인합니다.
- 남의 세션, 프로필, 가이드는 404입니다. 관리자 경로는 관리자가 아니면 403입니다.
- `next`는 같은 세션 상태에서 몇 번을 불러도 같은 항목을 돌려줍니다. 응답을 저장해야 다음으로 넘어갑니다.
- `next`의 응답 시간은 참조 1,000장, 응답 60개에서 중앙값 150ms 이하입니다. `tests/api/test_latency.py`가 잽니다.
- 로그인 시도는 계정당 10분에 10회로 제한합니다.
- 화면이 붙기 전에도 `uv run python -m api.demo`가 견본 릴리스로 세션 생성부터 요청서까지 한 번에 돌려 결과를 출력합니다. 이것이 API 완료 기준입니다.

## 7. 작업 묶음 W0, W1: 뼈대와 지식 베이스 원본

작업 묶음은 모두 같은 틀로 적습니다. 산출물은 파일이고, 완료 기준은 실행해서 확인하는 명령이나 수치입니다.

### W0 뼈대와 계약 고정 (약 2시간, 모든 작업의 선행)

산출물은 `pyproject.toml`과 `uv.lock`, 3장의 빈 패키지, `.env.example`, `README.md`의 실행 방법, GitHub Actions 워크플로(ruff, pyright, pytest), 4~6장의 계약을 코드로 옮긴 것(`engine/types.py`의 데이터 클래스, `api/schemas.py`의 Pydantic 모델, `docs/openapi.json`), 그리고 견본 릴리스 생성기 `pipeline/sources/synthetic.py`입니다.

완료 기준은 다음과 같습니다.

1. `uv sync && uv run ruff check . && uv run pyright && uv run pytest -q`가 통과합니다.
2. `uv run python -m pipeline fixture`가 `data/release/fixture/`를 만들고 `uv run python -m eval.checks release data/release/fixture`가 통과합니다.
3. `uv run uvicorn api.main:app`이 뜨고 `GET /api/v1/meta`가 200을 돌려줍니다. 다른 경로는 501이어도 됩니다.
4. 이 시점부터 계약 파일은 1장의 규칙으로만 바꿉니다. W0이 끝나야 다른 작업 묶음이 병렬로 시작합니다.

### W1 지식 베이스 원본 (약 3시간)

`kb/` 아래의 YAML을 씁니다. 원칙은 하나입니다. 목록을 지어내지 않고, 계산식이나 기관 기록이나 공개 용어집에서 근거를 찾을 수 있는 것만 넣습니다.

**속성 어휘 0.1.** 계측 속성 12개와 모델 합의 속성 5개로 시작합니다. 계측 속성은 이미지의 긴 변을 512로 줄이고 OKLab으로 바꾼 뒤 계산합니다.

| 식별자 | 쉬운 말 (낮음 ↔ 높음) | 계산 |
| --- | --- | --- |
| `attr.color.lightness` | 어두운 ↔ 밝은 | OKLCH 밝기 L의 평균 |
| `attr.color.chroma` | 차분한 색 ↔ 선명한 색 | 채도 C의 평균 |
| `attr.color.warmth` | 차가운 색 ↔ 따뜻한 색 | C로 가중한 cos(색상 − 50°)의 평균 |
| `attr.color.hue_spread` | 한 가지 색조 ↔ 여러 색 | C로 가중한 색상의 원형 분산 |
| `attr.color.contrast` | 부드러운 명암 ↔ 강한 명암 | L의 95백분위에서 5백분위를 뺀 값 |
| `attr.color.palette_size` | 적은 색 ↔ 많은 색 | OKLab k-평균(k=8) 중 면적 3% 이상이고 서로 색차 0.08 이상인 색의 수 |
| `attr.space.emptiness` | 꽉 찬 ↔ 여백이 넓은 | 가장 넓은 색과 색차 0.04 미만인 픽셀의 비율 |
| `attr.form.density` | 단순한 ↔ 촘촘한 | Sobel 기울기 크기가 0.08을 넘는 픽셀의 비율 |
| `attr.form.straightness` | 자유로운 선 ↔ 곧은 선 | 기울기 방향 분포에서 0°와 90° 주변 ±10° 구간의 에너지 비율 |
| `attr.form.coarseness` | 잔무늬 ↔ 큰 덩어리 | 1/8 해상도의 기울기 에너지를 원해상도 에너지로 나눈 값 |
| `attr.composition.symmetry` | 비대칭 ↔ 좌우 대칭 | 64×64 L 채널과 좌우 반전본의 평균 절대차를 1에서 뺀 값 |
| `attr.texture.grain` | 매끈한 ↔ 거친 질감 | 가우시안 흐림(σ 1.5)과의 차이의 표준편차. 강한 윤곽은 제외 |

모델 합의 속성은 `attr.form.ornament`(담백한 ↔ 장식적인), `attr.form.geometry`(유기적인 ↔ 기하학적인), `attr.depth.flatness`(입체적인 ↔ 평면적인), `attr.line.weight`(가는 선 ↔ 굵은 선), `attr.finish.handmade`(기계적인 ↔ 손맛이 나는)입니다. 각 속성은 양 끝을 설명하는 영어 소문자 문장을 3개씩 `prompts`에 둡니다. 채점 방법은 W4에 있습니다.

**감상 개념.** `perception.calm_energetic`, `perception.playful_serious`, `perception.casual_luxurious`, `perception.retro_modern` 네 개를 A 등급으로 둡니다. 관계는 MAY\_EVOKE이고 화면에는 항상 'AI 추정'과 함께 보입니다.

**양식 개념.** 양식 목록은 미리 쓰지 않습니다. W2가 모은 기관 기록의 양식 용어를 빈도순으로 세어, 8장 이상에 붙은 용어만 후보로 올립니다. 후보마다 Getty AAT에서 이름이 정확히 일치하는 '양식과 시대' 항목을 찾고, 하나로 확정되면 `reviewed`, 여럿이거나 없으면 `held`입니다. Wikidata 식별자는 AAT 식별자 속성(P1014)으로 찾습니다. 이 절차는 `python -m pipeline styles`가 수행하고 결과를 `kb/concepts/styles/`에 YAML로 씁니다.

**관계 12가지의 출처.**

| 관계 | 무엇에서 얻는가 | 등급 |
| --- | --- | --- |
| IS\_A | AAT의 상위 개념 | C |
| INFLUENCED\_BY | Wikidata P737 | C |
| EXEMPLIFIES (참조 → 양식) | 기관 기록의 양식 용어 | C |
| USES\_TECHNIQUE | 기관 기록의 기법 용어, Wikidata P2079 | C |
| BELONGS\_TO (참조 → 분야) | 수집 갈래 | C |
| HAS\_ATTRIBUTE (참조 → 속성) | 계측값, 모델 합의값 | M, A |
| TYPICALLY\_HAS (양식 → 속성) | 그 양식 참조들의 속성 백분위가 풀 전체와 효과 크기 0.8 이상 다르고 표본이 8장 이상일 때. 효과 크기와 표본 수를 `params`에 기록 | M, A |
| CONTRASTS\_WITH | 두 양식의 TYPICALLY\_HAS가 두 속성 이상에서 반대일 때 | M, A |
| RELATED\_TO | AAT의 연관 개념 | C |
| MAY\_EVOKE | 감상 개념의 모델 합의값 | A |
| REALIZED\_BY (속성 → 적용 규칙) | `kb/applications/web.yaml` | 초안 |
| INSPIRED\_BY (가이드 → 근거) | 실행 중에 가이드 컴파일러가 기록 | 해당 없음 |

**웹 적용 지식 0.1.** `kb/applications/web.yaml`의 규칙 하나는 속성 백분위를 토큰 값으로 옮기는 구간 선형 함수입니다.

```yaml
- id: app.web.radius
  input: attr.form.straightness
  output: radius.base
  mapping: {type: piecewise_linear, unit: px, points: [[0.0, 16], [0.5, 8], [0.8, 2], [1.0, 0]]}
  rationale: {ko: "곧은 선을 좋아할수록 모서리를 각지게", en: "..."}
  evidence: [{type: authored, note: "0.1 초안. 마감 뒤 실물 계측으로 대체"}]
  status: draft
```

| 규칙 | 입력 | 출력 토큰 | 기본 사상 (백분위 0 → 1) |
| --- | --- | --- | --- |
| `app.web.space.section` | 여백 | 구획 간격 | 48px → 144px |
| `app.web.layout.measure` | 여백 | 본문 폭 | 76자 → 60자 |
| `app.web.layout.gap` | 밀도 | 격자 간격, 열 수 | 32px, 1~2열 → 12px, 3~4열 |
| `app.web.type.base` | 밀도 | 본문 글자 크기 | 18px → 15px |
| `app.web.radius` | 직선성 | 모서리 반경 | 16px → 0px |
| `app.web.border` | 명암 대비 | 선 굵기와 선 색의 진하기 | 1px, 12% → 2px, 100% |
| `app.web.shadow` | 평면성 | 그림자 | 겹친 부드러운 그림자 → 없음 |
| `app.web.type.scale` | 덩어리 크기 | 글자 크기 배율 | 1.2 → 1.5 |
| `app.web.type.display` | 장식성 × 기하학성 | 제목 글꼴 갈래 | 담백·기하: 기하학 산세리프, 담백·유기: 휴머니스트 산세리프, 장식·기하: 슬랩 또는 데코, 장식·유기: 굵기 대비가 큰 세리프 |
| `app.web.type.weight` | 선 굵기 | 제목 굵기 | 300 → 800 |
| `app.web.color.accent_share` | 채도 | 강조색 면적 | 5% → 30% |
| `app.web.color.hues` | 색상 폭 | 강조 색상 수 | 1 → 3 |
| `app.web.layout.align` | 좌우 대칭 | 정렬 | 0.4 이하 비대칭 격자, 0.6 이상 가운데 정렬, 그 사이 왼쪽 정렬 |
| `app.web.texture` | 질감 | 요청서 문장(토큰 아님) | 0.7 이상일 때 종이나 입자 질감 권고 |
| `app.web.motion` | 차분함 ↔ 활기 | 전환 시간 | 400ms → 120ms. 값이 없으면 200ms |

색 팔레트는 규칙이 아니라 근거 이미지의 실제 색에서 뽑습니다(W7). 0.1의 사상값은 실물에서 잰 것이 아니라 직접 쓴 초안이므로 `status: draft`와 `evidence.type: authored`로 표시하고, 가이드의 근거 표에도 '규칙 초안'으로 보입니다. 실물 계측으로 바꾸는 일은 마감 뒤 순서에 있습니다.

**글꼴 목록.** `kb/applications/fonts.yaml`에 갈래별 후보를 2~3개씩 두고 한글 짝을 함께 적습니다. 산세리프 한글은 Pretendard입니다. 목록에 넣는 조건은 `npm view @fontsource/<이름> license`가 OFL-1.1을 돌려주는 것이며, 확인한 값과 날짜를 YAML에 기록합니다.

완료 기준은 다음과 같습니다.

1. `uv run python -m pipeline kb-lint`가 통과합니다. 모든 개념에 양 언어 이름, 정의, 출처, 등급이 있고, 규칙의 입력 속성과 출력 토큰이 존재하며, 사상이 단조롭고 범위 안에 있습니다.
2. 계측 속성 12개마다 정답을 아는 합성 이미지 단위 검사가 있습니다. 예를 들어 회색 단색은 채도 0, 좌우 반전으로 이어 붙인 이미지는 대칭 1, 수평·수직 격자는 직선성 0.9 이상입니다.
3. `reviewed`인 양식 개념은 모두 AAT 식별자를 가지며, 식별자를 Getty에 다시 물었을 때 이름이 일치합니다.

## 8. 작업 묶음 W2, W3, W4: 수집에서 릴리스까지

세 묶음은 한 갈래(데이터)가 이어서 진행하며, 관문 G3 때문에 `Eye_Got_Taste` 환경에서 시작한 세션에서만 실행할 수 있습니다.

### W2 수집과 권리 장부 (약 2시간)

목표는 권리가 확인된 참조 이미지 1,000장 안팎입니다. 걸러낸 뒤 800장 이상이 남아야 합니다.

| 출처 | 호출 | 조건 | 이미지 |
| --- | --- | --- | --- |
| 시카고 미술관 | `GET https://api.artic.edu/api/v1/artworks/search`에 `query`(Elasticsearch 질의), `fields`, `size`(최대 100), `from` | `is_public_domain`이 참이고 `image_id`가 있는 것. 받은 레코드에서 두 값을 다시 확인 | `https://www.artic.edu/iiif/2/{image_id}/full/843,/0/default.jpg` |
| 클리블랜드 미술관 | `GET https://openaccess-api.clevelandart.org/api/artworks/`에 `cc0`, `has_image=1`, `type`, `limit`, `skip`, `fields` | 받은 레코드의 `share_license_status`가 `CC0`인 것만 | `images.web.url` |

받는 필드는 시카고 쪽이 `id, title, artist_display, date_start, date_end, image_id, is_public_domain, artwork_type_title, department_title, classification_titles, style_titles, technique_titles, subject_titles, medium_display`이고, 클리블랜드 쪽이 `id, accession_number, title, creators, creation_date_earliest, creation_date_latest, type, department, culture, technique, share_license_status, images, url`입니다.

수집 규칙은 다음과 같습니다.

- 갈래별로 따로 질의합니다. 갈래는 회화, 판화, 드로잉, 직물, 디자인과 장식 미술, 건축 도면, 사진, 포스터와 책 여덟 가지이며, 각 출처의 유형 값에 대응시키는 표를 `pipeline/sources/strata.yaml`에 둡니다. 유형 값은 먼저 API에서 실제 목록을 받아 보고 채웁니다. 추측으로 적지 않습니다.
- 한 갈래가 전체의 20%를 넘지 않고, 한 작가가 5장을 넘지 않으며, 한 세기가 35%를 넘지 않게 뽑습니다. 뽑는 순서는 고정된 난수 씨앗으로 정해 다시 실행해도 같은 목록이 나오게 합니다.
- 요청은 초당 1회 이하로 보내고, 식별용 헤더에는 프로젝트 이름만 적습니다. 개인 이메일은 넣지 않습니다.
- 주제 용어에 누드가 들어간 레코드는 뺍니다. 그 밖에 빼야 할 것은 `kb/exclusions.yaml`에 식별자로 적습니다.
- 짧은 변이 600px 미만이거나 가로세로 비가 1:2.2를 넘는 이미지는 뺍니다.
- 지각 해시(pHash)의 해밍 거리가 6 이하인 쌍은 하나만 남깁니다.

권리 장부 `data/manifests/ledger.jsonl`에는 참조마다 출처, 출처 식별자, 라이선스, 근거 주소(레코드 API 주소), 확인 시각, 파일 sha256, 그리고 저장 가능, 표시 가능, AI 분석 가능 세 값을 적습니다. 장부에 없는 이미지는 다음 단계로 넘어가지 못합니다.

완료 기준은 다음과 같습니다.

1. `uv run python -m pipeline collect --target 1000`이 끝나고 `ledger.jsonl`에 800행 이상이 있으며 모두 `license: CC0`입니다.
2. 장부에서 무작위 30행을 뽑아 근거 주소를 다시 조회했을 때 30행 모두 공개 조건이 그대로입니다(`pipeline verify-rights --sample 30`).
3. 갈래, 작가, 세기 상한을 어긴 것이 0건이고, 중복 쌍이 0건입니다.
4. 같은 명령을 다시 실행하면 내려받기 없이 같은 장부가 나옵니다.

### W3 계측, 임베딩, 스타일 공간 (약 3시간, 대부분 계산 시간)

1. **계측.** W1의 12개 식을 모든 이미지에 적용해 `data/cache/measured.parquet`에 원값으로 저장합니다.
2. **임베딩.** CSD ViT-L, SigLIP 2 base, CLIP ViT-B/16의 이미지 벡터를 구해 파일 sha256과 모델 이름을 키로 캐시합니다. CPU 4개에서 1,000장 기준 CSD는 약 20분, 나머지는 각 5분 안팎으로 예상합니다. CSD를 받아 돌리는 데 30분 넘게 막히면 SigLIP 2만으로 진행하고 `manifest.json`에 `siglip2-only`로 적습니다.
3. **결합.** CSD와 SigLIP 2 벡터를 각각 평균을 빼고 길이를 1로 맞춘 뒤, CSD에 1.0, SigLIP 2에 0.5를 곱해 이어 붙입니다.
4. **분야 방향 제거.** 갈래를 맞히는 선형 분류기를 학습해 그 판별 방향을 벡터에서 투영으로 지웁니다. 이를 최대 3회 반복하되, 매회 아래 두 값을 재서 멈춥니다. 지운 뒤 갈래 분류 정확도(5겹 교차검증)가 기회 수준 + 10%p 이하가 되면 멈추고, 기관 양식 용어 기준 이웃 순도(가까운 10장 중 같은 양식 용어를 가진 비율)가 처음보다 상대 10% 넘게 떨어지면 직전 단계로 되돌립니다. 양식은 취향 신호이고 갈래는 아니므로, 갈래는 지우되 양식은 지키는지를 기관 기록으로 확인하는 것입니다.
5. **차원 축소.** PCA로 48차원으로 줄이고 길이를 1로 맞춰 `style.npy`를 만듭니다.
6. **유사도 보정.** 코사인 유사도를 그대로 쓰면 어디에나 가까운 이미지(허브)가 생깁니다. 2026년 5월 논문은 CSD 코사인이 화가의 15~39%를 구분하지 못하며, 이웃 평균을 빼는 보정(CSLS)이 이를 줄인다고 보고했습니다. 그래서 `sim(a,b) = 2·cos(a,b) − r(a) − r(b)`를 씁니다. `r(x)`는 x와 가장 가까운 10장의 평균 코사인입니다. 결과를 `sim.npy`에 저장하고, 엔진의 모든 거리 계산이 이것을 씁니다.

완료 기준은 다음과 같고, 수치는 모두 `manifest.json`의 `metrics`에 기록합니다.

1. 갈래 분류 정확도가 제거 전보다 내려가 기회 수준 + 10%p 이하입니다(구축 계획 4장의 기준). 도달하지 못하면 도달한 값을 그대로 기록하고 보고합니다.
2. 양식 이웃 순도가 제거 전의 90% 이상입니다. 구축 계획 4장은 이 자리에 속성 F1 하락 5%p 이내를 두었지만, 사람 주석이 없는 동안에는 기관의 양식 기록을 대신 씁니다.
3. 보정 뒤 허브 지표(각 이미지가 남의 10-이웃에 등장한 횟수의 왜도)가 보정 전보다 작습니다.
4. 계측 속성 중 색 관련 6개에 대해, 스타일 공간에서 가까운 10장의 속성 차이가 무작위 10장의 차이보다 작습니다(순열 검정 p < 0.01). 스타일 공간이 색 감각을 버리지 않았는지 보는 검사입니다.

### W4 속성, 비교 쌍, 이유 선택지, 릴리스 (약 2시간)

1. **백분위.** 속성 원값을 풀 안 백분위로 바꿔 `attributes.npy`에 넣습니다. 사용자에게 보이는 '높다, 낮다'는 풀 안에서의 위치입니다.
2. **모델 합의 속성.** 속성의 양 끝 문장 3개씩에 대해 SigLIP 2와 CLIP 각각으로 `평균 유사도(높음 문장) − 평균 유사도(낮음 문장)`을 구해 백분위로 바꿉니다. 두 모델이 모두 상위 30%이거나 모두 하위 30%인 이미지에만 값을 주고, 나머지는 NaN으로 둡니다. 속성 전체로 두 모델 백분위의 순위 상관이 0.5 미만이면 그 속성은 `held`로 내립니다. VLM이 허가되면 셋째 판정자로 더합니다.
3. **속성 방향.** 스타일 48차원에서 각 속성 백분위를 맞히는 릿지 회귀를 학습해 가중치를 `attr_directions.npy`에 넣고, 5겹 교차검증 R²를 함께 적습니다. 방향은 비교 쌍을 고를 때 쓰고, R²는 스타일 공간이 그 속성을 얼마나 담고 있는지 보여 주는 지표로 기록합니다.
4. **비교 쌍.** 속성 하나만 다르고 나머지는 비슷한 두 장을 찾습니다. 조건은 대상 속성의 백분위 차이 0.5 이상, 다른 계측 속성의 차이가 각각 0.15 이하이며, 대상 속성 방향을 지운 스타일 거리가 작은 순으로 속성당 40쌍입니다. 조건을 채우는 쌍이 10개 미만인 속성은 조건을 0.2까지 풀고, 그래도 부족하면 그 속성의 쌍은 만들지 않습니다.
5. **이유 선택지.** 이미지마다 백분위가 0.8 이상이거나 0.2 이하인 속성을 극단적인 순으로 최대 8개 고르고, 4개가 안 되면 그다음으로 극단적인 속성으로 채웁니다. 문구는 개념 YAML의 `chips`에서 가져옵니다. 문구를 모델이 만들지 않습니다.
6. **첫 12장.** 보정 유사도로 가장 먼 것을 차례로 고르는 방식(k-center)으로 12장을 뽑되 한 갈래에서 3장을 넘지 않게 합니다. 시작점을 바꿔 5묶음을 만듭니다.
7. **릴리스.** `uv run python -m pipeline release --version 0.1.0`이 4장의 폴더를 만들고 4장의 일곱 조건을 검사합니다. 끝나면 폴더를 묶어 `/mnt/project-files/kb-release/0.1.0.tar`로 복사해 다른 스레드가 쓸 수 있게 합니다.

완료 기준은 다음과 같습니다.

1. `uv run python -m eval.checks release data/release/0.1.0`이 통과합니다.
2. `reviewed` 상태의 양식 개념이 10개 이상이고, 속성이 14개 이상(계측 12개와 합의 2개 이상)입니다. 못 미치면 실제 수를 보고합니다.
3. 비교 쌍이 있는 속성이 8개 이상입니다.
4. `metrics`에 W3의 네 수치와 속성별 R², 모델 간 순위 상관이 기록돼 있습니다.

## 9. 작업 묶음 W5: 취향 엔진

엔진은 `(릴리스, 응답 목록, 설정)`을 받아 `(다음 항목, 중간 결과, 프로필 스냅숏)`을 돌려주는 순수 함수 묶음입니다. 약 5시간을 잡습니다. 아래 기본값은 모두 `engine/config.py`의 `EngineConfig`에 두고 `eval/preregistered.yaml`에 같은 값을 적습니다. 기본값은 잠정값이며 W10의 시뮬레이터가 확정합니다.

### 선호 모델

가우시안 과정 회귀를 씁니다. 선형 모델 하나로는 서로 다른 취향 두 개를 가진 사람의 점수가 상쇄되지만, 이 모델은 스타일 공간의 여러 곳에 따로 봉우리를 둘 수 있어 복수 취향을 그대로 담습니다. 참조가 1,000장, 응답이 수십 개라서 넘파이로 즉시 계산됩니다.

- 관측값은 `y = 평가 / 2`(−1~+1)입니다. 건너뛰기는 관측값이 아니며 다시 보여 주지 않는 목록에만 들어갑니다.
- 핵은 두 부분의 합입니다. `k(a,b) = exp(−(1 − cos(a,b)) / ℓ) + γ · Σ_k m_k · (A_ak − 0.5)(A_bk − 0.5)`. 앞부분은 스타일 벡터의 유사도이고, 뒷부분은 속성 백분위 `A`의 유사도입니다.
- `m_k`는 사용자가 속성 k를 이유로 고르거나 비교 쌍에서 답한 횟수 `c_k`로 정합니다. `m_k = min(1, c_k / 3)`. 처음에는 0이라 속성 항이 꺼져 있고, 사용자가 이유를 말할수록 그 속성이 비슷한 이미지끼리 점수가 함께 움직입니다. 이유 선택이 추천을 바꾸는 경로가 이것 하나이므로 설명할 수 있습니다.
- 기본값은 `ℓ = 0.35`, `γ = 0.5`, 관측 잡음 분산 `0.3`입니다. 값이 없는 속성(NaN)은 0.5로 봅니다.
- 결과는 풀 전체에 대한 예측 평균 `μ`와 공분산 `Σ`입니다.

### 다음 이미지 고르기

첫 12장은 릴리스의 `seeds.json`에서 세션마다 한 묶음을 씁니다. 그 뒤로는 8장을 한 주기로 `적합, 정보, 새로움, 적합, 정보, 다양성, 적합, 새로움` 순서로 슬롯을 돌립니다.

| 슬롯 | 고르는 기준 |
| --- | --- |
| 적합 | 아직 안 본 이미지 중 `μ`가 가장 높은 것. 군집이 둘 이상이면 군집을 번갈아 가며, 후보와 가장 가까운 '좋아요' 이미지가 그 차례의 군집에 속해야 합니다 |
| 정보 이득 | 그 이미지를 평가하면 풀 전체의 불확실성이 가장 많이 줄어드는 것. `ΔV(x) = Σ_j Σ(x,j)² / (Σ(x,x) + 잡음)`이 가장 큰 이미지입니다. 근사가 아니라 정확한 값입니다 |
| 새로움 | 지금까지 본 모든 이미지와 가장 먼 것. 단 `μ ≥ −0.3`인 것 중에서 고릅니다 |
| 다양성 | 지금까지 가장 적게 보여 준 갈래에서 `μ`가 가장 높은 것 |

표시 권리가 없거나, 제외 목록에 있거나, 이미 본 이미지는 어느 슬롯에서도 나오지 않습니다. 동점은 참조 식별자 순으로 깹니다.

### 비교 쌍

평가 16개 이후부터 6번째마다 비교 쌍을 하나 넣고, 세션당 6개를 넘지 않습니다. 속성은 '좋아요' 이미지들 사이에서 백분위 분산이 가장 큰 것, 곧 사용자의 취향이 그 속성에 대해 아직 갈리는 것을 고릅니다. 그 속성의 쌍 가운데 사용자의 '좋아요' 이미지들과 가장 가까운 쌍을 냅니다. 답은 A, B, 둘 다 아님 세 가지입니다. A나 B를 고르면 그 속성의 방향별 선택 횟수에 더하고 `c_k`를 올립니다.

### 중간 결과와 마무리 권유

- 중간 결과는 평가 20개 이상, '좋아요' 6개 이상일 때 처음 권하고 이후 10개마다 권합니다.
- 마무리는 평가 30개 이상이면서, 남은 후보의 최대 `ΔV`가 전체 분산의 1% 미만이거나 '강함' 군집의 안정도가 모두 0.75 이상일 때 권합니다. 평가 80개가 상한입니다.
- 권유일 뿐 강제하지 않습니다. 사용자는 언제든 계속하거나 끝낼 수 있습니다.

### 군집 (복수 취향)

1. 대상은 평가가 +1 이상인 이미지입니다. +2는 가중치 2, +1은 가중치 1입니다.
2. 거리는 `sim.npy`의 보정 유사도에서 옵니다. 평균 연결 계층 군집을 만들고, 풀 전체 쌍 유사도의 85백분위에 해당하는 높이에서 자릅니다. 임계값을 절대 수치가 아니라 풀의 분포로 정해야 릴리스가 바뀌어도 의미가 유지됩니다.
3. 3장 미만인 묶음은 군집으로 세우지 않고 '아직 묶이지 않은 취향'으로 따로 보여 줍니다.
4. 군집끼리는 어떤 경우에도 합치거나 평균하지 않습니다. 엔진 어디에도 여러 군집에 걸친 평균 벡터를 만드는 함수를 두지 않습니다.
5. 평가가 −1 이하인 이미지도 같은 방법으로 묶어 '피하는 방향'으로 보여 줍니다.

### 안정도, 강도, 상태

- 안정도는 '좋아요' 집합을 200번 복원 추출해 다시 군집했을 때, 각 군집과 가장 겹치는 묶음의 자카드 값의 평균입니다. 난수 씨앗은 세션 식별자에서 만들어 결과가 재현됩니다.
- 강도는 세 단계입니다. 강함은 6장 이상, 안정도 0.75 이상, 평균 평가 1.5 이상입니다. 보통은 4장 이상, 안정도 0.6 이상입니다. 나머지는 약함입니다.
- 상태는 세 가지입니다. 약함이거나 4장 미만이면 후보, 직전 승인 버전에 대응하는 군집이 없으면 새로 발견, 그 밖은 확정입니다.
- 군집 설명이 A 등급 속성만으로 이루어지면 화면에 보이는 강도를 한 단계 낮춥니다(`display_tier`).

### 군집 설명

- 속성: 군집 구성원의 평균 백분위에서 0.5를 뺀 값이 ±0.2 이상이고, 구성원의 70% 이상이 같은 쪽에 있는 속성을 크기순으로 최대 5개 씁니다. 각 속성에 등급을 붙입니다.
- 직접 말한 근거: 그 군집의 이미지에서 사용자가 고른 이유 선택지의 횟수, 비교 쌍에서 고른 방향과 횟수를 함께 적습니다.
- 제목: 가장 큰 속성 두 개의 쉬운 말을 잇습니다. 예: '차분한 색 · 넓은 여백'. 양식 이름으로 제목을 짓지 않습니다.
- 관련 양식: 구성원의 40% 이상이면서 3장 이상이 같은 기관 양식 용어를 가지고 그 개념이 `reviewed`일 때만 붙이고, '기관 기록 5장 중 3장'처럼 근거를 함께 냅니다. 평가 중 화면에는 내보내지 않습니다.

### 버전과 승인, 진입 경로

- 세션을 끝내면 스냅숏을 초안 버전으로 저장하고, 직전 승인 버전과의 차이를 항목별로 만듭니다. 차이의 종류는 새로 발견, 강해짐, 약해짐, 그대로, 이번에 관찰되지 않음입니다.
- 군집의 대응은 근거 이미지 집합의 자카드 0.3 이상, 또는 두 군집 사이 평균 보정 유사도가 군집 임계값 이상일 때로 봅니다.
- 이번에 관찰되지 않은 군집은 자동으로 지우지 않습니다. 사용자가 차이 목록에서 지우기로 승인할 때만 빠집니다.
- 진입 경로 '신규'는 위 절차 그대로입니다. '전이'는 승인된 버전이 있으면 평가 없이 가이드 단계로 갑니다. '심화'는 고른 군집 하나를 대상으로 적합과 정보 이득 슬롯의 후보를 그 군집 주변(임계값 이내)으로 좁힙니다.

### 완료 기준

1. `uv run pytest tests/engine -q`가 통과합니다. 아래 검사가 들어 있어야 합니다.
2. 재현: 같은 입력으로 두 번 계산한 스냅숏의 바이트가 같습니다. 이전 평가를 고친 결과가, 고친 응답 목록을 처음부터 다시 계산한 결과와 같습니다.
3. 복수 취향 보존: 견본 릴리스에 취향 영역 두 개를 심은 가상 사용자가 잡음 없이 40번 평가하면, 두 영역이 각각 F1 0.8 이상으로 다른 군집에 잡히고, 두 영역의 이미지를 10% 넘게 섞은 군집이 없습니다.
4. 평균 금지: 적합 슬롯이 고른 후보가 항상 한 군집에 임계값 이내로 가깝습니다. 두 군집의 중간 지점 이미지를 고르지 않습니다.
5. 선택 규칙의 효과: 가상 사용자 200명에서, 취향 영역을 모두 찾을 때까지 필요한 평가 수의 중앙값이 무작위 선택보다 20% 이상 적습니다. 미달이면 수치를 그대로 보고합니다.
6. 순수성: `engine/`이 금지된 모듈을 import하지 않습니다.
7. 속도: 참조 1,000장, 응답 60개에서 전체 재계산이 100ms 이하입니다.

## 10. 작업 묶음 W6, W7: API와 가이드 컴파일러

### W6 API와 저장 (약 4시간)

5장의 테이블과 6장의 경로를 구현합니다. 구현할 때 지킬 점은 다음과 같습니다.

- 설정은 환경 변수로만 받습니다. `EGT_DB_URL`(기본 `sqlite:///data/app.sqlite`), `EGT_RELEASE_DIR`, `EGT_KB_VERSION`, `EGT_SECRET`(쿠키 서명), `EGT_ADMIN_EMAILS`, `EGT_LLM_BRIEF`(기본 off). 이름을 `.env.example`에 적습니다.
- 시작할 때 릴리스의 `manifest.json` 해시를 대조하고, 어긋나면 뜨지 않습니다.
- 엔진 결과는 요청마다 응답 목록에서 다시 계산합니다. 상태를 메모리에 쌓지 않고, `(세션, 응답 수)`를 키로 한 작은 캐시만 둡니다. 서버를 다시 띄워도 결과가 같아야 합니다.
- 비밀번호는 argon2id로 해시합니다. 임시 세션 토큰은 무작위 32바이트이고 해시만 저장합니다. 쿠키는 httpOnly, SameSite=Lax입니다.
- 1차에서는 메일을 보내지 않습니다. 이메일 인증과 비밀번호 재설정은 범위 밖이며 화면에 그렇게 안내합니다.
- 이미지는 릴리스 폴더의 WebP를 그대로 내보내고 긴 캐시 헤더를 붙입니다.
- 가입이나 로그인 때, 쿠키에 있는 임시 세션과 그 프로필을 계정으로 옮깁니다. 계정에 이미 승인된 프로필이 있으면 임시 세션의 결과는 초안 버전으로 들어가 승인을 기다립니다.

완료 기준은 다음과 같습니다.

1. `uv run pytest tests/api -q`가 통과합니다. 6장의 '지켜야 하는 성질' 여섯 가지가 각각 검사로 들어 있습니다.
2. `uv run python -m api.demo`가 견본 릴리스로 세션 생성, 평가 30회, 비교 2회, 마무리, 승인, 가이드 생성, 요청서 조회를 끝까지 수행하고 각 단계의 요약을 출력합니다.
3. `alembic upgrade head`가 빈 파일에서 통과하고, `docs/openapi.json`이 실제 앱과 일치합니다.
4. 다른 사용자의 세션, 프로필, 가이드를 조회하는 검사가 모두 404를 받습니다.

### W7 가이드 컴파일러 (약 4시간)

`engine/guide/`에 순수 함수로 만듭니다. 입력은 승인된 프로필 버전, 주 군집 하나, 선택 사항인 보조 군집 하나, 분야(web)입니다. 출력은 디자인 토큰, 가이드 본문, 요청서 네 벌(AI용과 디자이너용, 한국어와 영어), 근거 표, 검증 결과입니다.

**두 군집을 함께 쓸 때.** 평균하지 않습니다. 구조에 해당하는 토큰(간격, 격자, 모서리, 글꼴, 배경과 글자색)은 주 군집에서만 가져오고, 보조 군집은 강조색 하나와 이미지 처리 문장에만 반영합니다. 가이드에 어느 값이 어느 군집에서 왔는지 적습니다.

**색 팔레트 (근거 이미지에서 직접).**

1. 주 군집의 근거 이미지 픽셀을 평가 가중치로 모아 OKLab에서 k-평균(k=6)으로 묶습니다.
2. 배경색은 면적이 가장 넓은 색입니다. 밝기가 0.35~0.65 사이이면 가까운 쪽 끝(0.2 이하 또는 0.92 이상)으로 밝기만 옮깁니다.
3. 글자색은 배경과 같은 색상에 채도를 0.02 이하로 낮추고, 대비가 7:1 이상이 될 때까지 밝기를 옮긴 색입니다.
4. 강조색은 채도가 가장 높으면서 배경과 색차가 0.15 이상인 색입니다. 배경과의 대비가 3:1에 못 미치면 색상과 채도를 유지한 채 밝기만 옮깁니다. 강조색 위에 놓는 글자색은 흰색, 글자색, 배경색 중 대비가 가장 높은 쪽이며 4.5:1 이상이어야 합니다(어두운 배경에서는 흰색과 글자색이 모두 밝아 배경색이 필요합니다).
5. 표면색, 옅은 글자색, 선 색은 배경색과 글자색을 OKLab에서 섞어 만들고 각각의 대비 기준을 확인합니다.
6. 옮기기 전의 원래 색과 그 색이 나온 이미지 식별자를 토큰의 근거에 남깁니다.

**규칙 적용.** `applications.web.json`의 규칙마다 군집의 속성 평균 백분위를 넣어 토큰 값을 얻습니다. 군집 설명에 쓰이지 않은 속성(효과가 ±0.2 미만)의 규칙은 적용하지 않고 중립 기본값을 쓰며, 근거 표에 '취향 근거 없음, 기본값'으로 적습니다. 근거가 없는 값을 취향인 것처럼 내놓지 않기 위해서입니다.

**토큰 파일.** Design Tokens Format Module 2025.10을 따릅니다. 파일 이름은 `taste.tokens.json`입니다.

```json
{
  "color": {
    "$type": "color",
    "background": {
      "$value": {"colorSpace": "srgb", "components": [0.96, 0.95, 0.92], "hex": "#F5F2EB"},
      "$extensions": {"taste.eyegot": {"rule": "palette.background", "cluster": "c1",
        "references": ["aic:27992", "cma:94979"], "tier": "M", "adjusted": false}}
    }
  },
  "radius": {"base": {"$type": "dimension", "$value": {"value": 2, "unit": "px"},
    "$extensions": {"taste.eyegot": {"rule": "app.web.radius", "cluster": "c1", "tier": "M", "rule_status": "draft"}}}}
}
```

토큰 묶음은 `color`(background, surface, text, text-muted, border, accent, on-accent), `font`(family-display, family-body, family-mono, weight-display), `type`(base, scale, 그리고 display, heading, body, caption의 typography 합성 토큰), `space`(unit, section, gap), `layout`(measure, columns), `radius`, `border`, `shadow`, `motion`(duration, easing)입니다. 이름에는 `{`, `}`, `.`을 쓰지 않고 `$`로 시작하지 않습니다. CSS 변수 파일도 같은 값에서 함께 만듭니다.

**요청서.** Jinja2 템플릿 네 벌로 만듭니다. AI용은 지시문 형식으로 목표, 토큰 전문, 해야 할 것과 하지 말아야 할 것, 화면 구성 요소별 적용, 접근성 조건을 담습니다. 디자이너용은 취향 요약, 근거 이미지 목록과 출처, 속성별 방향과 근거 수, 토큰 요약, 열어 둔 부분을 담습니다. 템플릿에 들어가는 낱말은 지식 베이스의 이름과 쉬운 말에서만 가져옵니다.

**검증기.** 하나라도 통과하지 못하면 가이드를 저장하지 않고 어느 검증기가 왜 막았는지 돌려줍니다.

| 검증기 | 확인하는 것 |
| --- | --- |
| V1 근거 | 모든 토큰에 규칙 식별자가 있고, 색 토큰에는 근거 이미지 식별자가 있으며, 식별자가 모두 릴리스와 프로필 버전에 존재 |
| V2 용어 | 요청서와 가이드에 나온 지식 베이스 개념 이름이 모두 `reviewed` 상태. A 등급에서 온 문장에는 'AI 추정' 표시가 있음 |
| V3 대비 | 글자색과 배경 4.5:1 이상, 큰 글자 3:1 이상, 강조색과 배경 3:1 이상, 강조색 위 글자 4.5:1 이상 (WCAG 2.2의 1.4.3, 1.4.11) |
| V4 형식 | 토큰 파일이 저장소의 JSON 스키마(`engine/guide/dtcg.schema.json`)를 통과하고 이름 규칙을 지킴 |
| V5 재현 | 같은 입력으로 두 번 만든 결과의 해시가 같음 |
| V6 정직성 | '취향 근거 없음, 기본값'인 토큰이 요청서에서 취향으로 서술되지 않음. 규칙 초안에서 온 값에 '규칙 초안' 표시가 있음 |

완료 기준은 다음과 같습니다.

1. `uv run pytest tests/guide -q`가 통과합니다. 검증기마다 통과 사례와 막는 사례가 하나 이상 있습니다.
2. 견본 릴리스로 만든 가상 프로필 50개에 대해 가이드를 만들었을 때 V1~V6 통과율이 100%입니다. 대비를 맞추지 못하는 팔레트가 나오면 실패가 아니라 밝기 조정으로 해결돼야 합니다.
3. 서로 다른 군집 두 개로 만든 토큰이 실제로 다릅니다. 가상 프로필 50개에서 임의의 두 가이드를 골랐을 때 값이 다른 토큰의 비율이 중앙값 40% 이상입니다. 누구에게나 같은 가이드가 나오는 것을 막는 검사입니다.
4. 만든 CSS 변수 파일을 견본 HTML 한 장에 적용해 Playwright로 열었을 때, 계산된 글자색과 배경색의 대비가 V3 기준을 실제로 만족합니다.

## 11. 작업 묶음 W8, W9: 프론트엔드와 관리자 화면

이 장의 작업은 관문 G1이 열린 뒤에 시작합니다. 여기서는 화면이 해야 하는 일과 판정 기준만 정하고, 시각 표현은 베르니가 설치할 디자인 skill의 안내를 따릅니다. 두 묶음을 합해 약 9시간을 잡습니다.

### 시작할 때 준비돼 있어야 하는 것

- `docs/openapi.json`과 그것을 구현한 API (W6). 아직 없으면 W0의 뼈대 API와 견본 릴리스로 시작합니다.
- 브랜드 규정(PRD): 워드마크 `eye got taste.`, 색 Paper `#EBE9E3`, Off White `#F7F6F2`, Ink `#252521`, Muted `#77776F`, Marker `#D5E34D`, 글꼴 Manrope ExtraBold(영문 제목), Pretendard(본문), IBM Plex Mono(보조 정보). 도감 같은 편집 디자인을 지향하고, 무거운 카드 UI와 둥근 모서리를 피합니다.
- 평가 화면의 중립 규정(PRD): 이미지를 평가하는 화면은 흰색과 회색만 씁니다. 강조색 Marker를 이미지 근처에 두지 않습니다. 화면의 색이 판단에 영향을 주지 않게 하기 위해서입니다.

### 기술 규칙

- Next.js App Router, TypeScript 엄격 모드. API 타입은 `openapi-typescript`로 생성한 것만 씁니다. `next.config`의 rewrite로 `/api`를 백엔드에 연결해 쿠키가 같은 출처에서 동작하게 합니다.
- 글꼴는 npm 패키지에서 자체 호스팅합니다. 브랜드 색과 간격은 CSS 변수 한 파일에 둡니다.
- 화면 글은 `web/messages/ko.json`에 모으고, 영어는 요청서 내용에만 제공합니다(F10).
- 서버에서 온 개념 이름과 설명을 화면에서 바꾸거나 지어내지 않습니다. 화면은 받은 것을 보여 주기만 합니다.

### 화면별 요구

| 화면 | 경로 | 해야 하는 일 | 상태와 조작 |
| --- | --- | --- | --- |
| S01 랜딩 | `/` | 서비스가 무엇을 해 주는지 한 화면에 설명하고 시작, 이어하기, 로그인으로 보냄 | 진행 중인 임시 세션이 있으면 이어하기를 먼저 보여 줌 |
| S02 목적 선택 | `/start` | 진입 경로(신규, 전이, 심화)와 분야 선택. 웹·앱만 선택 가능, 나머지는 '준비 중' | 승인된 프로필이 없으면 전이와 심화는 비활성과 이유 안내 |
| S03 평가와 이유 | `/s/[id]/rate` | 이미지 한 장을 −2~+2로 평가하거나 건너뜀. 평가 뒤 이유 선택지 4~8개와 직접 입력. 이전 답 수정. 진행 표시. 이미지 신고 | 키보드 1~5(−2~+2), S(건너뛰기), ←(이전). 이유는 선택 사항이며 건너뛸 수 있음. 이미지 로딩, 실패, 후보 소진 상태 |
| S04 비교와 중간 결과 | `/s/[id]/compare`, `/s/[id]/interim` | 두 장 중 끌리는 쪽 선택(A, B, 둘 다 아님). 중간 결과는 묶음별 대표 이미지와 쉬운 말 속성만 보여 주고 계속 또는 마무리를 고르게 함 | 키보드 A, B, N. 중간 결과에 양식 이름이 나오지 않음 |
| S05 컬렉션 | `/p/[versionId]` | 취향 묶음을 합치지 않고 나란히 보여 줌. 묶음마다 강도(강함, 보통, 약함)와 상태(확정, 후보, 새로 발견). 피하는 방향과 아직 묶이지 않은 취향은 따로 | 묶음이 하나도 없을 때의 안내와 더 평가하기 |
| S06 취향 상세, 개념 상세 | `/p/[versionId]/c/[clusterId]`, `/concept/[id]` | 속성 설명마다 등급 표시(계측, 기관 기록, AI 추정)와 근거 이미지. 고른 이유와 비교 결과. 관련 양식은 근거 수와 출처 링크와 함께. 개념 상세는 정의, 출처, 관계, 예시 | 모든 주장에서 근거로 갈 수 있음 |
| S07 가이드와 요청서 | `/p/[versionId]/guide` | 주 군집과 보조 군집 선택, 가이드 생성. 토큰을 실제로 적용한 미리보기, 토큰별 근거, 검증 결과. 요청서를 대상(AI, 디자이너)과 언어(한국어, 영어)별로 보고 복사. 토큰 파일 내려받기 | 검증기가 막았을 때 이유 표시. 복사 성공 표시. 미리보기 영역에만 사용자의 토큰을 적용하고 나머지 화면은 브랜드 색 유지 |
| S08 저장, 이어하기, 프로필, 변경 승인 | `/me`, `/login`, `/signup`, `/p/[versionId]/review` | 가입과 로그인, 이어할 세션 목록, 버전 기록, 초안의 차이 목록을 항목별로 승인하거나 거절, 계정 삭제 | 승인 전에는 어떤 변경도 프로필에 반영되지 않음을 화면에서 알 수 있음 |
| S09 관리자 | `/admin` 아래 | 개요(릴리스 지표, 대기 수), 개념 검수, 참조 검수(권리, 속성, 등급, 노출 제외), 주석 모드, 일치도 리포트, 변경 파일 내보내기 | 관리자가 아니면 접근 불가. 주석 모드에서는 다른 주석자의 답과 모델의 값이 보이지 않음 |

모든 화면은 로딩, 빈 상태, 오류, 권한 없음 네 가지 상태를 갖습니다. 폭 360px부터 1440px까지 대응하고, 키보드만으로 전체 경로를 지나갈 수 있어야 합니다.

### 완료 기준

1. `pnpm -C web build`와 `pnpm -C web test`(Vitest)가 통과합니다. 타입 오류가 없습니다.
2. Playwright 종단 검사 `web/e2e/main-path.spec.ts`가 실제 API와 견본 릴리스로 랜딩, 목적 선택, 평가 30회(키보드), 비교, 중간 결과, 마무리, 컬렉션, 취향 상세, 승인, 가이드 생성, 요청서 복사까지 통과합니다. 같은 검사를 진짜 릴리스 0.1.0으로도 한 번 통과시킵니다.
3. 두 번째 종단 검사가 가입, 로그아웃, 로그인, 이어하기, 새 세션의 초안 승인과 거절을 통과합니다.
4. S03과 S04의 화면 글에 릴리스의 양식 이름이 한 번도 나오지 않습니다. 종단 검사가 평가 내내 화면 글을 모아 대조합니다.
5. S03의 이미지 주변 영역에서 계산된 배경색과 글자색의 채도가 모두 0.02 이하입니다. 중립 규정을 수치로 확인하는 검사입니다.
6. 화면 9종 각각에서 axe 검사의 serious와 critical 위반이 0건입니다.
7. 폭 360px과 1440px에서 화면 9종의 스크린샷을 찍어 가로 넘침이 없음을 확인하고, 스크린샷을 베르니에게 보냅니다.
8. 도구가 판정할 수 없는 것, 곧 브랜드 인상과 디자인 완성도는 베르니의 검토로 확정합니다. 이 항목만은 사람의 판단임을 분명히 해 둡니다.

### 주석 파이프라인 가운데 화면이 아닌 부분

주석 파이프라인 명세(`docs/annotation-pipeline.md`)의 명령 네 개(`annotation-sample`, `agreement`, `promote`, `probes`)와 `annotations` 테이블, 지침서 틀은 화면이 아니므로 G1을 기다리지 않습니다. 갈래 C가 W10과 함께 만들고, 그 문서의 인수인계 확인표 여섯 항목을 완료 기준으로 삼습니다. 주석 모드 화면과 일치도 리포트 화면만 W9에서 G1 뒤에 만듭니다.

## 12. 작업 묶음 W10, W11: 평가 하네스와 VLM 단계

### W10 평가 하네스 (약 3시간)

결과가 옳은지를 만든 쪽의 판단이 아니라 명령의 종료 코드와 수치로 판정하게 하는 장치입니다. 마감까지는 아래 세 가지를 만듭니다.

**사전 등록 파일 `eval/preregistered.yaml`.** 이 문서의 모든 수치 기준과 엔진 기본값을 측정하기 전에 적어 둡니다. 형식은 `{id, 설명, 측정 명령, 기준, 상태(provisional 또는 confirmed)}`이고, 아래에 `changes` 목록을 둡니다. 측정한 뒤에 기준을 바꾸려면 `changes`에 날짜, 옛 값, 새 값, 이유를 적어야 하며, CI는 `changes`에 기록 없이 기준 값이 바뀐 커밋을 막습니다.

**무결성 검사 `python -m eval.checks`.**

| 명령 | 확인하는 것 |
| --- | --- |
| `eval.checks release <폴더>` | 4장의 릴리스 조건 일곱 가지 |
| `eval.checks rights` | 장부의 모든 행이 CC0이고, 릴리스의 참조가 모두 장부에 있으며, 제외 목록의 참조가 릴리스에 없음 |
| `eval.checks provenance` | 사용자에게 보일 수 있는 모든 개념, 관계, 규칙에 출처와 등급이 있음 |
| `eval.checks leak` | 평가 중 API 응답과 화면 글에 양식 이름이 없음 |
| `eval.checks isolation` | `anthropic` import가 `pipeline/vlm.py`에만 있고, `engine/`이 금지된 모듈을 쓰지 않음 |
| `eval.checks all` | 위 전부. 하나라도 어기면 0이 아닌 값으로 끝남 |

**가상 사용자 시뮬레이터 `python -m eval.simulator`.** 서비스와 같은 `engine/` 코드를 그대로 부릅니다.

- 가상 사용자는 정답을 가집니다. 풀에서 고른 이미지 1~3장을 중심으로 한 취향 영역(중심과의 보정 유사도가 군집 임계값 이상인 이미지), 싫어하는 속성 0~2개, 평가 잡음(표준편차 0.5), 건너뛰기 확률 5%입니다. 평가는 `영역 안이면 +2 근처, 싫어하는 속성이 강하면 −2 근처, 나머지는 0 근처`에 잡음을 더해 반올림합니다.
- 측정값은 네 가지입니다. 취향 영역을 모두 찾을 때까지의 평가 수, 군집과 정답 영역의 일치도(조정 랜드 지수), 서로 다른 영역이 한 군집에 섞인 비율, 마무리 권유 시점의 평가 수입니다.
- 마감 전에 돌릴 격자는 군집 임계값 백분위 3가지(80, 85, 90), 슬롯 주기 3가지(기본, 적합 위주, 정보 위주), 핵 폭 `ℓ` 3가지(0.25, 0.35, 0.5)이며 조합마다 가상 사용자 200명입니다. 무작위 선택과 유사도만 쓰는 단순 규칙을 기준선으로 함께 돌립니다.
- 결과는 `eval/reports/sim-<날짜>.json`과 요약 표로 남기고, 가장 좋은 조합을 `EngineConfig`의 기본값으로 올리면서 `preregistered.yaml`의 해당 항목을 confirmed로 바꿉니다.

완료 기준은 다음과 같습니다.

1. `uv run python -m eval.checks all`이 견본 릴리스와 진짜 릴리스 0.1.0에서 통과합니다.
2. 시뮬레이터가 격자를 30분 안에 끝내고 리포트를 씁니다. 같은 씨앗으로 다시 돌리면 같은 수치가 나옵니다.
3. 확정한 설정에서, 섞임 비율이 5% 이하이고, 취향 영역이 둘인 가상 사용자의 80% 이상이 평가 40개 안에 두 영역을 모두 찾습니다. 미달이면 수치를 그대로 보고하고 기본값은 provisional로 둡니다.
4. 기준선보다 나은지(9장 완료 기준 5번)를 리포트에 함께 적습니다.

구축 계획 4장의 수치 기준 16개 가운데 사람 주석이나 실제 사용자가 필요한 항목(속성 일치도, 왕복 검증, 사용자 테스트)은 마감 범위가 아닙니다. `preregistered.yaml`에 항목은 적되 상태를 `not_measured`로 두고, 측정하지 않았다는 사실이 관리자 화면 개요에 보이게 합니다.

### W11 VLM 단계 (관문 G2, 코드만 준비)

허가 전에는 Claude API를 한 번도 부르지 않습니다. 토큰 수를 세는 호출도 API 호출이므로 하지 않습니다. 준비해 두는 것은 다음과 같습니다.

- `pipeline/vlm.py`: 이미지 한 장에 대해 A 등급 속성 5개와 감상 개념 4개를 통제 어휘 안에서만 답하게 하는 구조화 출력 호출. 모델은 `claude-opus-5-5`, 배치 처리. 구현하는 스레드는 시작할 때 `claude-api` skill을 읽고 그 문서의 SDK 사용법을 따릅니다.
- `python -m pipeline vlm --dry-run`: 대상 이미지 수, 요청 수, 이미지 크기와 프롬프트 길이로 계산한 예상 토큰과 비용을 네트워크 없이 출력합니다. 이 출력이 베르니에게 보내는 허가 요청서의 내용입니다. 앞선 추정(3,000장에 50~100달러)에 비례하면 1,000장에 약 17~33달러입니다.
- 실행 잠금: 환경 변수 `EGT_VLM_APPROVAL`에 허가 근거(날짜와 허가 문장)가 없으면 `--dry-run` 없이 실행했을 때 즉시 끝납니다. 실행하면 `vlm_calls`에 허가 근거와 실제 사용량을 기록합니다.
- 결과의 쓰임: VLM은 W4의 모델 합의에서 셋째 판정자가 됩니다. 세 판정자 중 둘 이상이 같은 쪽일 때 값을 주며, VLM 단독으로는 어떤 속성도 확정하지 못합니다.

완료 기준은 다음과 같습니다.

1. `uv run python -m pipeline vlm --dry-run`이 API 키 없이 동작하고 요청 수와 예상 비용을 출력합니다.
2. 허가 근거 없이 실행하면 0이 아닌 값으로 끝나고 네트워크 요청이 0건임을 검사가 확인합니다.
3. 녹화된 가짜 응답으로 구조화 출력의 파싱과 통제 어휘 밖 답의 거절을 검사합니다.

## 13. 일정과 병렬 운영

### 작업량과 갈래

| 갈래 | 작업 묶음 | 예상 시간 | 조건 |
| --- | --- | --- | --- |
| 선행 | W0 뼈대와 계약 고정 | 2시간 | 없음. 가장 먼저 |
| A 데이터 | W1, W2, W3, W4 | 10시간 | G3. `Eye_Got_Taste` 환경에서 시작한 세션 |
| B 엔진과 API | W5, W6 | 9시간 | 견본 릴리스로 진행 |
| C 가이드와 검증 | W7, W10, W11 | 8.5시간 | 견본 릴리스로 진행 |
| D 화면 | W8, W9 | 9시간 | G1. 디자인 skill 설치 뒤 |
| 통합 | 진짜 릴리스 연결, 종단 검사, 고치기 | 2시간 | A~D 완료 |
| 최종 검수 | 14장의 검수표 실행과 보고 | 1시간 | 통합 완료 |

W0이 끝나면 네 갈래는 서로 다른 폴더만 건드리고, 4~6장의 계약과 견본 릴리스로만 만나기 때문에 동시에 진행할 수 있습니다. 가장 긴 갈래가 10시간이므로 전체에 필요한 시간은 최소 `2 + 10 + 3 = 15시간`입니다.

### 마감에서 거꾸로 계산한 시한 (KST)

| 항목 | 권장 | 늦어도 |
| --- | --- | --- |
| W0 시작 | 12월 9일 저녁 | 12월 10일 02:00 |
| 갈래 A, B, C 시작 | W0 직후 | 12월 10일 04:00 |
| G1 열림(디자인 skill 설치)과 갈래 D 시작 | 12월 9일 밤 | 12월 10일 05:00 |
| 진짜 릴리스 0.1.0 전달 | 12월 10일 오전 | 12월 10일 14:00 |
| 통합 시작 | 12월 10일 13:00 | 12월 10일 14:00 |
| 최종 검수 시작 | 12월 10일 15:30 | 12월 10일 16:00 |
| 마감 |  | 12월 10일 17:00 |

'늦어도' 시각은 여유가 0인 경우입니다. 갈래 D는 9시간이 필요하므로, 디자인 skill이 12월 10일 05:00까지 설치되지 않으면 '프론트엔드는 완전하게'라는 마감 조건을 지킬 수 없습니다. 이 경우 마감을 지킬 수 있는 것은 화면 없는 동작(API 시연 명령)까지입니다.

### 시간이 모자랄 때 줄이는 순서

화면의 완성과 아래 '줄이지 않는 것'은 지키고, 깊이를 더하는 항목부터 뒤에서 앞으로 줄입니다. 줄인 항목은 최종 보고에 적습니다.

1. 시뮬레이터 격자 탐색을 줄입니다. 엔진 기본값이 provisional로 남습니다.
2. CSD를 빼고 SigLIP 2만으로 스타일 공간을 만듭니다.
3. 클리블랜드 출처를 빼고 시카고 600장으로 갑니다.
4. 모델 합의 속성을 빼고 계측 속성 12개로 갑니다.
5. 양식 개념의 Wikidata 연결을 빼고 AAT만 둡니다.
6. 일치도 리포트 화면을 '주석 없음' 상태만 구현합니다.

줄이지 않는 것은 권리 장부, 평균 금지, 평가 중 양식 이름 비노출, 가이드 검증기 여섯 개, 승인 없는 변경 금지, VLM 미실행입니다.

### 스레드 운영 제안

- 갈래마다 스레드 하나를 엽니다. 갈래 A의 스레드는 반드시 `Eye_Got_Taste` 환경에서 시작합니다.
- 스레드는 각자의 브랜치에서 작업하고, 자기 갈래의 완료 기준을 통과하면 `main`으로 가는 PR을 엽니다. W0의 PR을 가장 먼저 합칩니다. 합치기는 베르니가 결정합니다.
- 계약을 바꿔야 하는 스레드는 바꾸기 전에 다른 갈래에 알립니다. 계약 변경은 W0을 맡았던 스레드가 모아서 한 번에 반영합니다.
- 진짜 릴리스는 `/mnt/project-files/kb-release/0.1.0.tar`로 전달합니다. 다른 갈래는 그 전까지 견본 릴리스를 씁니다.
- 각 스레드는 완료 보고에 실행한 명령과 출력의 마지막 부분을 붙입니다. 통과하지 못한 기준은 숨기지 않고 수치와 함께 적습니다.

## 14. 마감 검수표

최종 검수는 아래 표를 위에서부터 실행하고, 각 줄의 결과를 그대로 보고합니다. '통과'는 명령이 0으로 끝나거나 수치가 기준을 만족했다는 뜻입니다.

| 번호 | 확인하는 것 | 명령 또는 측정 | 기준 |
| --- | --- | --- | --- |
| 1 | 코드 검사 | `uv run ruff check . && uv run pyright && uv run pytest -q` | 통과 |
| 2 | 릴리스 무결성 | `uv run python -m eval.checks all` (릴리스 0.1.0) | 통과 |
| 3 | 권리 | 장부 행 수와 라이선스 | 800행 이상, 전부 CC0 |
| 4 | 스타일 공간 | `manifest.json`의 `metrics` | 갈래 분류 정확도 기회 수준 + 10%p 이하, 양식 이웃 순도 90% 이상 유지 |
| 5 | 복수 취향 보존 | `tests/engine`의 복수 취향 검사 | 두 영역 F1 0.8 이상, 섞인 군집 없음 |
| 6 | 선택 규칙의 효과 | 시뮬레이터 리포트 | 무작위보다 평가 수 20% 이상 적음, 섞임 5% 이하 |
| 7 | 재현 | 같은 응답으로 다시 계산 | 스냅숏과 가이드의 해시 동일 |
| 8 | API 전체 흐름 | `uv run python -m api.demo` (릴리스 0.1.0) | 끝까지 수행 |
| 9 | 가이드 검증기 | 가상 프로필 50개 | V1~V6 통과율 100%, 토큰 차이 중앙값 40% 이상 |
| 10 | 평가 중 양식 이름 비노출 | `uv run python -m eval.checks leak`와 종단 검사 | 0건 |
| 11 | 화면 전체 경로 | `pnpm -C web exec playwright test` | 두 종단 검사 통과 (견본과 0.1.0) |
| 12 | 접근성 | axe 검사 | 화면 9종에서 serious, critical 0건 |
| 13 | 평가 화면 중립 | S03 이미지 주변의 계산된 색 | 채도 0.02 이하 |
| 14 | 반응형 | 폭 360px, 1440px 스크린샷 | 가로 넘침 없음 |
| 15 | VLM 미실행 | `vlm_calls` 행 수와 격리 검사 | 0행, `eval.checks isolation` 통과 |
| 16 | 문서 | `README.md`만 보고 새 컨테이너에서 실행 | 적힌 명령으로 서비스가 뜸 |

측정하지 않은 항목은 통과로 적지 않고 '측정하지 않음'과 이유를 적습니다. 구축 계획 4장의 기준 가운데 사람 주석, 왕복 검증, 실제 사용자가 필요한 항목은 마감 범위가 아니며 그렇게 보고합니다.

## 15. 베르니에게 필요한 것

| 무엇 | 언제까지 | 없으면 |
| --- | --- | --- |
| 프론트엔드 디자인 skill 설치와 설치했다는 알림 | 권장 12월 9일 밤, 늦어도 12월 10일 05:00 KST | 화면 작업을 시작하지 못해 '프론트엔드는 완전하게' 조건을 지킬 수 없음 |
| 구현 스레드를 열 때 모델(Opus 5.5 등)과 환경 지정. 데이터 갈래는 `Eye_Got_Taste` 환경 | 구현을 시작할 때 | 기본 환경에서는 수집과 모델 내려받기가 막힘 |
| 관리자로 쓸 이메일 | 통합 전 | 관리자 화면을 실제 계정으로 확인하지 못함. 그 전에는 시험용 계정으로 확인 |
| VLM 실행 허가 | 마감과 무관 | 모델 합의 속성이 두 모델로만 판정됨. 예상 비용 보고를 받은 뒤 결정하면 됨 |
| `main`으로 합치기 결정 | 각 갈래의 PR이 열렸을 때 | 통합이 브랜치 위에서만 이루어짐 |

이 문서가 정하지 않고 남겨 둔 것은 두 가지입니다. 서비스를 어디에 올릴지(호스팅)는 정해지지 않았고, 1차는 개발 컨테이너에서 실행하는 것까지입니다. 적용 지식의 사상값은 초안이며 실물 계측으로 바꾸는 일은 마감 뒤입니다.

## 출처

- [Art Institute of Chicago API 문서](https://api.artic.edu/docs/): 검색 경로, 필드 이름, 이미지 주소 형식. 2026-12-09 확인
- [Cleveland Museum of Art Open Access API](https://openaccess-api.clevelandart.org): 질의 매개변수, `share_license_status`, 이미지 필드. 2026-12-09 확인
- [Design Tokens Format Module 2025.10](https://www.w3.org/community/reports/design-tokens/CG-FINAL-format-20251028/): 토큰 파일 형식, 이름 규칙, 치수와 합성 토큰
- [Design Tokens Color Module 2025.10](https://www.w3.org/community/reports/design-tokens/CG-FINAL-color-20251028/): 색 값의 `colorSpace`, `components`, `hex`
- [SigLIP 2 Transformers 문서](https://huggingface.co/docs/transformers/model_doc/siglip2): 모델 불러오기, 문장 소문자와 길이 64 규칙
- [CSD ViT-L 모델 카드](https://huggingface.co/tomg-group-umd/CSD-ViT-L): 라이선스 CC BY 4.0, 불러오는 방법
- [When Style Similarity Scores Fail (arXiv 2605.09030)](https://arxiv.org/pdf/2605.09030): CSD 코사인의 한계와 이웃 평균 보정
- 패키지 버전: npm과 PyPI 레지스트리에서 2026-12-09 조회
