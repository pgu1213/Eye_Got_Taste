# 홍보 영상 (30초, 1920x1080)

## 구성
* `remotion/`: Remotion 버전. `npm i` 후 `npx remotion render src/index.ts Promo out/promo.mp4`
* `html/`: HTML 장면 + Playwright 프레임 캡처 버전 (`scene.html`의 `render(t)`)
* `audio/`: 효과음 합성 스크립트. 배경음악은 `claude/project-thread-n3m2vd` 브랜치의 `video/audio/bgm_01.wav`
* Remotion은 `public/audio/mix_01.wav`(배경음악 + 효과음, -14 LUFS)를 넣어야 소리가 함께 렌더됨

## 참고
* 이미지는 KB의 CC0 작품, 웹 화면은 USWDS(공개 디자인 시스템)
* 요청서 장면의 문구는 실제 엔진 출력이 아닌 예시
* 다른 분야 장면의 'ONGYEOL'은 가상의 공방
