import fs from "node:fs";
import path from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { type APIRequestContext, expect, type Page } from "@playwright/test";

export const RELEASE_DIR = path.resolve(process.cwd(), "..", process.env.EGT_RELEASE_DIR ?? "data/release/fixture");
export const API = "/api/v1";

type Concept = { id: string; kind: string; label: { ko: string; en: string } };
type RefRow = { id: string; row: number; concepts?: { id: string }[]; institution_terms?: Record<string, string[]> };

function readRefs(): RefRow[] {
  return fs
    .readFileSync(path.join(RELEASE_DIR, "references.jsonl"), "utf-8")
    .split("\n")
    .filter(Boolean)
    .map((l) => JSON.parse(l) as RefRow);
}

/** 릴리스의 모든 양식 이름(개념 식별자, 한국어, 영어, 기관 기록의 양식 용어). 세 글자 이상만. */
export function styleNames(): string[] {
  const concepts = JSON.parse(fs.readFileSync(path.join(RELEASE_DIR, "concepts.json"), "utf-8")) as Concept[];
  const names = new Set<string>();
  for (const c of concepts) {
    if (c.kind === "style") {
      names.add(c.id);
      names.add(c.label.ko);
      names.add(c.label.en);
    }
  }
  for (const r of readRefs()) for (const s of r.institution_terms?.style ?? []) names.add(s);
  return [...names].filter((n) => n.length >= 3);
}

/** float32 .npy (C 순서, 2차원)를 읽는다. */
function readNpy(file: string): { rows: number; cols: number; data: Float32Array } {
  const buf = fs.readFileSync(file);
  const headerLen = buf.readUInt16LE(8);
  const header = buf.subarray(10, 10 + headerLen).toString("latin1");
  if (!header.includes("'<f4'")) throw new Error(`float32 npy만 읽습니다: ${header}`);
  const m = /'shape': \((\d+), (\d+)\)/.exec(header);
  const rows = Number(m?.[1] ?? 0);
  const cols = Number(m?.[2] ?? 0);
  const start = 10 + headerLen;
  const bytes = buf.subarray(start, start + rows * cols * 4);
  const data = new Float32Array(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength));
  return { rows, cols, data };
}

/**
 * 가상 사용자: 스타일 공간에서 서로 먼 두 이미지 근처를 좋아한다(복수 취향이 생기게).
 * api/testing.py의 preference와 같은 생각이며, 점수의 분위수로 −2~+2를 정한다.
 */
export function makeRater(): (refId: string) => number {
  const refs = readRefs();
  const { rows, cols, data } = readNpy(path.join(RELEASE_DIR, "style.npy"));
  const row = (i: number) => data.subarray(i * cols, (i + 1) * cols);
  const dot = (a: Float32Array, b: Float32Array) => a.reduce((s, v, k) => s + v * (b[k] ?? 0), 0);
  const a = row(0);
  let far = 0;
  let farScore = Infinity;
  for (let i = 1; i < rows; i++) {
    const d = dot(a, row(i));
    if (d < farScore) {
      farScore = d;
      far = i;
    }
  }
  const b = row(far);
  const score = Array.from({ length: rows }, (_, i) => Math.max(dot(row(i), a), dot(row(i), b)));
  const sorted = [...score].sort((x, y) => x - y);
  const q = (p: number) => sorted[Math.min(sorted.length - 1, Math.floor(p * sorted.length))] ?? 0;
  const cuts = [q(0.3), q(0.55), q(0.72), q(0.86)];
  const rowOf = new Map(refs.map((r) => [r.id, r.row]));
  return (refId: string) => {
    const i = rowOf.get(refId);
    if (i === undefined) return 0;
    const s = score[i] ?? 0;
    return cuts.filter((c) => s > c).length - 2;
  };
}

/** 로마자 이름은 낱말 경계로, 그 밖의 글자는 부분 문자열로 찾는다 (eval/checks/integrity.py와 같은 규칙). */
export function findLeaks(texts: string[], names: string[]): string[] {
  const esc = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const pats = names.map((n) => ({
    n,
    re: /[A-Za-z0-9]/.test(n) ? new RegExp(`(?<![A-Za-z0-9])${esc(n)}(?![A-Za-z0-9])`, "i") : new RegExp(esc(n), "i"),
  }));
  const hits: string[] = [];
  for (const t of texts) for (const { n, re } of pats) if (re.test(t)) hits.push(n);
  return hits;
}

/** axe 검사: serious, critical 위반 0건. */
export async function axeCheck(page: Page, label: string) {
  const res = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
  const bad = res.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  const summary = bad.map((v) => `${v.id} (${v.impact}): ${v.nodes.map((n) => n.target.join(" ")).slice(0, 5).join(", ")}`);
  expect(summary, `${label} axe`).toEqual([]);
}

/** 평가 화면의 중립 규정: 중립 구역 안 모든 요소의 계산된 색의 OKLCH 채도가 0.02 이하. */
export async function maxNeutralChroma(page: Page): Promise<{ max: number; worst: string }> {
  return page.evaluate(() => {
    const lin = (c: number) => {
      const v = c / 255;
      return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
    };
    const chroma = (css: string): number | null => {
      const m = /rgba?\(([^)]+)\)/.exec(css);
      if (!m || !m[1]) return null;
      const parts = m[1].split(/[ ,/]+/).filter(Boolean).map(Number);
      const [r = 0, g = 0, b = 0, a = 1] = parts;
      if (a === 0) return null;
      const R = lin(r);
      const G = lin(g);
      const B = lin(b);
      const l = Math.cbrt(0.4122214708 * R + 0.5363325363 * G + 0.0514459929 * B);
      const mm = Math.cbrt(0.2119034982 * R + 0.6806995451 * G + 0.1073969566 * B);
      const s = Math.cbrt(0.0883024619 * R + 0.2817188376 * G + 0.6299787005 * B);
      const A = 1.9779984951 * l - 2.428592205 * mm + 0.4505937099 * s;
      const Bb = 0.0259040371 * l + 0.7827717662 * mm - 0.808675766 * s;
      return Math.hypot(A, Bb);
    };
    const zone = document.querySelector("[data-neutral-zone]");
    if (!zone) return { max: -1, worst: "no zone" };
    let max = 0;
    let worst = "";
    const els = [zone, ...Array.from(zone.querySelectorAll("*"))];
    for (const el of els) {
      if (el.tagName === "IMG" || el.closest("img")) continue;
      const cs = getComputedStyle(el);
      const props: [string, string][] = [
        ["background", cs.backgroundColor],
        ["color", cs.color],
      ];
      if (cs.borderTopStyle !== "none" && parseFloat(cs.borderTopWidth) > 0) props.push(["border", cs.borderTopColor]);
      for (const [k, v] of props) {
        const c = chroma(v);
        if (c !== null && c > max) {
          max = c;
          worst = `${el.tagName.toLowerCase()}.${(el as HTMLElement).className} ${k} ${v}`;
        }
      }
    }
    return { max, worst };
  });
}

export async function noHorizontalOverflow(page: Page, label: string) {
  const over = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(over, `${label} 가로 넘침(px)`).toBeLessThanOrEqual(0);
}

/** API로 세션 하나를 끝까지 돌린다(화면 검사용 자료 준비). */
export async function rateViaApi(request: APIRequestContext, n = 40, entry: "new" | "deepen" = "new", focus?: string) {
  const rate = makeRater();
  const s = await (
    await request.post(`${API}/sessions`, { data: { entry_path: entry, domain: "domain.web", focus_cluster_id: focus } })
  ).json();
  for (let i = 0; i < n; i++) {
    const nx = await (await request.get(`${API}/sessions/${s.id}/next`)).json();
    if (nx.kind === "pair") {
      await request.post(`${API}/sessions/${s.id}/responses`, { data: { kind: "pair", pair_id: nx.pair.id, choice: "a" } });
    } else if (nx.kind === "reference") {
      const v = rate(nx.reference.id);
      const reasons = v > 0 && nx.chips?.[0] ? [{ attribute: nx.chips[0].attribute, pole: nx.chips[0].pole }] : [];
      await request.post(`${API}/sessions/${s.id}/responses`, {
        data: { kind: "rating", reference_id: nx.reference.id, rating: v, reasons },
      });
    } else break;
  }
  return s.id as string;
}

export async function finishViaApi(request: APIRequestContext, sessionId: string): Promise<string> {
  const f = await (await request.post(`${API}/sessions/${sessionId}/finish`)).json();
  return f.profile_version_id as string;
}

export async function signupOrLogin(request: APIRequestContext, email: string, password: string) {
  const r = await request.post(`${API}/auth/signup`, { data: { email, password } });
  if (r.status() === 409) {
    const l = await request.post(`${API}/auth/login`, { data: { email, password } });
    expect(l.ok()).toBeTruthy();
  } else {
    expect(r.ok()).toBeTruthy();
  }
}
