import fs from "node:fs";
import path from "node:path";
import { type APIRequestContext, type Browser, expect, type Page, test } from "@playwright/test";
import { API, axeCheck, finishViaApi, makeRater, noHorizontalOverflow, rateViaApi, signupOrLogin } from "./helpers";

/**
 * 화면 9종(S01~S09)의 접근성(axe serious·critical 0건)과 폭 360px·1440px 가로 넘침 검사.
 * 스크린샷은 e2e/screenshots/에 남긴다 (구현 명세 11장 완료 기준 6, 7).
 */

const OUT = path.join(process.cwd(), "e2e", "screenshots");
const WIDTHS = [360, 1440] as const;

type Target = { id: string; path: string; admin?: boolean; ready?: string };

async function seed(request: APIRequestContext) {
  const rate = makeRater();
  // 승인한 버전과 가이드
  const s1 = await rateViaApi(request, 44);
  const v1 = await finishViaApi(request, s1);
  await request.post(`${API}/profile-versions/${v1}/decision`, { data: { decision: "approve" } });
  const version = await (await request.get(`${API}/profile-versions/${v1}`)).json();
  const c1 = version.clusters[0]?.id as string;
  const c2 = version.clusters[1]?.id as string | undefined;
  const guide = await (
    await request.post(`${API}/guides`, {
      data: { profile_version_id: v1, primary_cluster_id: c1, secondary_cluster_id: c2 ?? null },
    })
  ).json();
  const cluster = await (await request.get(`${API}/profile-versions/${v1}/clusters/${c1}`)).json();
  const concept = (cluster.style_concepts?.[0]?.id ?? cluster.cluster.attributes?.[0]?.id) as string;
  // 검토할 초안
  const s2 = await rateViaApi(request, 40);
  const v2 = await finishViaApi(request, s2);
  // 평가 중인 세션: 다음 항목이 이미지인 것과 비교인 것
  const sRate = await rateViaApi(request, 6);
  let sCompare = "";
  const s = await (await request.post(`${API}/sessions`, { data: { entry_path: "new", domain: "domain.web" } })).json();
  for (let i = 0; i < 60; i++) {
    const nx = await (await request.get(`${API}/sessions/${s.id}/next`)).json();
    if (nx.kind === "pair") {
      sCompare = s.id;
      break;
    }
    if (nx.kind !== "reference") break;
    await request.post(`${API}/sessions/${s.id}/responses`, {
      data: { kind: "rating", reference_id: nx.reference.id, rating: rate(nx.reference.id) },
    });
  }
  return { v1, c1, v2, guide: guide.id as string, concept, sRate, sCompare, sInterim: s.id as string };
}

async function settle(page: Page, ready?: string) {
  await page.waitForLoadState("networkidle");
  await expect(page.locator(".loading")).toHaveCount(0, { timeout: 15_000 });
  if (ready) await expect(page.locator(ready).first()).toBeVisible();
  // 늦게 불러오는 이미지까지 모두 불러온 뒤 찍는다
  await page.evaluate(async () => {
    for (let y = 0; y < document.body.scrollHeight; y += 500) {
      window.scrollTo(0, y);
      await new Promise((r) => setTimeout(r, 40));
    }
    window.scrollTo(0, 0);
  });
  await page.waitForFunction(() => Array.from(document.images).every((i) => i.complete), null, { timeout: 15_000 });
  await page.waitForTimeout(900); // 형광 표시 그리기가 끝날 때까지
}

async function shoot(browser: Browser, storage: string, targets: Target[]) {
  for (const width of WIDTHS) {
    const ctx = await browser.newContext({
      viewport: { width, height: width === 360 ? 780 : 900 },
      deviceScaleFactor: 2,
      storageState: storage,
      locale: "ko-KR",
      timezoneId: "Asia/Seoul",
    });
    const page = await ctx.newPage();
    for (const tg of targets) {
      await page.goto(tg.path);
      await settle(page, tg.ready);
      await noHorizontalOverflow(page, `${tg.id} @${width}`);
      await page.screenshot({ path: path.join(OUT, `${tg.id}-${width}.png`), fullPage: true });
      await axeCheck(page, `${tg.id} @${width}`);
    }
    await ctx.close();
  }
}

test("화면 9종: 접근성과 360·1440 가로 넘침, 스크린샷", async ({ browser }) => {
  test.setTimeout(420_000);
  fs.mkdirSync(OUT, { recursive: true });

  // 일반 사용자
  const userCtx = await browser.newContext();
  const userPage = await userCtx.newPage();
  await userPage.goto("/");
  await signupOrLogin(userPage.request, `screens-${Date.now()}@example.com`, "taste-screens-1234");
  const d = await seed(userPage.request);
  const userState = path.join(OUT, ".user-state.json");
  await userCtx.storageState({ path: userState });
  await userCtx.close();

  await shoot(browser, userState, [
    { id: "S01-landing", path: "/", ready: "h1" },
    { id: "S01-howto", path: "/how-it-works", ready: ".howto__sec" },
    { id: "S02-start", path: "/start", ready: "form.start" },
    { id: "S03-rate", path: `/s/${d.sRate}/rate`, ready: ".rate__frame .ref-img[data-state='loaded']" },
    ...(d.sCompare ? [{ id: "S04-compare", path: `/s/${d.sCompare}/compare`, ready: ".compare__side" }] : []),
    { id: "S04-interim", path: `/s/${d.sInterim}/interim`, ready: "h1" },
    { id: "S05-collection", path: `/p/${d.v1}`, ready: ".plate" },
    { id: "S06-cluster", path: `/p/${d.v1}/c/${d.c1}`, ready: ".evidence-row" },
    { id: "S06-concept", path: `/concept/${encodeURIComponent(d.concept)}`, ready: "h1" },
    { id: "S07-guide", path: `/p/${d.v1}/guide?g=${d.guide}`, ready: ".pv" },
    { id: "S08-me", path: "/me", ready: ".me-list" },
    { id: "S08-review", path: `/p/${d.v2}/review`, ready: ".diff-item" },
  ]);

  // 로그인 전 화면
  const anon = path.join(OUT, ".anon-state.json");
  fs.writeFileSync(anon, JSON.stringify({ cookies: [], origins: [] }));
  await shoot(browser, anon, [
    { id: "S08-login", path: "/login", ready: "form" },
    { id: "S08-signup", path: "/signup", ready: "form" },
    { id: "S09-forbidden", path: "/admin", ready: ".state" },
  ]);

  // 관리자
  const adminCtx = await browser.newContext();
  const adminPage = await adminCtx.newPage();
  await adminPage.goto("/");
  await signupOrLogin(adminPage.request, "admin@example.com", "admin-e2e-1234");
  const me = await (await adminPage.request.get(`${API}/me`)).json();
  expect(me.user.role).toBe("admin");
  const adminState = path.join(OUT, ".admin-state.json");
  await adminCtx.storageState({ path: adminState });
  await adminCtx.close();
  await shoot(browser, adminState, [
    { id: "S09-admin", path: "/admin", ready: ".admin-counts" },
    { id: "S09-concepts", path: "/admin/concepts", ready: ".admin-row" },
    { id: "S09-references", path: "/admin/references", ready: ".admin-ref" },
    { id: "S09-annotate", path: "/admin/annotate", ready: "h1" },
    { id: "S09-agreement", path: "/admin/agreement", ready: "h1" },
    { id: "S09-export", path: "/admin/export", ready: "h1" },
  ]);
});
