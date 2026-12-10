import React, {useEffect, useState} from 'react';
import {
  AbsoluteFill, Audio, Img, Sequence, continueRender, delayRender, interpolate, spring, staticFile,
  useCurrentFrame, useVideoConfig, Easing,
} from 'remotion';

/* ---------- brand tokens ---------- */
const OFF = '#f7f6f2', INK = '#252521', MT = '#62625b', MARKER = '#d5e34d';
const NG = {bg: '#f4f4f4', card: '#ffffff', ink: '#1e1e1e', sub: '#5c5c5c', line: '#d9d9d9'};
const SW = ['#ab4b45', '#ecdbc8', '#c29a7c', '#466c76', '#353030']; // sampled from group-01 images
const FPS = 30;
const S = (s: number) => Math.round(s * FPS);
const img = (n: string) => staticFile(`img/${n}`);
const clamp = {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'} as const;
const ease = (f: number, a: number, b: number, from = 0, to = 1, e = Easing.bezier(0.22, 1, 0.36, 1)) =>
  interpolate(f, [a, b], [from, to], {...clamp, easing: e});
const inout = Easing.bezier(0.65, 0, 0.35, 1);

/* calm spring: no visible bounce for UI; slight settle for objects */
const sp = (f: number, start: number, cfg: Partial<{damping: number; mass: number; stiffness: number}> = {}) =>
  spring({frame: f - start, fps: FPS, config: {damping: 200, mass: 0.9, stiffness: 120, ...cfg}});
const settle = (f: number, start: number) => sp(f, start, {damping: 18, mass: 0.7, stiffness: 140});

/* ---------- fonts ---------- */
const FONT_CSS = `
@font-face{font-family:Manrope;src:url(${staticFile('fonts/manrope.woff2')}) format("woff2");font-weight:200 800}
@font-face{font-family:Pretendard;src:url(${staticFile('fonts/pretendard.woff2')}) format("woff2");font-weight:45 920}
@font-face{font-family:Plex;src:url(${staticFile('fonts/plex400.woff2')}) format("woff2");font-weight:400}
@font-face{font-family:Plex;src:url(${staticFile('fonts/plex500.woff2')}) format("woff2");font-weight:500}
*{box-sizing:border-box}
`;
const useFonts = () => {
  const [h] = useState(() => delayRender('fonts'));
  useEffect(() => {
    const faces = [
      new FontFace('Manrope', `url(${staticFile('fonts/manrope.woff2')})`, {weight: '200 800'}),
      new FontFace('Pretendard', `url(${staticFile('fonts/pretendard.woff2')})`, {weight: '45 920'}),
      new FontFace('Plex', `url(${staticFile('fonts/plex400.woff2')})`, {weight: '400'}),
      new FontFace('Plex', `url(${staticFile('fonts/plex500.woff2')})`, {weight: '500'}),
    ];
    Promise.all(faces.map((x) => x.load().then((ff) => document.fonts.add(ff)))).then(() => continueRender(h));
  }, [h]);
};
const ko: React.CSSProperties = {fontFamily: 'Pretendard, sans-serif', letterSpacing: '-0.02em'};
const mono: React.CSSProperties = {fontFamily: 'Plex, monospace'};
const abs = (s: React.CSSProperties): React.CSSProperties => ({position: 'absolute', ...s});

/* ---------- wordmark with the eye ---------- */
const Eye: React.FC<{lid?: number; gx?: number; gy?: number; dilate?: number; neutral?: boolean}> = ({lid = 0, gx = 0.5, gy = -0.4, dilate = 1, neutral}) => (
  <span style={{position: 'relative', display: 'inline-block', width: '.56em', height: '.58em', margin: '0 .035em -.02em .045em',
    border: '.108em solid currentColor', borderRadius: '50%', background: neutral ? '#fff' : MARKER, overflow: 'hidden', verticalAlign: 'baseline'}}>
    <span style={{position: 'absolute', top: '50%', left: '50%', width: '.15em', height: '.15em', margin: '-.075em 0 0 -.075em', borderRadius: '50%',
      background: INK, transform: `translate(${gx * 0.09}em, ${gy * 0.09}em) scale(${dilate})`}} />
    <span style={{position: 'absolute', inset: -1, background: 'currentColor', transformOrigin: '50% 0', transform: `scaleY(${lid})`}} />
  </span>
);
const Wordmark: React.FC<{size: number; color?: string; eye?: React.ComponentProps<typeof Eye>; style?: React.CSSProperties}> = ({size, color = INK, eye = {}, style}) => (
  <span style={{fontFamily: 'Manrope, sans-serif', fontWeight: 800, letterSpacing: '-0.035em', lineHeight: 1, whiteSpace: 'nowrap', fontSize: size, color, ...style}}>
    eye g<Eye {...eye} />t taste.
  </span>
);
const blinkLid = (f: number, at: number, half = 4) => {
  if (f < at - half || f > at + half) return 0;
  return f < at ? interpolate(f, [at - half, at], [0, 1], {easing: inout}) : interpolate(f, [at, at + half], [1, 0], {easing: inout});
};

/* ---------- marker band ---------- */
const Mark: React.FC<{p: number; children: React.ReactNode}> = ({p, children}) => (
  <span style={{position: 'relative', display: 'inline-block', zIndex: 0}}>
    {children}
    <span style={{position: 'absolute', left: '-.06em', right: '-.06em', bottom: '.04em', height: '.46em', background: MARKER, zIndex: -1,
      transformOrigin: '0 50%', transform: `scaleX(${p})`}} />
  </span>
);

/* ---------- cursor (thin Ink arrow, square) ---------- */
const Cursor: React.FC<{x: number; y: number; press?: number; o?: number}> = ({x, y, press = 0, o = 1}) => (
  <svg width={34} height={44} viewBox="0 0 34 44" style={abs({left: x, top: y, opacity: o, transform: `scale(${1 - press * 0.12})`, transformOrigin: '4px 4px', zIndex: 40})}>
    <path d="M3 3 L3 36 L12 28 L18 41 L24 38 L18 26 L30 26 Z" fill={NG.ink} stroke="#fff" strokeWidth={2.4} strokeLinejoin="miter" />
  </svg>
);

/* ---------- request box (S1 / S6a share it: match cut) ---------- */
const BOX = {left: 360, width: 1200, top: 480, h: 120};

/* ================= S1: the vague request ================= */
const T1 = '깔끔하지만 밋밋하지 않게 만들어 주세요.';
const typeTimes = (() => { // human rhythm: seeded jitter, short pauses after commas/spaces
  let t = S(0.35); const out: number[] = []; let seed = 11;
  const r = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
  for (const ch of T1) { out.push(t); t += 1.6 + r() * 1.6 + (ch === ' ' ? 1.2 : 0); }
  return out;
})();
const S1: React.FC = () => {
  const f = useCurrentFrame();
  const n = typeTimes.filter((t) => f >= t).length;
  const sel = f >= S(2.75) && f < S(3.1); // select-all, then gone
  const gone = f >= S(3.1);
  const typing = f >= S(0.35) && f < typeTimes[typeTimes.length - 1] + 3;
  const caretOn = typing || Math.floor(f / 16) % 2 === 0;
  const q = sp(f, S(3.15));
  const lab = 1 - ease(f, S(2.7), S(3.0));
  return (
    <AbsoluteFill style={{background: OFF}}>
      <div style={abs({left: BOX.left, top: 300, ...ko, fontSize: 60, fontWeight: 700, lineHeight: 1.25, color: INK, opacity: q, transform: `translateY(${(1 - q) * 26}px)`})}>
        좋아하는 건 아는데,<br />뭐라고 설명하지?
      </div>
      <div style={abs({left: BOX.left, width: BOX.width, top: BOX.top + q * 40, height: BOX.h, border: `2px solid ${INK}`, background: '#fff', display: 'flex', alignItems: 'center', padding: '0 44px'})}>
        <span style={{...ko, fontSize: 44, fontWeight: 500, color: INK, background: sel ? '#d9d6ce' : 'transparent'}}>{gone ? '' : T1.slice(0, n)}</span>
        <span style={{display: 'inline-block', width: 3, height: 52, background: INK, marginLeft: 4, opacity: caretOn ? 1 : 0}} />
      </div>
      <div style={abs({left: BOX.left + 2, top: BOX.top + BOX.h + 20, ...ko, fontSize: 20, color: MT, opacity: lab})}>디자이너에게 보내는 요청</div>
    </AbsoluteFill>
  );
};

/* ================= S2: the eye opens ================= */
const S2: React.FC = () => {
  const f = useCurrentFrame();
  const open = 1 - ease(f, 2, 9, 0, 1, inout);
  const lid = Math.max(open, blinkLid(f, 52));
  // gaze: look at viewer → glance left → glance right (towards what comes next)
  const gx = interpolate(f, [8, 18, 30, 40], [0, -0.95, -0.95, 0.95], {...clamp, easing: inout});
  const gy = interpolate(f, [8, 18, 30, 40], [0, 0.2, 0.2, -0.3], {...clamp, easing: inout});
  const dil = 1 + 0.3 * ease(f, 40, 46) ;
  const s = 0.95 + 0.05 * sp(f, 0);
  return (
    <AbsoluteFill style={{background: OFF, alignItems: 'center', justifyContent: 'center'}}>
      <div style={{transform: `scale(${s})`}}><Wordmark size={210} eye={{lid, gx, gy, dilate: dil}} /></div>
    </AbsoluteFill>
  );
};

/* ================= S3: neutral evaluation zone ================= */
const RATE: [string, number][] = [['cleveland_141218_960.webp', 3], ['aic_234498_960.webp', 1], ['usws_landing.webp', 4], ['aic_259164_960.webp', 4], ['aic_116002_960.webp', 3], ['cleveland_95571_960.webp', 4]];
const PILLS = ['매우 싫어요', '싫어요', '그저 그래요', '좋아요', '정말 좋아요', '건너뛰기'];
const PW = [150, 104, 144, 104, 144, 122];
const PGAP = 12;
const pillX = (() => { const tot = PW.reduce((a, b) => a + b, 0) + PGAP * (PW.length - 1); let x = 640 + (1180 - tot) / 2; return PW.map((w) => { const c = x + w / 2; x += w + PGAP; return c; }); })();
const PILL_Y = 880;
const Pill: React.FC<{w?: number; on?: boolean; dash?: boolean; children: React.ReactNode; press?: number}> = ({w, on, dash, children, press = 0}) => (
  <span style={{display: 'inline-flex', alignItems: 'center', justifyContent: 'center', height: 56, width: w, padding: w ? 0 : '0 26px', borderRadius: 999,
    border: dash ? '1px dashed #9a9a9a' : `1px solid ${on ? NG.ink : NG.line}`, background: on ? NG.ink : dash ? 'transparent' : '#fff', color: on ? '#fff' : dash ? NG.sub : NG.ink,
    ...ko, fontSize: 20, fontWeight: 500, whiteSpace: 'nowrap', transform: `scale(${1 - press * 0.04})`}}>{children}</span>
);
const S3: React.FC = () => {
  const f = useCurrentFrame(); // local; global start 6.33s
  const g = f + S(6.33);
  const T0 = S(6.9), BEAT = S(0.6);
  const cmpStart = S(10.5) - S(6.33);
  const inCmp = f >= cmpStart;
  const k = Math.max(0, Math.min(RATE.length - 1, Math.floor((g - T0) / BEAT)));
  const local = g - T0 - k * BEAT;
  const cap = sp(f, 4) * (1 - ease(f, cmpStart - 8, cmpStart));
  // cursor: glides to the pill it will press, presses at +9, rests
  const target = RATE[k][1];
  const prevT = k > 0 ? RATE[k - 1][1] : 3;
  const mv = g < T0 ? 0 : sp(local, 1);
  let cx = interpolate(mv, [0, 1], [pillX[prevT], pillX[target]]) - 6;
  let cy = PILL_Y + 22;
  const press = g >= T0 ? (local >= 8 && local < 12 ? 1 : 0) : 0;
  const on = g >= T0 && local >= 9 && local < 18;
  const done = 7 + Math.max(0, Math.min(RATE.length, Math.floor((g - T0 - 9) / BEAT) + 1)) + (g >= S(11.85) ? 1 : 0);
  // compare: cursor goes to left image
  const cl = f - cmpStart;
  const cMove = sp(cl, 6);
  const hover = cl >= 16;
  const cPress = cl >= 40 && cl < 44 ? 1 : 0;
  if (inCmp) { cx = interpolate(cMove, [0, 1], [pillX[4], 610]); cy = interpolate(cMove, [0, 1], [PILL_Y + 22, 560]); }
  const cursorIn = ease(f, 2, 12);
  return (
    <AbsoluteFill style={{background: NG.bg, color: NG.ink}}>
      <div style={abs({left: 0, right: 0, top: 0, height: 88, borderBottom: `1px solid ${NG.line}`, background: '#fff', display: 'flex', alignItems: 'center', padding: '0 56px', gap: 28})}>
        <Wordmark size={30} color={NG.ink} eye={{neutral: true}} />
        <span style={{...ko, fontSize: 20, color: NG.sub}}>목적 · 웹·앱 디자인</span>
        <span style={{flex: 1}} />
        <span style={{...ko, fontSize: 18, height: 46, padding: '0 22px', display: 'inline-flex', alignItems: 'center', border: `1px solid ${NG.line}`, borderRadius: 999}}>지금까지 결과 보기</span>
      </div>
      <div style={abs({left: 56, top: 110, ...ko, fontSize: 20, color: NG.sub})}>{done} / 약 30장 · 언제든 그만둘 수 있어요</div>
      <div style={abs({left: 56, right: 56, top: 150, height: 3, background: '#e2e2e2'})}><div style={{height: 3, width: `${(done / 30) * 100}%`, background: NG.ink}} /></div>
      <div style={abs({left: 96, top: 250, width: 480, ...ko, fontSize: 52, fontWeight: 700, lineHeight: 1.28, opacity: cap, transform: `translateY(${(1 - sp(f, 4)) * 22}px)`})}>
        고민하지 말고,<br />눈이 가는 대로<br />고르세요.
      </div>
      {!inCmp && (
        <>
          <div style={abs({left: 640, top: 190, width: 1180, height: 640})}>
            {RATE.map(([n], i) => {
              const st = i === 0 ? 2 : T0 - S(6.33) + i * BEAT;
              const a = i === k ? sp(f, st) : 0;
              return (
                <div key={n} style={abs({inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', opacity: a, transform: `translateY(${(1 - a) * 16}px) scale(${0.985 + 0.015 * a})`})}>
                  <Img src={img(n)} style={{maxWidth: 1180, maxHeight: 640, display: 'block'}} />
                </div>
              );
            })}
          </div>
          <div style={abs({left: 640, width: 1180, top: PILL_Y, display: 'flex', gap: PGAP, justifyContent: 'center'})}>
            {PILLS.map((p, i) => <Pill key={p} w={PW[i]} dash={i === 5} on={on && i === target} press={press && i === target ? 1 : 0}>{p}</Pill>)}
          </div>
        </>
      )}
      {inCmp && (
        <>
          <div style={abs({left: 0, right: 0, top: 176, textAlign: 'center', ...ko, fontSize: 30, fontWeight: 700, opacity: sp(cl, 0)})}>어느 쪽에 눈이 가나요?</div>
          {(['aic_146863_960.webp', 'cleveland_131365_960.webp'] as const).map((n, i) => {
            const a = 0.5 + 0.5 * sp(cl, i * 2);
            const isA = i === 0;
            const z = isA && hover ? 1 + 0.02 * sp(cl, 16) : 1;
            return (
              <React.Fragment key={n}>
                <div style={abs({left: isA ? 300 : 1000, top: 240, width: 620, height: 580, display: 'flex', alignItems: 'center', justifyContent: 'center', opacity: a, transform: `scale(${isA && cPress ? 0.985 : 1})`})}>
                  <Img src={img(n)} style={{maxWidth: 620, maxHeight: 580, display: 'block', outline: isA && hover ? `2px solid ${INK}` : 'none', transform: `scale(${z})`}} />
                </div>
                <div style={abs({left: isA ? 300 : 1000, top: 836, width: 620, textAlign: 'center', ...ko, fontSize: 17, color: NG.sub})}>출처 보기</div>
              </React.Fragment>
            );
          })}
          <div style={abs({left: 0, right: 0, top: 900, display: 'flex', gap: 12, justifyContent: 'center'})}>
            {['둘 다 좋아요', '둘 다 별로예요', '잘 모르겠어요'].map((p) => <Pill key={p}>{p}</Pill>)}
          </div>
        </>
      )}
      <Cursor x={cx} y={cy} press={inCmp ? cPress : press} o={cursorIn} />
    </AbsoluteFill>
  );
};

/* ================= S5: taste is not one thing ================= */
const G = [
  {n: '01', term: '채도', chip: '색이 선명해서', imgs: ['cleveland_141218_960.webp', 'aic_259164_960.webp', 'cleveland_95571_960.webp'], cx: 400},
  {n: '02', term: '직선성', chip: '선이 곧고 반듯해서', imgs: ['aic_196327_960.webp', 'aic_146863_960.webp', 'aic_248001_960.webp'], cx: 960},
  {n: '03', term: '명암 대비', chip: '밝고 어두움이 또렷해서', imgs: ['aic_116002_960.webp', 'aic_115993_960.webp', 'cleveland_123305_960.webp'], cx: 1520},
];
const SCATTER = (() => { let seed = 7; const r = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
  const order = [0, 4, 7, 1, 5, 8, 2, 3, 6];
  return Array.from({length: 9}, (_, idx) => { const o = order.indexOf(idx); return {x: 140 + (o % 5) * 360 + r() * 120, y: 300 + Math.floor(o / 5) * 330 + r() * 90, s: 0.9 + r() * 0.8, rot: (r() - 0.5) * 6}; });
})();
const S5: React.FC = () => {
  const f = useCurrentFrame(); // starts 12.45
  const L = (s: number) => S(s - 12.45);
  const h = sp(f, L(12.6));
  const dim = (gi: number) => (gi > 0 ? 1 - 0.65 * ease(f, L(16.9), L(17.3)) : 1);
  return (
    <AbsoluteFill style={{background: OFF, color: INK}}>
      <div style={abs({left: 0, right: 0, top: 120, textAlign: 'center', ...ko, fontSize: 64, fontWeight: 700, opacity: h, transform: `translateY(${(1 - h) * 26}px)`})}>당신의 취향은 하나가 아니었어요.</div>
      {G.flatMap((g, gi) => g.imgs.map((n, k) => {
        const idx = gi * 3 + k; const sc = SCATTER[idx];
        const appear = sp(f, 2 + idx);
        const m = settle(f, L(13.45) + idx * 1.5);
        const x = interpolate(m, [0, 1], [sc.x, g.cx - 240 + k * 165]);
        const y = interpolate(m, [0, 1], [sc.y, 380]);
        const s = interpolate(m, [0, 1], [sc.s, 1]);
        const rot = interpolate(m, [0, 1], [sc.rot, 0]);
        return (
          <div key={n + gi} style={abs({left: 0, top: 0, width: 150, height: 190, display: 'flex', alignItems: 'flex-end', justifyContent: 'center', opacity: appear * dim(gi), transform: `translate(${x}px, ${y}px) scale(${s}) rotate(${rot}deg)`})}>
            <Img src={img(n)} style={{maxWidth: 150, maxHeight: 190, display: 'block'}} />
          </div>
        );
      }))}
      {G.map((g, gi) => {
        const a = sp(f, L(14.4) + gi * 4);
        return (
          <div key={g.n} style={abs({left: g.cx - 240, top: 610, width: 480, opacity: a * dim(gi), transform: `translateY(${(1 - a) * 16}px)`})}>
            <div style={{...mono, fontSize: 22, color: MT}}>{g.n}</div>
            <div style={{...ko, fontSize: 44, fontWeight: 700, marginTop: 8}}>{gi === 0 ? <Mark p={ease(f, L(15.4), L(15.92))}>{g.term}</Mark> : g.term}</div>
            <div style={{marginTop: 18}}><span style={{display: 'inline-block', border: `1px solid ${INK}`, padding: '8px 14px', ...ko, fontSize: 22}}>{g.chip}</span></div>
          </div>
        );
      })}
    </AbsoluteFill>
  );
};

/* ================= S6a: the precise request ================= */
const REQ: [string, React.ReactNode][] = [
  ['원하는 느낌', '선명한 색 한두 가지로 시선을 잡고, 나머지는 차분하게'],
  ['참고할 스타일', '채도 높은 포인트 · 곧은 직선 구조 · 또렷한 명암'],
  ['색상', <span key="sw">{SW.map((c) => <span key={c} style={{display: 'inline-flex', alignItems: 'center', gap: 10, marginRight: 22}}><span style={{display: 'inline-block', width: 34, height: 34, background: c, border: '1px solid rgba(37,37,33,.25)'}} /><span style={{...mono, fontSize: 20, color: MT}}>{c.toUpperCase()}</span></span>)}</span>],
  ['피할 것', '그라데이션 · 네온 · 유리 질감 · 과한 둥근 모서리'],
  ['레퍼런스', <span key="ref">{[...G[0].imgs, G[1].imgs[0], G[2].imgs[0]].map((n) => <span key={n} style={{display: 'inline-block', width: 96, height: 96, marginRight: 12, verticalAlign: 'top', background: '#f4f4f4', overflow: 'hidden'}}><Img src={img(n)} style={{width: 96, height: 96, objectFit: 'contain'}} /></span>)}</span>],
];
const S6a: React.FC = () => {
  const f = useCurrentFrame(); // starts 18.5
  const L = (s: number) => S(s - 18.5);
  const strike = ease(f, L(18.78), L(19.0));
  const vague = 1 - ease(f, L(19.0), L(19.2));
  const ex = sp(f, L(19.15), {stiffness: 90});
  const H = interpolate(ex, [0, 1], [BOX.h, 560]);
  const top = interpolate(ex, [0, 1], [BOX.top, 300]);
  const hh = sp(f, L(19.3));
  return (
    <AbsoluteFill style={{background: OFF, color: INK}}>
      <div style={abs({left: BOX.left, top: 190, ...ko, fontSize: 44, fontWeight: 700, opacity: hh, transform: `translateY(${(1 - hh) * 18}px)`})}>‘깔끔하지만 밋밋하지 않게’ 대신 건네는 한 장.</div>
      <div style={abs({left: BOX.left, width: BOX.width, top, height: H, border: `2px solid ${INK}`, background: '#fff', overflow: 'hidden', padding: '0 48px'})}>
        <div style={abs({left: 44, top: 0, height: BOX.h - 4, display: 'flex', alignItems: 'center', ...ko, fontSize: 44, fontWeight: 500, opacity: vague})}>
          <span style={{position: 'relative'}}>{T1}<span style={abs({left: 0, top: '52%', height: 3, width: `${strike * 100}%`, background: INK})} /></span>
        </div>
        <div style={{paddingTop: 34}}>
          {REQ.map(([k, v], i) => {
            const a = sp(f, L(19.45) + i * 3);
            return (
              <div key={k} style={{display: 'flex', gap: 28, alignItems: 'center', minHeight: i === 4 ? 118 : 74, borderBottom: i < 4 ? '1px solid #e4e2dc' : 0, opacity: a, transform: `translateY(${(1 - a) * 12}px)`}}>
                <div style={{width: 190, flex: 'none', ...mono, fontSize: 22, color: '#4a4a44'}}>[{k}]</div>
                <div style={{...ko, fontSize: 34, fontWeight: 500}}>{v}</div>
              </div>
            );
          })}
        </div>
      </div>
    </AbsoluteFill>
  );
};

/* ================= S6b: same taste, different makes (mock outputs of a fictional studio) ================= */
const [R, C, SS, B, K] = SW; const P = OFF;
const Card: React.FC<{i: number}> = ({i}) => {
  const box: React.CSSProperties = {position: 'absolute', inset: 0, border: `2px solid ${K}`, overflow: 'hidden'};
  if (i === 0) return (
    <div style={{...box, background: P, ...ko}}>
      <div style={{height: 44, borderBottom: `2px solid ${K}`, display: 'flex', alignItems: 'center', padding: '0 16px', gap: 16, fontSize: 13}}>
        <b style={{fontFamily: 'Manrope', fontWeight: 800, fontSize: 17, letterSpacing: '-0.03em'}}>ONGYEOL</b><span style={{flex: 1}} /><span>작품</span><span>공방</span><span style={{background: K, color: P, padding: '4px 10px'}}>방문 예약</span>
      </div>
      <div style={{display: 'flex', height: 250, borderBottom: `2px solid ${K}`}}>
        <div style={{flex: 1, padding: '22px 18px'}}>
          <div style={{...mono, fontSize: 11, color: B}}>2027 SPRING</div>
          <div style={{fontSize: 30, fontWeight: 800, lineHeight: 1.15, marginTop: 10}}>선명한 한 점,<br />차분한 나머지.</div>
          <div style={{marginTop: 20, display: 'inline-block', background: R, color: P, fontSize: 13, padding: '9px 14px'}}>작품 보기</div>
        </div>
        <div style={{width: 170, background: C, display: 'flex', alignItems: 'center', justifyContent: 'center', borderLeft: `2px solid ${K}`}}><Img src={img('aic_259164_960.webp')} style={{width: 160, height: 128, objectFit: 'cover'}} /></div>
      </div>
      <div style={{display: 'flex', gap: 10, padding: 14}}>
        {['cleveland_95571_960.webp', 'aic_16334_960.webp', 'cleveland_141218_960.webp'].map((n, j) => (
          <div key={n} style={{flex: 1}}><div style={{height: 150, background: '#e9e6df', overflow: 'hidden'}}><Img src={img(n)} style={{width: '100%', height: 150, objectFit: 'cover'}} /></div><div style={{fontSize: 12, marginTop: 7}}>소장품 0{j + 1}</div></div>
        ))}
      </div>
    </div>
  );
  if (i === 1) return (
    <div style={{...box, background: C}}>
      <div style={abs({left: -20, top: 130, width: 260, height: 240, background: SS, clipPath: 'polygon(0 100%,40% 20%,62% 55%,80% 30%,100% 100%)'})} />
      <div style={abs({left: 170, top: 110, width: 280, height: 260, background: B, clipPath: 'polygon(0 100%,35% 10%,70% 60%,100% 100%)'})} />
      <div style={abs({left: 300, top: 60, width: 44, height: 44, borderRadius: '50%', background: R})} />
      <div style={abs({left: 0, right: 0, top: 360, height: 150, background: K})} />
      <div style={abs({left: 60, top: 330, width: 120, height: 30, background: R})} />
      <div style={abs({left: 230, top: 290, width: 90, height: 20, background: P})} />
      <div style={abs({left: 92, top: 286, width: 22, height: 44, background: P})} /><div style={abs({left: 96, top: 270, width: 14, height: 14, background: P})} />
      <div style={abs({left: 16, top: 14, ...mono, fontSize: 13, color: K})}>STAGE 2-1</div>
      <div style={abs({left: 16, top: 38, display: 'flex', gap: 6})}>{[1, 1, 1, 0].map((x, j) => <span key={j} style={{width: 14, height: 14, border: `2px solid ${K}`, background: x ? R : 'transparent'}} />)}</div>
      <div style={abs({right: 16, top: 14, ...mono, fontSize: 13, color: K})}>0420</div>
      <div style={abs({left: 16, bottom: 16, ...ko, fontSize: 13, color: P})}>종이 정원 · 계속하려면 아무 키나 누르세요</div>
    </div>
  );
  if (i === 2) return (
    <div style={{...box, background: '#e9e6df', ...ko}}>
      <div style={abs({left: 22, top: 22, width: 190, height: 240, background: R, display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', gap: 14})}>
        <div style={{width: 70, height: 70, borderRadius: '50%', background: C, display: 'flex', alignItems: 'center', justifyContent: 'center'}}><div style={{width: 26, height: 26, borderRadius: '50%', background: K}} /></div>
        <div style={{fontFamily: 'Manrope', fontWeight: 800, fontSize: 22, color: P, letterSpacing: '-0.03em'}}>ONGYEOL</div>
      </div>
      <div style={abs({left: 228, top: 22, width: 148, height: 240, background: C, padding: 14, fontSize: 11, lineHeight: 1.5})}>
        <div style={{width: 24, height: 24, borderRadius: '50%', background: R}} />
        <div style={{fontFamily: 'Manrope', fontWeight: 800, fontSize: 15, marginTop: 70}}>ONGYEOL</div><div>도자 공방</div><div style={{...mono, marginTop: 10, color: B}}>hello@ongyeol</div>
      </div>
      <div style={abs({left: 22, top: 280, width: 354, height: 120, background: K, display: 'flex', alignItems: 'center', padding: '0 22px', gap: 18})}>
        <div style={{width: 60, height: 60, borderRadius: '50%', background: R}} /><div style={{fontSize: 22, color: P, fontWeight: 700, lineHeight: 1.3}}>손으로 빚은,<br />또렷한 한 점</div>
      </div>
      <div style={abs({left: 22, top: 418, display: 'flex'})}>{SW.map((c) => <span key={c} style={{width: 70.8, height: 46, background: c}} />)}</div>
    </div>
  );
  return (
    <div style={{...box, background: C}}>
      <div style={abs({inset: 0, background: '#d9d2c4', clipPath: 'polygon(0 0,22% 16%,22% 74%,0 100%)'})} />
      <div style={abs({inset: 0, background: '#d9d2c4', clipPath: 'polygon(100% 0,78% 16%,78% 74%,100% 100%)'})} />
      <div style={abs({inset: 0, background: K, clipPath: 'polygon(0 100%,22% 74%,78% 74%,100% 100%)'})} />
      <div style={abs({inset: 0, background: '#f2efe8', clipPath: 'polygon(0 0,100% 0,78% 16%,22% 16%)'})} />
      <div style={abs({left: 98, top: 96, width: 86, height: 270, background: R})} />
      <div style={abs({left: 198, top: 120, width: 100, height: 70, background: P, border: `2px solid ${K}`})} />
      <div style={abs({left: 190, top: 250, width: 120, height: 10, background: B})} />
      <div style={abs({left: 206, top: 214, width: 26, height: 36, background: B})} /><div style={abs({left: 246, top: 224, width: 30, height: 26, borderRadius: '50% 50% 0 0', background: R})} />
      <div style={abs({left: 140, top: 318, width: 120, height: 48, background: SS})} />
      <div style={abs({left: 16, bottom: 14, ...ko, fontSize: 13, color: P})}>온결 쇼룸 · 1층 전시실</div>
    </div>
  );
};
const DOMAINS = ['WEB·APP', 'GAME', 'BRAND', 'SPACE'];
const S6b: React.FC = () => {
  const f = useCurrentFrame(); // starts 23.0
  const h = sp(f, 1);
  const drift = interpolate(f, [S(1.2), S(3.45)], [0, 1], {...clamp, easing: inout});
  return (
    <AbsoluteFill style={{background: OFF, color: INK}}>
      <div style={abs({left: 0, right: 0, top: 100, textAlign: 'center', ...ko, fontSize: 64, fontWeight: 700, opacity: h, transform: `translateY(${(1 - h) * 20}px)`})}>같은 취향, 다른 창작.</div>
      <div style={abs({inset: 0})}>
        {DOMAINS.map((d, i) => {
          const a = settle(f, 4 + i * 4);
          return (
            <div key={d} style={abs({left: 100 + i * 440, top: 250, width: 400, height: 500, opacity: Math.min(1, a * 1.4),
              transformOrigin: '0% 50%', transform: `translateY(${(1 - a) * 70}px) skewY(${interpolate(a, [0, 1], [-9, -2.2]) + drift * 1.8}deg) scaleX(${interpolate(a, [0, 1], [0.55, 0.975]) + drift * 0.02}) scale(${1 + drift * 0.03})`})}>
              <Card i={i} />
            </div>
          );
        })}
      </div>
      {DOMAINS.map((d, i) => (
        <div key={d} style={abs({left: 100 + i * 440, top: 776, ...mono, fontSize: 28, fontWeight: 500, opacity: sp(f, 18 + i * 4)})}>{d}</div>
      ))}
    </AbsoluteFill>
  );
};

/* ================= S7: the reason ================= */
const S7: React.FC = () => {
  const f = useCurrentFrame(); // starts 26.45
  const L = (s: number) => S(s - 26.45);
  const t = sp(f, 4);
  const w = sp(f, L(27.9));
  const px = interpolate(f, [L(28.3), L(28.7)], [-0.6, 0.6], {...clamp, easing: inout});
  return (
    <AbsoluteFill style={{background: OFF, color: INK}}>
      <div style={abs({left: 0, right: 0, top: 390, textAlign: 'center', ...ko, fontSize: 104, fontWeight: 700, letterSpacing: '-0.03em', opacity: t, transform: `translateY(${(1 - t) * 18}px)`})}>
        내 눈에는 <Mark p={ease(f, L(27.05), L(27.57))}>이유가</Mark> 있다.
      </div>
      <div style={abs({left: 0, right: 0, top: 640, textAlign: 'center', opacity: w, transform: `translateY(${(1 - w) * 14}px)`})}>
        <Wordmark size={64} eye={{lid: blinkLid(f, L(29.05)), gx: px, gy: -0.2}} />
      </div>
    </AbsoluteFill>
  );
};

/* ================= eyelid cut (top + bottom curved lids) ================= */
const Lids: React.FC = () => {
  const f = useCurrentFrame();
  let L = 0;
  for (const c of [S(12.45), S(26.45)]) L = Math.max(L, blinkLid(f, c, 5));
  const lid = (top: boolean): React.CSSProperties => abs({left: -160, width: 2240, height: 1100, background: INK, zIndex: 50,
    top: top ? -1100 : 1080, borderRadius: top ? '0 0 50% 50% / 0 0 260px 260px' : '50% 50% 0 0 / 260px 260px 0 0',
    transform: `translateY(${(top ? 1 : -1) * L * 820}px)`});
  return <><div style={lid(true)} /><div style={lid(false)} /></>;
};

export const Promo: React.FC<{audio?: string}> = ({audio}) => {
  useFonts();
  const cuts: [React.FC, number, number][] = [[S1, 0, 4.5], [S2, 4.5, 6.33], [S3, 6.33, 12.45], [S5, 12.45, 18.5], [S6a, 18.5, 23.0], [S6b, 23.0, 26.45], [S7, 26.45, 30]];
  return (
    <AbsoluteFill style={{background: OFF}}>
      <style>{FONT_CSS}</style>
      {cuts.map(([C, a, b], i) => (
        <Sequence key={i} from={S(a)} durationInFrames={S(b) - S(a)}><C /></Sequence>
      ))}
      <Lids />
      {audio ? <Audio src={staticFile(audio)} /> : null}
    </AbsoluteFill>
  );
};
