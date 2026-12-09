import { defineConfig, devices } from "@playwright/test";

/**
 * 종단 검사는 실제 API(uvicorn, 8000)와 화면(next start, 3000)을 띄워서 돈다.
 * 데이터베이스는 실행마다 새 SQLite 파일을 쓴다. 릴리스는 EGT_RELEASE_DIR로 바꿀 수 있다(기본: 견본).
 */
const DB = process.env.EGT_E2E_DB ?? `/tmp/egt-e2e-${Date.now()}.sqlite`;
const RELEASE = process.env.EGT_RELEASE_DIR ?? "data/release/fixture";

export default defineConfig({
  testDir: "./e2e",
  timeout: 180_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"]],
  use: {
    baseURL: "http://127.0.0.1:3000",
    trace: "off",
    locale: "ko-KR",
    timezoneId: "Asia/Seoul",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } } }],
  webServer: [
    {
      command: "uv run uvicorn api.main:app --port 8000",
      cwd: "..",
      url: "http://127.0.0.1:8000/api/v1/meta",
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
      env: {
        EGT_DB_URL: `sqlite:///${DB}`,
        EGT_RELEASE_DIR: RELEASE,
        EGT_SECRET: "e2e-secret",
        EGT_ADMIN_EMAILS: "admin@example.com",
      },
    },
    {
      command: "pnpm start",
      url: "http://127.0.0.1:3000",
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
    },
  ],
});
