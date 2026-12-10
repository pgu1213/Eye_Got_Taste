import ko from "../../messages/ko.json";

type Leaves<T, P extends string = ""> = {
  [K in keyof T & string]: T[K] extends string ? `${P}${K}` : Leaves<T[K], `${P}${K}.`>;
}[keyof T & string];

export type MsgKey = Leaves<typeof ko>;
export type Vars = Record<string, string | number>;

function lookup(key: string): string | undefined {
  let node: unknown = ko;
  for (const part of key.split(".")) {
    if (node && typeof node === "object" && part in node) {
      node = (node as Record<string, unknown>)[part];
    } else {
      return undefined;
    }
  }
  return typeof node === "string" ? node : undefined;
}

/** 화면 글은 messages/ko.json에서만 가져온다. */
export function t(key: MsgKey, vars?: Vars): string {
  const raw = lookup(key) ?? key;
  if (!vars) return raw;
  return raw.replace(/\{(\w+)\}/g, (m, name: string) => (name in vars ? String(vars[name]) : m));
}

/** 서버가 정한 값(등급, 상태 등)을 화면 글로 바꾼다. 없는 값은 그대로 보여 준다. */
export function tMaybe(key: string, fallback: string, vars?: Vars): string {
  const raw = lookup(key);
  if (raw === undefined) return fallback;
  return t(key as MsgKey, vars);
}

const dateFmt = new Intl.DateTimeFormat("ko-KR", {
  year: "numeric",
  month: "long",
  day: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  timeZone: "Asia/Seoul",
});

/** 서버 시각은 시간대 표시 없는 UTC로 온다. */
export function fmtDate(iso: string): string {
  const s = /[zZ]|[+-]\d\d:\d\d$/.test(iso) ? iso : `${iso}Z`;
  const d = new Date(s);
  // '오전 10:02'가 두 줄로 갈라지지 않게 오전·오후 뒤의 빈칸은 줄바꿈 없는 빈칸으로 둔다
  return Number.isNaN(d.getTime()) ? iso : dateFmt.format(d).replace(/(오전|오후) /, "$1\u00a0");
}

export function fmtNum(n: number, digits = 2): string {
  return n.toFixed(digits);
}

export function fmtSigned(n: number): string {
  return n > 0 ? `+${n}` : n < 0 ? `−${Math.abs(n)}` : "0";
}

/** 평가 값(-2~+2)을 평가 화면의 버튼 글로 바꾼다. 화면에는 숫자 대신 이 말을 쓴다. */
export function ratingWord(v: number): string {
  const r = Math.max(-2, Math.min(2, Math.round(v)));
  return t(`rate.s${r}` as MsgKey);
}
