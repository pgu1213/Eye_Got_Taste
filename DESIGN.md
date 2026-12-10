---
name: eye got taste.
description: 현대적인 개인 디자인 도감. 디자인은 진지하게, 브랜드는 유쾌하게.
colors:
  paper: "#ebe9e3"
  off-white: "#f7f6f2"
  white: "#ffffff"
  ink: "#252521"
  ink-soft: "#3a3a35"
  muted: "#77776f"
  muted-text: "#62625b"
  marker: "#d5e34d"
  danger: "#9a3324"
  ok: "#2f6b3a"
  neutral-bg: "#f4f4f4"
  neutral-surface: "#ffffff"
  neutral-ink: "#1e1e1e"
  neutral-muted: "#5c5c5c"
  neutral-rule: "#d9d9d9"
  neutral-rule-strong: "#7a7a7a"
typography:
  display-latin:
    fontFamily: "Manrope Variable, Pretendard Variable, sans-serif"
    fontWeight: 800
    letterSpacing: "-0.03em"
  heading:
    fontFamily: "Pretendard Variable, sans-serif"
    fontWeight: 700
    lineHeight: 1.25
    letterSpacing: "-0.02em"
  h1:
    fontFamily: "Pretendard Variable, sans-serif"
    fontSize: "clamp(2rem, 1.4rem + 2.6vw, 3.25rem)"
    fontWeight: 700
    lineHeight: 1.15
    letterSpacing: "-0.03em"
  body:
    fontFamily: "Pretendard Variable, sans-serif"
    fontSize: "1rem"
    fontWeight: 400
    lineHeight: 1.65
  index:
    fontFamily: "IBM Plex Mono, Pretendard Variable, monospace"
    fontSize: "0.75rem"
    fontWeight: 500
rounded:
  none: "0px"
spacing:
  s1: "4px"
  s2: "8px"
  s3: "12px"
  s4: "16px"
  s5: "24px"
  s6: "32px"
  s7: "48px"
  s8: "64px"
  s9: "96px"
  s10: "128px"
components:
  button-primary:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.off-white}"
    rounded: "{rounded.none}"
    height: "48px"
    padding: "0 24px"
  button-ghost:
    backgroundColor: "transparent"
    textColor: "{colors.ink}"
    rounded: "{rounded.none}"
    height: "48px"
  tag:
    textColor: "{colors.ink}"
    typography: "{typography.index}"
    rounded: "{rounded.none}"
    padding: "1px 6px"
---

<!-- 디자인 명세 (2026-12-10 갱신). 확정된 것만 규칙으로 적는다. S03, S04는 베르니 시안으로 확정. S01 첫 화면 A, S05, S07 기본 구성은 2026-12-10 베르니가 확정했다. -->

# Design System: eye got taste.

## Overview

현대적인 개인 디자인 도감이다. 디자인 매거진과 필드 가이드 같은 에디토리얼 구성, 이미지가 주인공인 지면, 충분한 여백과 분명한 정보 위계를 바탕으로 한다. 은은한 비코팅 종이 느낌을 내되 낡고 빈티지한 종이는 피한다. 그래픽 언어는 인덱스 번호, 주석, 형광펜이다. 디자인 지식과 결과물은 정확하고 전문적으로, 이름과 카피와 그래픽 요소에는 위트를 담는다.

평가 화면(S03, S04)만은 예외다. 흰색과 회색의 중립 지면만 쓰고, 브랜드 색, 질감, 캐릭터, 스타일 이름을 들이지 않는다.

**The Two Worlds Rule.** 브랜드 지면과 중립 평가 지면은 섞지 않는다. 평가 지면 안의 모든 요소는 계산된 색의 OKLCH 채도가 0.02 이하여야 한다.

## Colors

베르니가 고정한 색 체계는 Paper, Ink, Marker다(2026-12-09). 값은 위 frontmatter가 기준이다.

### Primary
- **Ink**: 주요 글자, 주 버튼의 면, 선. 거의 검정에 가까운 따뜻한 먹색.

### Secondary
- **Marker**: 형광펜. 사용자가 고른 특징, 가장 중요한 한마디처럼 의미가 있는 곳에만 긋는다. 면이나 버튼 색으로 쓰지 않는다.

### Neutral
- **Off White**: 기본 지면. 페이지 바탕처럼 넓은 면에 쓴다.
- **White**: 더 밝아야 하는 넓은 면(이미지 판, 표).
- **Paper**: 띠, 구획, 푸터처럼 지면을 나누는 곳. PRD는 넓은 면에 Paper를 깔면 탁해 보인다고 본다.
- **Muted**: 큰 글자와 선에만. 작은 글자는 **Muted Text**를 쓴다(Paper 위 5.06:1).
- **Danger**, **OK**: 오류와 완료 상태에만. 둘 다 Paper 위 4.5:1을 넘는다.
- **Neutral 계열**: 평가 화면 전용 무채색. 이 계열 밖의 색은 평가 지면에 들어가지 않는다.

**The One-or-Two Marker Rule.** Marker는 한 화면에 한두 곳만 긋는다(PRD). 목록의 모든 줄에 긋지 않는다.

## Typography

베르니가 고정한 글꼴은 Manrope, Pretendard, IBM Plex Mono다(2026-12-09). 네 서체 모두 SIL OFL이며 직접 호스팅한다.

### Hierarchy
- **영문 제목, 워드마크**: Manrope ExtraBold(800). `eye got taste.`는 소문자와 마침표를 지킨다.
- **한글 제목**: Pretendard Bold(700), 자간을 조금 좁힌다.
- **본문**: Pretendard Regular(400), 16px, 행간 1.65, 한 줄 68자 안팎.
- **인덱스, 주석, 식별자, 등급 표시**: IBM Plex Mono 400과 500. 글자 크기 12px 안팎. 한글이 섞이면 Pretendard로 대신 그린다.

**The Mono-Is-Annotation Rule.** Mono는 번호, 식별자, 주석, 값에만 쓴다. 본문이나 제목을 Mono로 쓰지 않는다.

## Layout

- 페이지 최대 폭 1280px, 좌우 여백은 화면 폭에 따라 20~48px.
- 간격은 4px 단위 눈금(위 spacing)을 쓴다. 제목 위 간격이 아래 간격보다 넓다.
- 폭 360px부터 1440px까지 가로 넘침이 없어야 한다.
- 화면 구성(2026-12-10 베르니 확정): S01 첫 화면은 떠다니는 이미지 타일과 '세 장 골라 보기'(A안). S05 취향 도감은 묶음마다 이미지 네 장과 특징 표를 나란히 두는 도판. S07 가이드는 한 장으로 이어지는 긴 문서. 비교용 대안은 모두 지웠다.

## Elevation & Depth

그림자를 쓰지 않는다. 깊이는 머리카락 같은 가는 선(Ink 16%, 32%)과 지면 색의 차이로만 만든다.

## Shapes

**The Square Rule.** 모든 조작 요소, 이미지 판, 표시는 직각이다. 둥근 모서리는 쓰지 않는다(베르니 고정). 과도한 카드형 UI도 피한다(PRD).

**예외: 평가 구역(S03 평가, S04 비교).** 베르니 시안(2026-12-09)을 따른다. 이유 칩과 이전·다음, 비교의 나머지 답 버튼은 완전히 둥근 알약 모양, 5단계 척도 버튼은 4px 둥글기. 브랜드 구역과 평가 구역을 모양으로도 나누는 효과가 있다. 평가 구역 밖에서는 계속 직각이다.

## Components

### Buttons
- 주 버튼: Ink 면에 Off White 글자, 높이 48px, 직각. 누르면 0.97배로 줄어든다.
- 보조 버튼: 투명 면에 Ink 테두리.
- 조용한 버튼: 테두리 없는 밑줄 글자.
- 위험 버튼: Danger 면.

### Chips (근거 등급과 상태 표시)
- Mono 12px, 직각 테두리. 등급은 색이 아니라 테두리 모양으로 구분한다. 계측은 실선, 기관 기록은 이중선, AI 추정은 점선.

### Inputs / Fields
- 높이 48px, 직각, 가는 테두리. 오류 문구는 입력칸 아래에 Danger로.

### Navigation
- 위쪽 띠에 워드마크와 '이용 안내', '내 취향', '로그인'.
- 평가 화면은 중립 머리띠: 왼쪽 워드마크, 오른쪽에 화면이 정한 것(평가: '목적 · 웹·앱 디자인'과 '지금까지 결과 보기', 비교: 'n / 약 30장'). 폭 560px 이하에서는 목적 표시를 숨긴다.

### Wordmark eye (로고의 눈)
- 'eye got taste.'의 got의 o 자리를 눈으로 그린다. 테두리는 글자색, 흰자는 Marker, 눈동자는 Ink. 화면 읽기 프로그램에는 o로 읽힌다.
- 눈동자는 포인터와 키보드 포커스를 따라가고, 시작 버튼 위에서는 커지며(1.32배), 사용자가 무엇을 고르면 한 번 깜빡인다. 스스로 움직이지는 않는다.
- 평가 구역에서는 Marker를 빼고 움직이지 않는 눈으로만 쓴다(판단에 끼어들지 않게).

### Evaluation (S03 평가, S04 비교)
- S03: 진행 줄(n / 약 30장, 언제든 그만둘 수 있어요) → 큰 이미지(원본 비율, 흰 판, 왼쪽 아래 출처, 오른쪽 아래 신고) → 5단계(매우 싫어요~정말 좋아요)와 점선 건너뛰기 한 줄(좁은 화면은 3칸 두 줄) → 가는 선 → 이유 칩(선택하면 Ink 면과 체크, 점선 '+ 직접 쓰기') → 왼쪽 '이전 이미지 수정', 오른쪽 '다음'.
- 첫 평가 전에는 이미지 위에 '30장쯤 보면 첫 결과가 나와요' 안내를 한 번 띄운다. 시작 버튼 안에는 시간·장수 안내를 넣지 않는다.
- S04: 질문 한 줄, 두 이미지를 같은 크기로 나란히(좁은 화면은 위아래). 이미지 판 자체를 눌러 고르고, 따로 '이쪽이 좋아요' 같은 글자 버튼은 두지 않는다(베르니, 2026-12-10). 마우스를 올리면 판에 2px Ink 테두리가 생기고 이미지가 1.02배로 살짝 다가온다. 누르면 0.99배로 눌리고, 다음 쌍을 받는 동안 고르지 않은 쪽은 옅어진다. 각 이미지 아래에는 '출처 보기'만, 가운데에 '둘 다 좋아요', '둘 다 별로예요', 점선 '잘 모르겠어요'. 이 세 버튼은 화면 폭에 따라 글자 14px에서 17px까지 높이, 여백과 같은 비율로 커진다. 무엇을 비교하는지는 보여 주지 않는다.
- CC BY, MIT, Apache처럼 저작자 표시가 필요한 이미지는 출처 옆에 '작가 · 라이선스'를 붙인다. 원본 코드를 우리가 그린 웹·앱 화면은 끝에 '다시 그림'을 더한다. 저작자 표시는 자르지 않는다: 좁은 화면에서는 줄을 바꾼다.

### Marker highlight (서명 요소)
- 글자 아래 절반 높이로 긋는 형광펜. 처음 나타날 때 왼쪽에서 오른쪽으로 그어지는 움직임이 있다. 움직임을 줄이는 설정에서는 바로 나타난다.

## Motion

움직임은 이유가 있을 때만 쓴다. 자주 보는 것일수록 짧게 하거나 없앤다. 이징과 시간은 목적마다 다르다.

- 입력 반응(버튼, 척도, 이유 칩, 비교 판 누름): 120ms, ease-out, 0.97배로 눌림. 포인터로 누를 때만 생기고 키보드 입력에는 움직임이 없다.
- 상태 바뀜(척도 선택, 이유 칩 켜기, 탭 전환): 즉시 바뀐다. 평가는 30~80번 반복하므로 색 전환을 두지 않는다.
- 내용 나타남(이미지 불러오기): 투명도만 바뀐다. 평가 화면 160ms, 그 밖 220ms. 불러올 때 튀는 것을 가리는 용도다.
- 알림(토스트): 220ms ease-out, 8px 아래에서 올라오며 나타난다.
- 펼침(접는 목록의 화살표): 220ms ease-out으로 돈다.
- 진행 막대: 너비가 220ms ease-out으로 늘어난다.
- 서명 동작(Marker 긋기): 520ms ease-out, 화면에 처음 나타날 때 한두 곳만. 여럿이면 70ms 간격으로 이어 긋는다. 평가 화면(중립 구역)에는 없다.
- 로고의 눈: 눈동자 이동 200ms ease-out, 깜빡임 260ms. 첫 화면이 열릴 때 한 번, 그 뒤에는 사용자의 행동(고르기)에만 깜빡인다.
- 첫 화면 떠 있는 이미지: 700ms ease-out으로 차례로 떠오르고(60ms 간격), 포인터를 따라 깊이만큼 조금 밀린다(600ms). 이미지와 크기, 자리는 새로고침마다 새로 뽑는다.
- 평가 첫 안내: 260ms 투명도만.
- 로딩 막대: 1.1초 반복, ease-in-out.
- 움직임 줄이기 설정: 위치와 크기 움직임, Marker 긋기, 눈동자 이동과 깜빡임을 없애고 투명도와 색 변화는 남긴다. 로딩은 제자리에서 옅어졌다 진해진다. 이 규칙은 `motion.css`에 모아 가장 마지막에 읽는다.
- 터치: 마우스를 올렸을 때의 효과는 `(hover: hover) and (pointer: fine)`에서만 쓴다.

## Do's and Don'ts

### Do:
- 이미지를 크게, 원본 비율대로 보여준다.
- 모든 이미지에 출처를 붙인다.
- 선택 상태는 색과 함께 체크나 채움 같은 모양으로도 보인다.
- 강도는 '강함·보통·약함'으로만 쓴다.

### Don't:
- 둥근 모서리(평가 구역 예외 말고), 그림자, 그라데이션, 유리 질감을 쓰지 않는다.
- 평가 화면에 브랜드 색이나 스타일 이름을 들이지 않는다.
- Marker를 한 화면에 세 곳 넘게 긋지 않는다.
- 확률처럼 정밀해 보이는 숫자로 취향을 표시하지 않는다.
