import createClient from "openapi-fetch";
import type { components, paths } from "./schema";

export type Schemas = components["schemas"];

/** /api는 next.config의 rewrite로 백엔드에 닿는다. 같은 출처라 쿠키가 그대로 동작한다. */
export const api = createClient<paths>({ baseUrl: "", credentials: "same-origin" });

export class ApiFailure extends Error {
  readonly status: number;
  readonly code: string;
  readonly detail: unknown;
  constructor(status: number, code: string, message: string, detail?: unknown) {
    super(message);
    this.name = "ApiFailure";
    this.status = status;
    this.code = code;
    this.detail = detail;
  }
}

type ErrorShape = { error?: { code?: string; message?: string; detail?: unknown } };

function isErrorShape(x: unknown): x is ErrorShape {
  return typeof x === "object" && x !== null && "error" in x;
}

/** openapi-fetch 결과를 값으로 풀고, 실패는 ApiFailure로 던진다. */
export async function unwrap<T>(
  p: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  let res: { data?: T; error?: unknown; response: Response };
  try {
    res = await p;
  } catch (e) {
    throw new ApiFailure(0, "network", e instanceof Error ? e.message : "network error");
  }
  if (res.response.ok) {
    return res.data as T;
  }
  const body = res.error;
  if (isErrorShape(body) && body.error) {
    throw new ApiFailure(
      res.response.status,
      body.error.code ?? "error",
      body.error.message ?? res.response.statusText,
      body.error.detail,
    );
  }
  throw new ApiFailure(res.response.status, "error", res.response.statusText || "request failed");
}

export function toFailure(e: unknown): ApiFailure {
  if (e instanceof ApiFailure) return e;
  return new ApiFailure(0, "client", e instanceof Error ? e.message : String(e));
}
