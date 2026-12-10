import { expect, type Page, test } from "@playwright/test";
import { axeCheck, findLeaks, makeRater, maxNeutralChroma, styleNames } from "./helpers";

/**
 * 주 경로 (구현 명세 11장 완료 기준 2, 4, 5):
 * 랜딩 → 목적 선택 → 키보드로 평가 30회 → 비교 → 중간 결과 → 마무리 → 컬렉션 → 취향 상세 → 승인 → 가이드 생성 → 요청서 복사.
 * 평가 내내 화면 글을 모아 릴리스의 양식 이름이 한 번도 나오지 않는지 대조한다.
 */

test.use({ permissions: ["clipboard-read", "clipboard-write"] });

async function screenText(page: Page): Promise<string> {
  return page.evaluate(() => {
    const alts = Array.from(document.querySelectorAll("img"))
      .map((i) => i.getAttribute("alt") ?? "")
      .join(" ");
    return `${document.title}\n${document.body.innerText}\n${alts}`;
  });
}

test("주 경로: 랜딩에서 요청서 복사까지 키보드로", async ({ page }) => {
  const rate = makeRater();
  const names = styleNames();
  const texts: string[] = [];

  // S01 랜딩: 승인한 프로필이 없으면 큰 시작 버튼이 목적 선택 없이 바로 평가로 보낸다
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  const nav = page.getByRole("navigation", { name: "주 메뉴" });
  await expect(nav.getByRole("link", { name: "이용 안내" })).toBeVisible();
  const start = page.getByRole("button", { name: /시작하기/ });
  await start.focus();
  await page.keyboard.press("Enter");
  await page.waitForURL(/\/s\/[^/]+\/rate$/);
  const sessionId = page.url().split("/s/")[1]?.split("/")[0] ?? "";
  expect(sessionId).not.toBe("");

  // S03, S04: 평가 30회와 비교
  let rated = 0;
  let compared = 0;
  let checkedNeutral = false;
  for (let step = 0; step < 90 && rated < 30; step++) {
    await page.waitForURL(/\/(rate|compare)$/);
    if (page.url().endsWith("/compare")) {
      await expect(page.locator(".compare__side").first()).toBeVisible();
      texts.push(await screenText(page));
      const before = await page.locator(".compare__side img").first().getAttribute("src");
      await page.keyboard.press(compared % 2 ? "b" : "a");
      compared++;
      await page.waitForFunction(
        (prev) => {
          if (!location.pathname.endsWith("/compare")) return true;
          const src = document.querySelector(".compare__side img")?.getAttribute("src");
          return !!src && src !== prev;
        },
        before,
      );
      continue;
    }
    const frame = page.locator(".rate__frame");
    await expect(frame).toHaveAttribute("data-ref-id", /\S+/);
    await expect(page.locator(".rate__frame .ref-img[data-state='loaded']")).toBeVisible();
    const refId = (await frame.getAttribute("data-ref-id")) ?? "";
    if (!checkedNeutral) {
      const { max, worst } = await maxNeutralChroma(page);
      expect(max, `S03 중립 채도 최댓값 (${worst})`).toBeLessThanOrEqual(0.02);
      await axeCheck(page, "S03 평가");
      checkedNeutral = true;
    }
    const v = rate(refId);
    await page.keyboard.press(String(v + 3));
    await expect(page.locator(".scale__btn[aria-pressed='true']")).toHaveCount(1);
    if (v > 0 && rated % 3 === 0) {
      // 이유 하나 고르기 (선택 사항)
      await page.locator(".chip").first().click();
      await page.locator(".rate__question").focus();
    }
    texts.push(await screenText(page));
    await page.keyboard.press("Enter");
    rated++;
    await page.waitForFunction(
      ({ prev, n }) => {
        if (location.pathname.endsWith("/compare")) return true;
        const cur = document.querySelector(".rate__frame")?.getAttribute("data-ref-id");
        const prog = document.querySelector(".progress__text strong")?.textContent ?? "";
        return (cur && cur !== prev) || prog === String(n) || !!document.querySelector(".rate-done");
      },
      { prev: refId, n: rated },
    );
  }
  expect(rated).toBe(30);

  // ← 로 직전 답 고치기 화면이 열리고 닫히는지
  if (page.url().endsWith("/rate")) {
    await expect(page.locator(".rate__frame")).toHaveAttribute("data-ref-id", /\S+/);
    await page.keyboard.press("ArrowLeft");
    const editing = page.getByText("이전 답을 고치는 중이에요");
    const pairNote = page.getByText("직전 답이 비교 선택이에요");
    await expect(editing.or(pairNote)).toBeVisible();
    if (await editing.isVisible()) {
      texts.push(await screenText(page));
      await page.keyboard.press("Escape");
      await expect(editing).toBeHidden();
    }
  }

  // S04 중간 결과
  await page.goto(`/s/${sessionId}/interim`);
  await expect(page.getByRole("heading", { name: "중간 결과" })).toBeVisible();
  await expect(page.locator(".interim__group, .state").first()).toBeVisible();
  texts.push(await screenText(page));
  await axeCheck(page, "S04 중간 결과");

  // 양식 이름 노출 0건 (S03, S04 전체)
  expect(texts.length).toBeGreaterThan(30);
  expect(findLeaks(texts, names)).toEqual([]);

  // 마무리 → S05 컬렉션
  await page.getByRole("button", { name: /마무리하고 결과 보기/ }).click();
  await page.waitForURL(/\/p\/[^/]+$/);
  const versionId = page.url().split("/p/")[1] ?? "";
  await expect(page.getByRole("heading", { name: "취향 도감" })).toBeVisible();
  await expect(page.getByText("아직 승인 전인 초안이에요", { exact: false })).toBeVisible();
  const plates = page.locator(".plates:not(.plates--avoid) .plate");
  expect(await plates.count()).toBeGreaterThan(0);

  // S06 취향 상세
  await plates.first().locator(".plate__title a").click();
  await page.waitForURL(/\/c\/[^/]+$/);
  await expect(page.getByRole("heading", { name: "특징" })).toBeVisible();
  await expect(page.locator(".evidence-grid li").first()).toBeVisible();
  await page.getByRole("link", { name: "도감으로" }).click();
  await page.waitForURL(new RegExp(`/p/${versionId}$`));

  // S08 승인
  await page.getByRole("link", { name: "변경 사항 검토하기" }).first().click();
  await page.waitForURL(/\/review$/);
  await expect(page.getByText("승인하기 전에는 어떤 변경도 프로필에 반영되지 않아요.")).toBeVisible();
  await page.getByRole("button", { name: "고른 대로 승인" }).click();
  await page.waitForURL(new RegExp(`/p/${versionId}$`));
  await expect(page.locator(".page-head__meta").getByText("승인됨")).toBeVisible();

  // S07 가이드 생성과 요청서 복사
  await page.getByRole("link", { name: /디자인 가이드 만들기/ }).first().click();
  await page.waitForURL(/\/guide$/);
  await page.getByRole("button", { name: "가이드 만들기" }).click();
  await expect(page.locator(".pv")).toBeVisible();
  await expect(page.locator(".checks > li")).toHaveCount(6);
  await expect(page.locator(".evidence-table tbody tr").first()).toBeVisible();
  const previewBg = await page.locator(".pv").evaluate((el) => getComputedStyle(el).backgroundColor);
  const bodyBg = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);
  expect(bodyBg).toBe("rgb(247, 246, 242)"); // 나머지 화면은 브랜드 지면(Off White) 유지
  expect(previewBg).not.toBe("");
  await expect(page.locator("pre.brief")).toBeVisible();
  await page.getByTestId("copy-brief").click();
  await expect(page.locator(".toast")).toContainText("복사했어요");
  const clip = await page.evaluate(() => navigator.clipboard.readText());
  expect(clip.length).toBeGreaterThan(200);
  // 알림이 나타나는 중(반투명)이면 axe가 대비를 낮게 재므로, 등장 애니메이션이 끝난 뒤 검사한다
  await page.locator(".toast").evaluate((el) => Promise.all(el.getAnimations().map((a) => a.finished)));
  await axeCheck(page, "S07 가이드");
});
