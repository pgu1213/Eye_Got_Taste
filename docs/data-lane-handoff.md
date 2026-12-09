# 데이터 갈래(W2~W4) 인수인계

> 2026-12-09 갱신: 아래 표의 파일은 모두 브랜치 `claude/project-thread-4iyfg5`에 만들어 두었습니다. 실행 순서는 `docs/data-lane-run.md`를 따릅니다.

2026-12-09 · 구현 스레드가 작성 · 데이터 갈래 스레드는 `Eye_Got_Taste` 환경에서 시작해야 합니다(미술관 API, Hugging Face, Getty, Wikidata 허용).

## 이미 있는 것 (브랜치 `claude/project-thread-ac4qw4`)

- 릴리스 만들기 전체: `pipeline/release.py`의 `build_release(ReleaseInputs, out_dir)`. 백분위, 모델 합의, 양식 개념 상태, 관계(TYPICALLY_HAS, CONTRASTS_WITH, MAY_EVOKE, REALIZED_BY), 스타일 공간, 속성 방향, 비교 쌍, 이유 선택지, 첫 묶음, WebP 이미지, manifest와 지표까지 만들고 `eval.checks release`를 돌립니다.
- 계측 12개: `pipeline/measure.py` (`measure_image`가 값과 대표색 팔레트를 돌려줌). 단위 검사 `tests/pipeline/test_measure.py`.
- 스타일 공간: `pipeline/style_space.py` (`combine`, `build_style_space`). 분야 방향 제거, PCA 48, CSLS, 허브 지표.
- 지식 베이스 원본: `kb/` (속성 17, 감상 4, 분야 5, 웹 규칙, 글꼴). `python -m pipeline kb-lint`.
- 견본: `python -m pipeline fixture`가 같은 경로로 합성 이미지 120장 릴리스를 만듭니다. `pipeline/fixture.py`가 `ReleaseInputs`를 채우는 예시입니다.

## 데이터 갈래가 만들 것

| 파일 | 하는 일 |
| --- | --- |
| `pipeline/sources/aic.py`, `cleveland.py`, `strata.yaml` | 명세 W2의 질의와 조건. 유형 값은 API에서 실제 목록을 받아 채움 |
| `pipeline/ledger.py`, `dedup.py` | `data/manifests/ledger.jsonl` 권리 장부, pHash 해밍 거리 6 이하 중복 제거, 갈래·작가·세기 상한 |
| `pipeline/embed.py` | CSD ViT-L, SigLIP 2, CLIP ViT-B/16 이미지 벡터. 캐시 키는 파일 sha256과 모델 이름 (`data/cache/`) |
| `pipeline/styles.py` | 기관 양식 용어 빈도 → AAT 정확 일치 → `kb/concepts/styles/*.yaml` (`id`, `kind: style`, `label`, `definition`, `aat_id`, `wikidata_id`, `sources`, `term`). `term`은 기관 기록의 원문 용어 |
| `pipeline/release_inputs.py` | 장부, 수집 목록, 캐시에서 `ReleaseInputs`를 만들고 `rebuild_release(args, out_dir)`를 구현 (재현 검사가 부름) |
| `pipeline/__main__.py`에 명령 추가 | `collect --target 1000`, `verify-rights --sample 30`, `styles`, `embed`, `release --version 0.1.0` |

## ReleaseInputs 채우는 법

- `references`: 참조 레코드(명세 4장의 참조 필드에서 `row`, `concepts` 제외). `institution_terms.style`에 기관의 양식 용어 원문.
- `images`: 참조 식별자 → 원본 이미지 경로(`Path`).
- `measured`: `measure_image(...).values`를 `MEASURED_ATTRIBUTES` 순서로 쌓은 N×12. `palettes`: `measure_image(...).palette` N×8×4.
- `embedding_blocks`: `[(csd, 1.0), (siglip2, 0.5)]`. CSD가 30분 넘게 막히면 `[(siglip2, 1.0)]`과 `style_space_name="siglip2-only"`.
- `agreement`: A 등급 속성과 감상 개념마다 `(siglip2 백분위, clip 백분위)`. 점수는 `평균 유사도(high 문장 3개) − 평균 유사도(low 문장 3개)`, 백분위는 `pipeline.attributes.percentile_column`.
- `style_concepts`: `kb/concepts/styles/*.yaml`을 읽은 목록(`term` 필수).
- `ledger_rows`: 장부의 행. `models`: `{name, weights_sha256}`. `build`: `{"command": "release", "args": {...}}`.

## 넘겨줄 것

1. `uv run python -m pipeline release --version 0.1.0`과 `uv run python -m eval.checks release data/release/0.1.0`이 통과한 폴더를 묶어 `/mnt/project-files/kb-release/0.1.0.tar`로 복사합니다.
2. `data/manifests/`(장부와 수집 목록)와 `kb/concepts/styles/`를 커밋합니다.
3. 명세 W2~W4 완료 기준의 수치(`manifest.json`의 `metrics`)를 보고에 붙입니다.
