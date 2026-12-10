"use client";

/*
 * S01 랜딩 (베르니 요청, 2026-12-09 2차): 글은 줄이고, 로고의 눈과 실제 이미지로 시선을 끈다.
 * 첫 화면: 큰 워드마크(눈이 포인터를 따라봄), 한 줄 제목, 큰 시작 버튼, 가장자리에 떠 있는 지식 베이스 이미지 (Cosmos 참고).
 * 둘째 화면: 이미지 벽에서 세 장을 고르면 겹치는 특징을 근거 등급과 함께 바로 보여 준다 (Savee 참고).
 */

import { type CSSProperties, useEffect, useMemo, useRef, useState } from "react";
import type { Schemas } from "@/api/client";
import { useAppData } from "@/components/AppData";
import { Icon } from "@/components/Icon";
import { QuickGuide, StartCta } from "@/components/StartCta";
import { Eye, Wordmark, blink, lookAt } from "@/components/Wordmark";
import { t } from "@/lib/i18n";

type Show = Schemas["ShowcaseItem"];

const PICK_MAX = 3;
const TIER_RANK: Record<string, number> = { M: 0, C: 1, H: 1, A: 2 };

/* 첫 화면 가장자리에 떠 있는 이미지 자리. 쪽마다 네 칸을 위아래로 나누고, 칸 안의 위치와 크기는 새로고침마다 바꾼다 */
const BANDS = [
  [3, 13],
  [26, 35],
  [47, 55],
  [68, 76],
] as const;
const SIDES = ["l", "r"] as const;
const FLOATS = BANDS.length * SIDES.length;

type Slot = { side: "l" | "r"; x: number; y: number; w: number; d: number };

const rand = (a: number, b: number) => a + Math.random() * (b - a);

function shuffle<T>(list: readonly T[]): T[] {
  const out = [...list];
  for (let i = out.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [out[i], out[j]] = [out[j]!, out[i]!];
  }
  return out;
}

/** 섞은 뒤 갈래(분야)를 돌아가며 n장을 뽑는다. 같은 분야가 몰리지 않게 한다. */
function spread(items: readonly Show[], n: number): Show[] {
  const lanes = new Map<string, Show[]>();
  for (const s of shuffle(items)) {
    const lane = lanes.get(s.stratum) ?? [];
    lane.push(s);
    lanes.set(s.stratum, lane);
  }
  const order = shuffle([...lanes.keys()]);
  const out: Show[] = [];
  while (out.length < n && order.some((k) => lanes.get(k)!.length)) {
    for (const k of order) {
      const next = lanes.get(k)!.shift();
      if (next && out.length < n) out.push(next);
    }
  }
  return out;
}

/** 이미지마다 자리와 크기를 정한다. 세로로 긴 이미지는 너무 커지지 않게 폭을 줄인다. */
function slotsFor(items: readonly Show[]): Slot[] {
  return items.map((s, i) => {
    const side = SIDES[i % 2]!;
    const band = BANDS[Math.floor(i / 2) % BANDS.length]!;
    const ratio = (s.image.height ?? 1) / (s.image.width ?? 1);
    const w = rand(5, ratio > 1.15 ? 6.5 : 10);
    return { side, w, x: rand(2, Math.max(2, 21 - w)), y: rand(band[0], band[1]), d: rand(3, 12) };
  });
}

function Img({ s, sizes, alt = "", eager = false }: { s: Show; sizes: string; alt?: string; eager?: boolean }) {
  const im = s.image;
  return (
    <img
      src={im.url_480}
      srcSet={`${im.url_480} 480w, ${im.url_960} 960w`}
      sizes={sizes}
      alt={alt}
      width={im.width ?? undefined}
      height={im.height ?? undefined}
      loading={eager ? "eager" : "lazy"}
      decoding="async"
    />
  );
}

function FloatField({ items, slots }: { items: Show[]; slots: Slot[] }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    let raf = 0;
    const onMove = (e: PointerEvent) => {
      if (raf) return;
      raf = requestAnimationFrame(() => {
        raf = 0;
        el.style.setProperty("--mx", ((e.clientX / window.innerWidth - 0.5) * 2).toFixed(3));
        el.style.setProperty("--my", ((e.clientY / window.innerHeight - 0.5) * 2).toFixed(3));
      });
    };
    window.addEventListener("pointermove", onMove, { passive: true });
    return () => window.removeEventListener("pointermove", onMove);
  }, []);
  return (
    <div ref={ref} className="eh__field" aria-hidden="true">
      {items.map((s, i) => {
        const p = slots[i]!;
        return (
          <div
            key={s.image.id}
            className="eh__tile"
            data-side={p.side}
            style={
              {
                "--x": `${p.x.toFixed(1)}%`,
                "--y": `${p.y.toFixed(1)}%`,
                "--w": `${p.w.toFixed(2)}vw`,
                "--d": p.d.toFixed(1),
                "--i": i,
              } as CSSProperties
            }
            onPointerEnter={(e) => lookAt(e.currentTarget)}
            onPointerLeave={() => lookAt(null)}
          >
            <Img s={s} sizes="160px" eager />
          </div>
        );
      })}
    </div>
  );
}

type Shared = { key: string; label: string; tier: string; tierLabel: string; n: number };

function sharedFeatures(picked: Show[]): Shared[] {
  const map = new Map<string, Shared>();
  for (const s of picked) {
    const seen = new Set<string>();
    for (const n of s.notes) {
      const key = `${n.attribute}:${n.pole_label.ko}`;
      if (seen.has(key)) continue;
      seen.add(key);
      const cur = map.get(key);
      if (cur) cur.n += 1;
      else map.set(key, { key, label: n.pole_label.ko, tier: n.tier, tierLabel: n.tier_label, n: 1 });
    }
  }
  return [...map.values()]
    .filter((f) => f.n >= 2)
    .sort((a, b) => b.n - a.n || (TIER_RANK[a.tier] ?? 9) - (TIER_RANK[b.tier] ?? 9))
    .slice(0, 3);
}

function Taster({ items }: { items: Show[] }) {
  const [picked, setPicked] = useState<string[]>([]);
  const chosen = useMemo(() => items.filter((s) => picked.includes(s.image.id)), [items, picked]);
  const shared = useMemo(() => sharedFeatures(chosen), [chosen]);
  const full = picked.length >= PICK_MAX;

  const toggle = (id: string) => {
    setPicked((cur) => {
      if (cur.includes(id)) return cur.filter((x) => x !== id);
      if (cur.length >= PICK_MAX) return cur;
      blink();
      return [...cur, id];
    });
  };

  let status: string;
  if (picked.length === 0) status = t("home.tryEmpty");
  else if (picked.length === 1) status = t("home.tryOne");
  else if (shared.length === 0) status = t("home.tryNone");
  else status = full ? t("home.tryFull") : t("home.tryMore");

  return (
    <div className="taste">
      <ul className="taste__wall">
        {items.map((s, i) => {
          const on = picked.includes(s.image.id);
          const order = picked.indexOf(s.image.id) + 1;
          return (
            <li key={s.image.id}>
              <button
                type="button"
                className="taste__item"
                aria-pressed={on}
                aria-label={t("home.tryItem", { i: i + 1 })}
                aria-disabled={!on && full ? true : undefined}
                onClick={() => toggle(s.image.id)}
                onPointerEnter={(e) => lookAt(e.currentTarget)}
                onPointerLeave={() => lookAt(null)}
              >
                <Img s={s} sizes="(min-width: 1000px) 15vw, 45vw" />
                {on ? (
                  <span className="taste__no mono" aria-hidden="true">
                    {order}
                  </span>
                ) : null}
              </button>
              {/* 저작자 표시는 버튼 밖에 둔다: 버튼 이름('이미지 n 고르기')과 보이는 글이 어긋나지 않게 */}
              {s.image.attribution ? <span className="ref-img__by">{s.image.attribution}</span> : null}
            </li>
          );
        })}
      </ul>

      <aside className="taste__panel" aria-labelledby="taste-panel-title">
        <div className="taste__head">
          <span className="taste__eye">
            <Eye />
          </span>
          <p id="taste-panel-title" className="taste__count">
            {t("home.tryCount")}{" "}
            <span className="mono">
              {picked.length}/{PICK_MAX}
            </span>
          </p>
          {picked.length ? (
            <button type="button" className="btn btn--quiet btn--sm taste__reset" onClick={() => setPicked([])}>
              {t("home.tryReset")}
            </button>
          ) : null}
        </div>
        <p className="taste__status" aria-live="polite">
          {status}
        </p>
        {shared.length ? (
          <ul className="taste__shared">
            {shared.map((f) => (
              <li key={f.key}>
                <span className="mark">{f.label}</span>
                <span className="taste__n">{t("home.tryShared", { n: f.n, k: picked.length })}</span>
                <span className={`tag tag--tier-${f.tier}`}>{f.tierLabel}</span>
              </li>
            ))}
          </ul>
        ) : null}
        <p className="taste__note">{t("home.tryNote")}</p>
        {full ? <StartCta links={false} sub={false} /> : null}
      </aside>
    </div>
  );
}

export function HomeScreen() {
  const { meta } = useAppData();
  const show = meta?.showcase;
  // 새로고침마다 다른 이미지와 크기: 후보(여러 분야, 여러 시대) 안에서 매번 새로 뽑는다.
  // 후보는 화면이 뜬 뒤에 받아 오므로 서버 그림과 어긋나지 않는다.
  const { floats, slots, wall } = useMemo(() => {
    const pool = show ?? [];
    const wall = spread(
      pool.filter((s) => s.notes.length >= 2),
      12,
    );
    const used = new Set(wall.map((s) => s.image.id));
    const floats = spread(
      pool.filter((s) => !used.has(s.image.id)),
      FLOATS,
    );
    return { floats, slots: slotsFor(floats), wall };
  }, [show]);
  // 떠 있는 이미지는 작아서 저작자 표시를 한 줄로 모아 첫 화면 아래에 붙인다
  // 좁은 화면에서는 위쪽 두 장만 보이므로, 이미지 순서(data-i)를 남겨 보이는 이미지의 표시만 남긴다
  const credits = floats.flatMap((s, i) => (s.image.attribution ? [{ i, text: s.image.attribution }] : []));

  return (
    <>
      <section className="eh" data-enter aria-labelledby="eh-title">
        {floats.length ? <FloatField items={floats} slots={slots} /> : null}
        <div className="wrap eh__core">
          <p className="eh__mark">
            <Wordmark />
          </p>
          <h1 id="eh-title" className="eh__title">
            {t("home.titleBefore")}
            <span className="mark mark--draw">{t("home.titleMark")}</span>
            {t("home.titleAfter")}
          </h1>
          <div className="eh__cta" data-gaze="dilate">
            <StartCta />
          </div>
        </div>
        {credits.length ? (
          <p className="eh__credits">
            <span>{t("home.floatCredits")}</span>
            {credits.map((c) => (
              <span key={c.i} className="eh__credit" data-i={c.i}>
                {c.text}
              </span>
            ))}
          </p>
        ) : null}
        <a className="eh__next" href="#taste-title">
          {t("home.tryJump")}
          <Icon name="arrowDown" />
        </a>
      </section>

      <section className="wrap eh-try" aria-labelledby="taste-title">
        <header className="eh-try__head">
          <h2 id="taste-title">{t("home.tryTitle")}</h2>
          <p>{t("home.tryLead")}</p>
        </header>
        {wall.length ? <Taster items={wall} /> : null}
        <QuickGuide />
      </section>
    </>
  );
}
