import { expect, test } from "@playwright/test";
import { API, axeCheck, finishViaApi, makeRater, rateViaApi } from "./helpers";

/**
 * 두 번째 종단 검사 (구현 명세 11장 완료 기준 3):
 * 가입, 로그아웃, 로그인, 이어하기, 새 세션 초안의 항목별 승인과 전체 거절.
 */
test("계정: 가입, 로그아웃, 로그인, 이어하기, 초안 승인과 거절", async ({ page }) => {
  const email = `e2e-${Date.now()}@example.com`;
  const password = "taste-e2e-1234";
  const rate = makeRater();

  // 로그인 없이 평가 5장
  await page.goto("/start");
  await page.getByRole("button", { name: /평가 시작/ }).click();
  await page.waitForURL(/\/s\/[^/]+\/rate$/);
  const sessionId = page.url().split("/s/")[1]?.split("/")[0] ?? "";
  for (let i = 0; i < 5; i++) {
    await page.waitForURL(/\/(rate|compare)$/);
    if (page.url().endsWith("/compare")) {
      await page.keyboard.press("n");
      await page.waitForURL(/\/rate$/);
      continue;
    }
    const frame = page.locator(".rate__frame");
    await expect(frame).toHaveAttribute("data-ref-id", /\S+/);
    const refId = (await frame.getAttribute("data-ref-id")) ?? "";
    await page.keyboard.press(String(rate(refId) + 3));
    await page.keyboard.press("Enter");
    await expect(page.locator(".progress__text strong")).toHaveText(`${i + 1}장 평가`);
  }

  // 가입: 임시 세션이 계정으로 옮겨진다
  await page.goto("/signup");
  await axeCheck(page, "S08 가입");
  await page.getByLabel("이메일").fill(email);
  await page.getByLabel("비밀번호").fill(password);
  await page.getByRole("button", { name: "가입하기" }).click();
  await page.waitForURL(/\/me$/);
  await expect(page.getByText(`${email} 계정으로 로그인했어요`)).toBeVisible();
  await expect(page.locator(".me-list").first()).toContainText("5장 평가");
  await axeCheck(page, "S08 내 취향");

  // 로그아웃
  await page.getByRole("button", { name: "로그아웃" }).click();
  await page.waitForURL((u) => u.pathname === "/");
  await expect(page.getByRole("navigation", { name: "주 메뉴" }).getByRole("link", { name: "로그인" })).toBeVisible();
  const anonMe = await (await page.request.get(`${API}/me`)).json();
  expect(anonMe.user).toBeNull();

  // 틀린 비밀번호는 알려 준다
  await page.goto("/login");
  await page.getByLabel("이메일").fill(email);
  await page.getByLabel("비밀번호").fill("wrong-password");
  await page.getByRole("button", { name: "로그인" }).click();
  await expect(page.locator("#auth-error")).toContainText("이메일이나 비밀번호가 맞지 않아요");

  // 로그인과 이어하기
  await page.getByLabel("비밀번호").fill(password);
  await page.getByRole("button", { name: "로그인" }).click();
  await page.waitForURL(/\/me$/);
  await page.getByRole("link", { name: /이어하기/ }).first().click();
  await page.waitForURL(new RegExp(`/s/${sessionId}/(rate|compare)$`));
  if (page.url().endsWith("/rate")) {
    await expect(page.locator(".progress__text strong")).toHaveText("5장 평가");
  }

  // 같은 세션을 API로 마저 평가하고 마무리 → 첫 초안 승인 (항목 하나는 빼기)
  for (let i = 0; i < 45; i++) {
    const nx = await (await page.request.get(`${API}/sessions/${sessionId}/next`)).json();
    if (nx.kind === "pair") {
      await page.request.post(`${API}/sessions/${sessionId}/responses`, {
        data: { kind: "pair", pair_id: nx.pair.id, choice: "a" },
      });
    } else if (nx.kind === "reference") {
      await page.request.post(`${API}/sessions/${sessionId}/responses`, {
        data: { kind: "rating", reference_id: nx.reference.id, rating: rate(nx.reference.id) },
      });
    } else break;
  }
  const v1 = await finishViaApi(page.request, sessionId);
  await page.goto(`/p/${v1}/review`);
  await expect(page.getByText("승인하기 전에는 어떤 변경도 프로필에 반영되지 않아요.")).toBeVisible();
  const items = page.locator(".diff-item");
  const n1 = await items.count();
  expect(n1).toBeGreaterThan(0);
  if (n1 > 1) {
    await items.last().getByRole("button", { name: "빼기" }).click();
    await expect(page.getByText(`반영 ${n1 - 1}개 · 빼기 1개`)).toBeVisible();
  }
  await axeCheck(page, "S08 변경 검토");
  await page.getByRole("button", { name: "고른 대로 승인" }).click();
  await page.waitForURL(new RegExp(`/p/${v1}$`));
  await expect(page.locator(".page-head__meta").getByText("승인됨")).toBeVisible();

  // 새 세션 → 초안 → 전체 거절
  const s2 = await rateViaApi(page.request, 40);
  const v2 = await finishViaApi(page.request, s2);
  await page.goto("/me");
  await expect(page.getByRole("heading", { name: "승인 기다리는 초안" })).toBeVisible();
  await page.getByRole("link", { name: "검토하기" }).first().click();
  await page.waitForURL(new RegExp(`/p/${v2}/review$`));
  await page.getByRole("button", { name: "초안 전체 거절" }).click();
  await page.getByRole("button", { name: "네, 거절해요" }).click();
  await page.waitForURL(new RegExp(`/p/${v2}$`));
  await expect(page.locator(".page-head__meta").getByText("거절됨")).toBeVisible();

  // 거절한 초안은 프로필에 반영되지 않는다: 승인 버전은 그대로 v1
  const cur = await (await page.request.get(`${API}/profiles/current`)).json();
  expect(cur.approved.id).toBe(v1);
  expect(cur.drafts).toHaveLength(0);
});
