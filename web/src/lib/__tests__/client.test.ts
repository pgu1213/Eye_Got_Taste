import { describe, expect, it } from "vitest";
import { ApiFailure, unwrap } from "@/api/client";

function res(status: number): Response {
  return new Response(null, { status, statusText: status === 409 ? "Conflict" : "OK" });
}

describe("API 결과 풀기", () => {
  it("성공이면 값을 돌려준다", async () => {
    await expect(unwrap(Promise.resolve({ data: { ok: true }, response: res(200) }))).resolves.toEqual({ ok: true });
  });

  it("오류 모양 {error:{code,message,detail}}을 그대로 옮긴다", async () => {
    const p = unwrap(
      Promise.resolve({
        error: { error: { code: "stale_item", message: "다른 항목", detail: { kind: "pair" } } },
        response: res(409),
      }),
    );
    await expect(p).rejects.toBeInstanceOf(ApiFailure);
    await p.catch((e: ApiFailure) => {
      expect(e.status).toBe(409);
      expect(e.code).toBe("stale_item");
      expect(e.detail).toEqual({ kind: "pair" });
    });
  });

  it("연결 실패는 상태 0, network로 바꾼다", async () => {
    await unwrap(Promise.reject(new TypeError("fetch failed"))).catch((e: ApiFailure) => {
      expect(e.status).toBe(0);
      expect(e.code).toBe("network");
    });
  });
});
