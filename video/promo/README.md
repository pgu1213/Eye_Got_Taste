# 홍보 영상 (30초, 1920x1080)

## 구성
* `remotion/`: Remotion 버전. `npm i` 후 `npx remotion render src/index.ts Promo out/promo.mp4`
* `audio/`: 효과음 스크립트. `sfx2.py`(타자, 클릭, 형광펜)와 `sfx_base.py`(눈꺼풀, 눈 뜨는 소리)를 만든 뒤 `mix.sh`로 배경음악과 합침
* 최종 배경음악은 `claude/project-thread-n3m2vd` 브랜치의 `video/audio/bgm_calm_01.wav` (ACE-Step 1.5, 100 BPM)
* 효과음: 클릭 sfx_click_04, 종이 스침 sfx_swish_01 (같은 브랜치 `video/audio/sfx/`), 형광펜은 `audio/samples/marker_soft.wav`
* Remotion은 `public/audio/final_mix.wav`(배경음악 + 효과음, -14 LUFS, `audio/align_mix.py`로 생성)를 넣어야 소리가 함께 렌더됨
* 렌더 예: `npx remotion render src/index.ts Promo out/final.mp4 --codec=h264 --crf=16`

## 참고
* 타자 소리는 Mechvibes 프로젝트의 Cherry MX Red 실제 녹음 (MIT, `audio/samples/LICENSE`)
* 클릭, 형광펜, 종이 스치는 소리는 로컬 Stable Audio 3 medium으로 생성
* 이미지는 KB의 CC0 작품, 웹 화면은 USWDS(공개 디자인 시스템)
* 요청서 장면의 문구는 실제 엔진 출력이 아닌 예시
* 다른 분야 장면의 'ONGYEOL'은 가상의 공방
