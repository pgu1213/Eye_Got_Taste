"use client";

/*
 * 워드마크: got의 o 안에 추상적인 눈을 숨긴다 (PRD 09 브랜드).
 * 눈동자는 포인터, 키보드 포커스, 또는 lookAt()으로 가리킨 요소 쪽을 본다.
 * 실제 안구처럼 보이지 않게 평면 원 두 개(형광 + 먹)만 쓴다. 움직임 줄이기에서는 가만히 있다.
 * 평가 화면(중립 구역)에는 쓰지 않는다.
 */

import { type Ref, useEffect, useRef } from "react";

type Point = { x: number; y: number };
type Listener = () => void;

const gaze: { point: Point | null; dilate: boolean; blinkAt: number } = { point: null, dilate: false, blinkAt: 0 };
const listeners = new Set<Listener>();
let wired = false;
let frame = 0;
let held: Element | null = null;

function emit() {
  if (frame) return;
  frame = requestAnimationFrame(() => {
    frame = 0;
    listeners.forEach((l) => l());
  });
}

function centerOf(el: Element): Point {
  const r = el.getBoundingClientRect();
  return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
}

function wire() {
  if (wired || typeof window === "undefined") return;
  wired = true;
  window.addEventListener(
    "pointermove",
    (e) => {
      if (held) return;
      gaze.point = { x: e.clientX, y: e.clientY };
      const t = e.target instanceof Element ? e.target.closest("[data-gaze]") : null;
      gaze.dilate = t?.getAttribute("data-gaze") === "dilate";
      emit();
    },
    { passive: true },
  );
  window.addEventListener("focusin", (e) => {
    if (!(e.target instanceof Element) || !e.target.matches(":focus-visible")) return;
    gaze.point = centerOf(e.target);
    gaze.dilate = !!e.target.closest('[data-gaze="dilate"]');
    emit();
  });
  window.addEventListener("scroll", emit, { passive: true });
}

/** 눈이 이 요소를 보게 한다. null이면 다시 포인터를 따라간다. */
export function lookAt(el: Element | null) {
  held = el;
  if (el) gaze.point = centerOf(el);
  emit();
}

/** 눈을 한 번 깜빡인다 (고르기 같은 사용자 행동에 대한 대답으로만). */
export function blink() {
  gaze.blinkAt = Date.now();
  emit();
}

function useEye() {
  const ref = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)");
    wire();
    let lastBlink = gaze.blinkAt;
    const update = () => {
      if (reduce.matches) return;
      if (gaze.blinkAt !== lastBlink) {
        lastBlink = gaze.blinkAt;
        el.classList.remove("is-blink");
        void el.offsetWidth;
        el.classList.add("is-blink");
      }
      const p = held ? centerOf(held) : gaze.point;
      if (!p) return;
      const c = centerOf(el);
      const dx = p.x - c.x;
      const dy = p.y - c.y;
      const d = Math.hypot(dx, dy) || 1;
      // 가까울수록 덜 움직이고, 멀면 가장자리까지 본다
      const k = d / (d + 160);
      el.style.setProperty("--gx", ((dx / d) * k).toFixed(3));
      el.style.setProperty("--gy", ((dy / d) * k).toFixed(3));
      el.classList.toggle("is-dilated", gaze.dilate);
    };
    listeners.add(update);
    update();
    return () => {
      listeners.delete(update);
    };
  }, []);
  return ref;
}

/** 로고의 o 자리에 들어가는 눈. 글자 크기(em)에 맞춰 그려진다. letter면 화면 읽기 프로그램에 o로 읽힌다. */
export function Eye({ className = "", letter = false }: { className?: string; letter?: boolean }) {
  const ref = useEye();
  return <EyeShape ref={ref} className={className} letter={letter} />;
}

function EyeShape({ ref, className, letter }: { ref?: Ref<HTMLSpanElement>; className: string; letter: boolean }) {
  return (
    <span ref={ref} className={`eye ${className}`} aria-hidden={letter ? undefined : true}>
      {letter ? <span className="sr-only">o</span> : null}
      <span className="eye__pupil" />
    </span>
  );
}

/**
 * 워드마크. 글자는 그대로 'eye got taste.'로 읽히고, o 자리만 눈으로 그린다.
 * neutral: 평가 화면용. 강조색을 빼고 눈동자도 움직이지 않는다 (판단에 끼어들지 않게).
 */
export function Wordmark({ className = "", tone = "ink" }: { className?: string; tone?: "ink" | "paper" | "neutral" }) {
  return (
    <span className={`wm wm--${tone} ${className}`}>
      eye g{tone === "neutral" ? <EyeShape className="" letter /> : <Eye letter />}t taste.
    </span>
  );
}
