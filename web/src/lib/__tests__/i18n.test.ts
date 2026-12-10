import { describe, expect, it } from "vitest";
import ko from "../../../messages/ko.json";
import { fmtDate, fmtSigned, t, tMaybe } from "../i18n";

describe("화면 글", () => {
  it("변수를 채운다", () => {
    expect(t("rate.progress", { n: 12 })).toBe("12장 평가");
    expect(t("interim.finishLocked", { min: 30, n: 8 })).toContain("30장");
  });

  it("없는 변수는 그대로 둔다", () => {
    expect(t("rate.progress")).toBe("{n}장 평가");
  });

  it("서버 값은 아는 것만 바꾸고 모르는 것은 그대로 보여 준다", () => {
    expect(tMaybe("tier.M", "M")).toBe("계측");
    expect(tMaybe("tier.Z", "Z")).toBe("Z");
  });

  it("부호 있는 평가를 쓴다", () => {
    expect(fmtSigned(2)).toBe("+2");
    expect(fmtSigned(-1)).toBe("−1");
    expect(fmtSigned(0)).toBe("0");
  });

  it("시간대 없는 서버 시각을 UTC로 읽어 한국 시각으로 보여 준다", () => {
    expect(fmtDate("2026-12-09T07:38:02.234541")).toContain("오후\u00a004:38");
  });

  it("평가 화면 글에 양식이라는 말 외의 양식 이름이 들어 있지 않다", () => {
    const rate = JSON.stringify({ rate: ko.rate, compare: ko.compare, interim: ko.interim });
    expect(rate).not.toMatch(/Minimal|Bauhaus|Art Deco|미니멀|바우하우스/i);
  });
});
