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

/* 첫 화면 가장자리에 떠 있는 이미지 자리. side 쪽 가장자리에서 x(%), 위에서 y(%), 너비 w(vw), 포인터에 반응하는 깊이 d */
const SLOTS = [
  { side: "l", x: 3, y: 7, w: 9, d: 10 },
  { side: "l", x: 13, y: 38, w: 6, d: 4 },
  { side: "l", x: 4, y: 60, w: 8, d: 7 },
  { side: "l", x: 15, y: 80, w: 5.5, d: 12 },
  { side: "r", x: 4, y: 5, w: 7, d: 6 },
  { side: "r", x: 14, y: 30, w: 6, d: 11 },
  { side: "r", x: 3, y: 50, w: 9, d: 5 },
  { side: "r", x: 13, y: 76, w: 7, d: 9 },
] as const;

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

function FloatField({ items }: { items: Show[] }) {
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
      {items.slice(0, SLOTS.length).map((s, i) => {
        const p = SLOTS[i]!;
        return (
          <div
            key={s.image.id}
            className="eh__tile"
            data-side={p.side}
            style={{ "--x": `${p.x}%`, "--y": `${p.y}%`, "--w": `${p.w}vw`, "--d": p.d, "--i": i } as CSSProperties}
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
  const show = meta?.showcase ?? [];
  const wall = show.filter((s) => s.notes.length >= 2).slice(0, 12);
  const wallIds = new Set(wall.map((s) => s.image.id));
  const floats = [...show.filter((s) => !wallIds.has(s.image.id)), ...wall].slice(0, SLOTS.length);

  return (
    <>
      <section className="eh" data-enter aria-labelledby="eh-title">
        {floats.length ? <FloatField items={floats} /> : null}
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
