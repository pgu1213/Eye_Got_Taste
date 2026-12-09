# 데이터 갈래 실행 절차 (W2~W4)

2026-12-09 · 코드는 브랜치 `claude/project-thread-4iyfg5`에 있음 · 결과물 마감 2026-12-10 14:00 KST

2026-12-09 실제 API로 끝까지 실행함(브랜치 `claude/project-thread-u1b8jq`). 그때 고친 것: 시카고 검색 창 1,000건 상한과 고정 씨앗 섞기, Getty 새 구조 질의, 거절된 이미지 저장, CSD 체크포인트 읽기, CLIP main 가중치 고정. 결과물은 `/mnt/project-files/kb-release/0.1.0.tar`.

이 문서는 수집과 임베딩을 실제로 돌릴 스레드가 위에서부터 그대로 따라 하는 순서입니다. 코드는 네트워크가 막힌 기본 환경에서 가짜 미술관(`tests/pipeline/fake_sources.py`)으로 수집부터 릴리스 재현 검사까지 끝까지 돌려 보았고, 실제 API 응답으로 돌린 적은 아직 없습니다.

## 0. 시작 전 확인

- 세션이 클라우드 환경 `Eye_Got_Taste`에서 시작됐는지 확인합니다. 아래가 모두 200이어야 합니다.

```bash
for u in https://api.artic.edu/api/v1/artworks?limit=1 \
         "https://openaccess-api.clevelandart.org/api/artworks/?limit=1" \
         https://huggingface.co/api/models/google/siglip2-base-patch16-224 \
         "https://query.wikidata.org/sparql?query=ASK%7B%7D&format=json"; do
  curl -s -o /dev/null -w "%{http_code} $u\n" --max-time 20 "$u"; done
# Getty는 2026년에 Linked Art 구조로 바뀌어 예전 sparql.json은 404. 새 주소는 폼 POST만 받는다
curl -s -o /dev/null -w "%{http_code} getty\n" --max-time 20 -X POST https://vocab.getty.edu/sparql \
  -H "Accept: application/sparql-results+json" --data-urlencode "query=ASK{}"
```

- Hugging Face 모델 파일은 `us.aws.cdn.hf.co`로 넘겨 주므로 환경 허용 목록에 이 호스트가 있어야 합니다(2026-12-09 추가).

- 브랜치를 받고 의존성을 설치합니다. `torch`는 PyPI 휠로 받아지며 `.venv`가 약 6GB가 됩니다.

```bash
git fetch origin claude/project-thread-4iyfg5 && git checkout claude/project-thread-4iyfg5
uv sync --extra embed
uv run pytest -q tests/pipeline        # 30초 안팎
```

## 1. 유형 목록 받고 갈래 표 고치기 (약 3분)

```bash
uv run python -m pipeline source-types
```

`data/manifests/source_types.json`에 시카고 유형(공개 도메인이면서 이미지가 있는 수)과 클리블랜드 유형(CC0이면서 이미지가 있는 수)이 저장됩니다. `pipeline/sources/strata.yaml`의 값은 초안이므로 이 목록을 보고 고칩니다.

- 값은 반드시 목록에 있는 문자열을 그대로 씁니다. 추측으로 적지 않습니다. `collect`는 목록에 없는 값이 하나라도 있거나 결과가 0건인 선택자가 있으면 멈춥니다.
- 갈래 여덟 개: painting, print, drawing, textile, design(디자인과 장식 미술), architecture(건축 도면), photograph, poster_book(포스터와 책).
- 시카고 포스터는 유형이 Print이고 분류 용어가 poster인 경우가 많습니다. `classification_any`, `classification_none`으로 나눕니다.
- 다 고치면 `status: checked`로 바꾸고 커밋합니다.

## 2. 수집과 권리 장부 (약 20~30분)

```bash
uv run python -m pipeline collect --target 1000
```

- 시카고 검색 API는 from + size가 1,000을 넘으면 403이므로 앞 1,000건 안에서 고르되, 인기 가중을 끄고 고정 씨앗으로 섞은 순서를 씁니다.
- 요청은 호스트마다 초당 1회 이하이고, 식별 헤더는 `EyeGotTaste/0.1 (research prototype)`뿐입니다.
- 끝에 `W2 완료 기준 1, 3: 통과`가 나와야 합니다(장부 800행 이상, 모두 CC0, 상한 위반 0, 중복 쌍 0). 경과는 `data/manifests/collect_report.json`.
- 800행에 못 미치면 `--pages 6`이나 `--pages 8`로 다시 돌립니다. 이미 받은 응답과 이미지는 다시 받지 않습니다.
- 시카고 이미지가 대량으로 403이면 `download_failures`를 그대로 보고합니다.

재현 검사(완료 기준 4)는 내려받기 없이 같은 장부가 나오는지 봅니다.

```bash
uv run python -m pipeline collect --target 1000 --offline   # "보낸 요청 0회"
git diff --exit-code data/manifests/                        # 차이 없음
```

## 3. 권리 재확인 (약 1분)

```bash
uv run python -m pipeline verify-rights --sample 30         # 30/30 통과
```

결과는 `data/manifests/verify_rights.json`. 여기까지 `data/manifests/`와 `strata.yaml`을 커밋합니다.

## 4. 양식 개념 (약 2분)

```bash
uv run python -m pipeline styles
uv run python -m pipeline kb-lint
```

- 시카고 `style_titles`에서 8장 이상인 용어만 후보로 올리고, Getty AAT 양식과 시대 분면(aat:300264088) 아래에서 이름이 정확히 일치하는 항목이 하나일 때만 `reviewed`입니다. 시작할 때 이 분면 식별자의 이름을 Getty에 물어 확인하고, 다르면 멈춥니다.
- 결과는 `kb/concepts/styles/*.yaml`. `held`인 것은 `held_reason`(aat_no_match, aat_ambiguous, aat_label_not_verified)이 붙습니다. 커밋합니다.

## 5. 계측과 임베딩 (약 30~45분, 모델 내려받기 포함)

```bash
uv run python -m pipeline embed
```

- 계측 12개, CSD ViT-L, SigLIP 2 base, CLIP ViT-B/16을 차례로 돌립니다. 캐시 열쇠는 파일 sha256과 모델 이름이라 중간에 끊겨도 이어집니다.
- 모델마다 `flip_check`(좌우 반전본과의 코사인 > 다른 그림과의 코사인)가 `ok: true`인지 봅니다. CSD가 거짓이면 가중치가 잘못 실린 것입니다.
- CSD를 받아 돌리는 데 30분 넘게 막히면 `--models siglip2,clip`으로 진행하고 6단계에 `--style-space siglip2-only`를 붙입니다(명세 W3의 대체 경로).
- CSD 가중치 열쇠가 안 맞는다는 오류가 나면 오류에 찍힌 열쇠를 보고 `pipeline/embed.py`의 `clean_state_dict`를 고칩니다. 구조는 원 구현과 같게 `backbone.*`(OpenAI CLIP ViT-L/14 시각 인코더, proj 없음), `last_layer_style`, `last_layer_content`입니다.
- SigLIP 2 프로세서가 토크나이저 패키지를 요구하면 `uv pip install sentencepiece`로 넣고 다시 돌립니다.
- `data/manifests/models.json`(모델 리비전과 가중치 sha256)을 커밋합니다.

## 6. 릴리스 (약 3분)

```bash
uv run python -m pipeline release --version 0.1.0
uv run python -m eval.checks release data/release/0.1.0     # 재현 검사 포함 일곱 조건
```

## 7. 넘기기

```bash
mkdir -p /mnt/project-files/kb-release
tar -C data/release -cf /mnt/project-files/kb-release/0.1.0.tar 0.1.0
```

보고에는 `data/release/0.1.0/manifest.json`의 `metrics`를 붙입니다: 갈래 분류 정확도 전후와 기회 수준, 양식 이웃 순도 전후, 허브 왜도 전후, 색 속성 6개의 순열 검정 p, 속성별 R², 모델 간 순위 상관, `counts`(reviewed 양식 수, reviewed 속성 수, 쌍이 있는 속성 수). 명세 W4 완료 기준(양식 10개, 속성 14개, 쌍이 있는 속성 8개)에 못 미치는 값은 실제 수를 그대로 적습니다. 그다음 구현 스레드에 알립니다.

## 해석해서 정한 것

명세가 정하지 않은 부분은 아래처럼 정했습니다. 실제 데이터에서 문제가 되면 바꾸고 이유를 남깁니다.

- 짧은 변 600px, 가로세로 비 2.2 규칙은 기관이 알려 준 원본 크기에 적용합니다(시카고 `thumbnail.width/height`, 클리블랜드 `images.full`). 내려받는 파일은 명세대로 시카고 843px 폭, 클리블랜드 web 크기라서 가로로 긴 그림은 짧은 변이 600px보다 작을 수 있습니다. 원본 크기가 없을 때만 받은 파일 크기로 판단합니다.
- 작가 미상(Unknown, Anonymous, Unidentified로 시작)은 한 사람이 아니므로 작가 5장 상한에서 뺍니다. 연대가 없는 것은 `unknown` 세기로 묶어 35% 상한을 받습니다.
- 목표 수보다 적게 모이면 실제 수 기준으로 상한을 다시 계산해 넘친 것을 뒤에서부터 뺍니다.
- 누드 제외는 시카고 `subject_titles`와 두 출처의 제목에 nude가 들어간 것입니다. 클리블랜드는 주제 필드가 없어 제목만 봅니다.
- 한 레코드가 여러 갈래 질의에 걸리면 `strata.yaml`의 `priority` 앞쪽 갈래로 정합니다.
- 페이지 위치는 결과 수 안에서 고정 씨앗으로 고릅니다(시카고는 Elasticsearch 상한 때문에 앞 10,000건 안에서). 갈래마다 씨앗으로 섞은 뒤 갈래를 번갈아 세워 그 순서로 고릅니다.
- 양식 이름 일치는 AAT 우선 이름과 다른 이름의 영어 표기가 대소문자를 무시하고 같은 것입니다. 한국어 이름과 정의는 Wikidata에서 가져오고, 없으면 영어를 그대로 두고 `text_sources`에 `fallback_en`으로 표시합니다.
- 클리블랜드 기록에는 양식 필드가 없어 양식 개념과 EXEMPLIFIES는 시카고 기록에서만 나옵니다.
- 양식 사이의 IS_A(AAT 상위), RELATED_TO(AAT 연관), INFLUENCED_BY(Wikidata P737)는 양쪽이 모두 양식 목록에 있을 때만 만듭니다.

## 0.2.0: 1950년 이후 현대 이미지 추가

2026-12-09 · 브랜치 `claude/project-thread-op1bd9` · 0.1.0의 미술관 1,000장은 그대로 두고 Wikimedia Commons에서 현대 이미지를 더한다.

### 출처와 권리

- Commons만 씁니다. 허용 라이선스는 CC0, PD, CC BY, CC BY-SA이고 규칙은 `pipeline/licenses.py`에 있습니다. CC BY와 BY-SA는 화면에 출처 표시가 필요해서 장부와 릴리스 `references`의 `rights`에 `author`, `attribution`, `license_url`을 함께 넣습니다.
- Unsplash는 넣지 않습니다. Unsplash 약관이 사진을 기계 학습과 AI 데이터셋에 쓰는 것을 막고 있어서 `ai_analyzable=false`가 되고, 릴리스는 이 값이 참인 것만 받습니다. 정책은 `licenses.rights_for`에 남겨 두었습니다.
- 미술관 기록은 지금처럼 CC0만 받습니다(`eval/checks/integrity.py`).

### 무엇을 어디서 고르는가

- 선택자 목록은 `pipeline/sources/modern.yaml`입니다. 갈래 8개마다 Wikidata 질의(건축가가 있는 건물, 실내, 제품 디자인, 서체, 포스터, 회화, 벽화, 사진, 소묘, 판화)와 Commons 분류나 검색(공개 소프트웨어 화면, 공개 게임과 애니메이션, 우표, 리놀륨 판화, 직물, 패션쇼, 추천 사진 등)을 섞었습니다.
- 연대는 1950~2026년만 받습니다. Wikidata는 작품의 시작 연도, Commons는 선택자에 적힌 기준(`date_basis`: 촬영일, 제목의 연도 등)을 씁니다. 연대를 모르거나 1950년 전이면 뺍니다.
- 선택자마다 고정 씨앗으로 섞은 순서대로 고르고, 한 Wikidata 항목에서 한 장, 선택자 안에서 작가당 2장(선택자에 따라 1장)까지만 받습니다. 전체 상한(갈래 20%, 작가 5장, 세기 35%)은 0.1.0과 같습니다.

### 실행 순서

```bash
# Wikimedia는 연락처가 있는 User-Agent에 훨씬 넉넉한 한도를 준다. 연락처는 실행할 때만 넘기고 커밋하지 않는다
export EGT_UA_CONTACT=<연락처 주소>
uv run python -m pipeline restore-images          # 0.1.0 이미지가 없을 때만. sha256까지 확인
uv run python -m pipeline collect-modern          # 429로 미룬 이미지가 있으면 10분 뒤 다시 실행
uv run python -m pipeline review-sheets           # 아직 안 본 현대 이미지를 갈래별 묶음 그림으로
# data/review/*.jpg를 보고 pipeline/sources/modern_review.yaml의 excluded(이유와 함께)나 approved에 적는다
# 다시 collect-modern을 돌리면 뺀 자리를 같은 선택자의 다음 후보로 채운다. 새 후보가 없을 때까지 되풀이
uv run python -m pipeline collect-modern --offline  # 캐시만으로 같은 결과가 나오는지 확인
uv run python -m pipeline embed
uv run python -m pipeline styles
uv run python -m pipeline release --version 0.2.0
uv run python -m eval.checks release data/release/0.2.0
uv run python -m pipeline verify-rights --sources commons --sample 30
tar -C data/release -cf /mnt/project-files/kb-release/0.2.0.tar 0.2.0
```

### 요청 한도

- Commons API는 같은 나가는 IP를 여러 세션이 함께 써서 1분에 4~5번 정도만 받아 줍니다. 호스트마다 5초 간격을 두고, 429가 오면 `Retry-After`만큼 기다립니다. 파일 정보는 50개씩 묶어 묻습니다.
- 썸네일은 `thumb.wikimedia.org`의 표준 폭 960px로 받습니다. 아직 만들어지지 않은 썸네일은 429와 `Retry-After: 600`이 오는데, 이때는 기다리지 않고 "대기"로 표시한 뒤 다음 실행에서 이어 받습니다. 대기가 남아 있으면 그 선택자는 새 후보를 받지 않고 자리만 비워 둡니다.
- 응답은 `data/raw/`에 남겨 두어 두 번째 실행부터는 바뀐 부분만 요청합니다.

### 검수 기준

작품이 잘 보일 것, 연대가 믿을 만할 것(스캔 날짜나 촬영 날짜가 작품 연대로 잡힌 것은 뺌), 폭력과 누드와 정치 인물 사진은 뺌, 전시장에서 찍은 현대 작품처럼 원작 저작권이 의심스러우면 뺌, 같은 양식이나 같은 작가가 겹치면 덜어 냄. 판단 이유는 `modern_review.yaml`에 한 줄씩 남아 있습니다.

## 0.3.0: 양식 기준 보강

2026-12-10 · 브랜치 `claude/project-thread-op1bd9` · 0.2.0까지 reviewed 양식이 3개(모두 문화권 이름)여서 명세 W4 목표 10개에 못 미쳤다. 0.1.0 표본이 기관 유형으로 층화되어 양식 용어가 고르게 붙지 않았기 때문이다.

### 무엇을 했나

- 시카고 미술관 검색의 집계(aggregations)로 공개 도메인이면서 이미지가 있는 작품의 양식 용어별 수를 보고, AAT 양식과 시대 분면에 정확히 하나로 맞는 화풍과 운동 14개를 골랐다(`pipeline/sources/styles_target.yaml`). 시대 이름(19th century)과 문화권 이름은 넣지 않았다.
- `collect-styles`가 양식마다 그 용어로 직접 찾아, 수집 목록 전체에서 그 용어를 가진 참조가 12장이 되도록 채운다. 기존 행을 먼저 넣은 선택기로 작가 5장, 갈래 20%, 세기 35%, pHash 중복을 전체 기준으로 지킨다. 한 양식 안에서는 제작자당 2장, 제목의 공통 말로 묶은 연작은 한 점만 받는다.
- 기관이 같은 양식을 다른 표기로 적은 경우(Aesthetic Movement와 Aestheticism, Japanism과 japonism) `styles`가 같은 AAT 항목으로 맞는 용어를 한 개념으로 묶는다. 대표 용어는 참조가 많은 쪽이고 나머지는 `aliases`, 릴리스 개념에는 `institution_aliases`로 남는다.
- 자포니즘(Japanism)은 대상에서 뺐다. 시카고 기록에서 이 용어가 일본 판화 자체에 붙어 있어 AAT Japonisme(일본 영향을 받은 서양 미술)와 뜻이 다르다. 다른 양식을 채우며 들어온 서양 도자기들로 11장이 되어 reviewed로 남았고, 그중 7장은 실제 자포니즘 작품이다.

### 실행 순서

```bash
uv run python -m pipeline collect-styles            # collect, collect-modern 다음에 실행. 양식 행은 institution.lane이 style
uv run python -m pipeline review-sheets --lane style  # 양식별 묶음 그림. styles_review.yaml에 제외(이유)와 통과를 적고 다시 collect-styles
uv run python -m pipeline collect-styles --offline  # 캐시만으로 같은 결과
uv run python -m pipeline embed
uv run python -m pipeline styles
uv run python -m pipeline release --version 0.3.0
```

collect-modern을 다시 돌리면 양식 행도 미술관 행으로 보고 그대로 둔다. 순서를 지키면 같은 결과가 나온다.

### 결과

참조 1,387장(미술관 1,000, 현대 243, 양식 보강 144). reviewed 양식 19개: 르네상스, 바로크, 로코코, 시누아즈리, 신고전주의, 바르비종파, 인상주의, 후기 인상주의, 유미주의, 미술공예운동, 고딕 복고, 아르누보, 픽토리얼리즘, 모더니즘, 자포니즘, 그리고 문화권 이름 4개(일본, 안데스, 콜럼버스 이전, 영국). 양식 이웃 순도는 0.31에서 0.33(갈래 방향 제거 뒤 0.28에서 0.30)으로 올랐다.

## 0.4.0: 웹과 앱 화면

2026-12-10 · 브랜치 `claude/project-thread-op1bd9` · 첫 전이 분야가 웹과 앱인데 참조 세트에 화면이 한 장도 없었다. 라이선스 조사 결론대로 실서비스 캡처 모음(Rico 등)은 쓰지 않고, 우리가 직접 그린 화면만 넣는다.

### 무엇을 했나

- 디자인 시스템 4종의 npm 패키지(USWDS CC0, GOV.UK Frontend MIT, Carbon Apache-2.0, Material Web Apache-2.0)로 가상 서비스 화면을 시스템마다 6개 짰다(`pipeline/ui_capture/pages/`). 데스크톱 1280×800과 모바일 390×844(2배), 밝은 화면과 어두운 화면을 섞었다. 로고(GOV.UK 왕관, IBM)와 전용 글꼴(GDS Transport)은 쓰지 않았고, Carbon의 IBM Plex는 CDN 대신 npm의 @fontsource(OFL)로 넣었다.
- `capture-ui`가 헤드리스 Chromium으로 file:// 밖의 요청을 모두 막은 채 찍는다. 제작자는 디자인 시스템 단위라 작가 상한 5장이 걸려, 시스템마다 비슷한 화면 하나를 검수에서 뺐다.
- WebSight v0.1(HuggingFaceM4, CC BY 4.0, 합성)은 조각마다 440MB라 전체를 받지 않는다. HTTP 범위 요청으로 씨앗이 고른 조각 8개에서 행 묶음 하나씩, HTML 열만 읽어 320행을 받았다(`pipeline/sources/websight.py`, 리비전 고정). script를 뺀 HTML을 같은 방식으로 그린다.
- WebSight 거르기: 없는 그림 파일을 부르는 페이지(깨진 그림 표시) 52, 거의 빈 화면 33, 원색 자리표시 상자가 20% 넘는 화면 28, 내용이 거의 없는 뼈대 화면 59, 외부 자원 1을 뺐다. 남은 147장을 축소 그림과 색상 분포의 k-center 순서(서로 가장 다른 것부터)로 줄 세우고, 앞쪽 38장을 눈으로 보고 18장을 빼 20장을 골랐다. 사람 작가가 없으므로 creator는 비워 작가 상한이 걸리지 않는다.
- 새 갈래 `interface`(engine/types.py STRATA). 라이선스 정책에 MIT, Apache-2.0을 더했다(표기 필수). 표기 문구 예: `Material Web (Google LLC), Apache-2.0, rendered by Eye Got Taste`, `WebSight v0.1 (HuggingFaceM4), CC BY 4.0, rendered by Eye Got Taste`.
- 화면 참조는 내려받을 원본이 없어 장부 image_url이 `render:`로 시작한다. restore-images는 이 행을 건너뛰고 실패로 알리므로, 새 컨테이너에서는 capture-ui와 collect-ui로 다시 그린다(글꼴 렌더링 차이로 sha256은 달라질 수 있다). verify-rights는 npm 레지스트리의 license 필드와 WebSight 데이터셋 카드의 라이선스를 다시 묻는다.

### 실행 순서

```bash
cd pipeline/ui_capture && npm ci && cd ../..        # 패키지 버전은 package-lock.json에 고정
uv run python -m pipeline capture-ui                # collect, collect-modern, collect-styles 다음에 실행. node build.mjs도 함께 돈다
uv run python -m pipeline collect-ui                # 화면 행만 다시 쓴다(기존 행은 그대로)
uv run python -m pipeline review-sheets --lane ui   # 시스템별, WebSight 묶음 그림. ui_review.yaml에 제외(이유)와 통과를 적고 다시 collect-ui
uv run python -m pipeline embed
uv run python -m pipeline styles
uv run python -m pipeline release --version 0.4.0
```

### 결과

참조 1,427장(미술관 1,000, 현대 243, 양식 보강 144, 화면 40). 화면 40장은 디자인 시스템 20장(시스템마다 5장, 모바일 5장, 어두운 화면 4장)과 WebSight 20장. 상한과 중복 검사 통과, reviewed 양식 19개 그대로. WebSight v0.1은 대부분 회색 상자와 작은 글씨의 단순한 페이지라 품질이 디자인 시스템 화면보다 낮다. 그래서 20장으로 묶었다.
