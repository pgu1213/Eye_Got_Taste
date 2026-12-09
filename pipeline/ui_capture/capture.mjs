// screens.json의 화면을 헤드리스 Chromium으로 띄워 PNG로 찍는다.
// 네트워크는 모두 막고 file:// 만 연다(글꼴과 CSS는 node_modules에서). 같은 입력이면 같은 그림이 나온다.
// 사용: node capture.mjs <출력 폴더> [--screens 목록.json] [화면 id ...]
// 목록의 file이 절대 경로면 그대로 연다(WebSight HTML). 결과 줄은 <출력 폴더>/capture_log.jsonl에도 쓴다.
import { createRequire } from 'node:module';
import { readFileSync, mkdirSync, appendFileSync } from 'node:fs';
import { resolve, dirname, isAbsolute } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
// 미리 깔린 Playwright(NODE_PATH)를 쓴다. 없는 곳에서는 npm i playwright 후 실행
const { chromium } = createRequire(import.meta.url)('playwright');
const args = process.argv.slice(2);
const out = resolve(args.shift() || 'out');
let list = resolve(here, 'screens.json');
const si = args.indexOf('--screens');
if (si >= 0) list = resolve(args.splice(si, 2)[1]);
const only = new Set(args);
const screens = JSON.parse(readFileSync(list, 'utf8')).screens.filter((s) => !only.size || only.has(s.id));
mkdirSync(out, { recursive: true });

const browser = await chromium.launch();
for (const s of screens) {
  const [w, h] = s.viewport;
  const ctx = await browser.newContext({ viewport: { width: w, height: h }, deviceScaleFactor: s.dpr || 1, reducedMotion: 'reduce', colorScheme: s.dark ? 'dark' : 'light', javaScriptEnabled: s.js !== false });
  const page = await ctx.newPage();
  const blocked = [];
  await page.route('**/*', (route) => {
    const u = route.request().url();
    if (u.startsWith('file:') || u.startsWith('data:')) return route.continue();
    blocked.push(u);
    return route.abort();
  });
  page.setDefaultTimeout(20000);
  let line;
  try {
    const file = isAbsolute(s.file) ? s.file : resolve(here, 'pages', s.file);
    await page.goto(pathToFileURL(file).href, { waitUntil: 'load' });
    if (s.file.startsWith('material/')) await page.waitForFunction(() => window.__ready === true);
    await page.evaluate(() => document.fonts.ready);
    await page.addStyleTag({ content: '*,*::before,*::after{transition:none!important;animation:none!important;caret-color:transparent!important}' });
    await page.waitForTimeout(s.wait ?? 400);
    await page.screenshot({ path: resolve(out, `${s.id}.png`) });
    const fonts = await page.evaluate(() => [...document.fonts].filter((f) => f.status === 'loaded').map((f) => f.family));
    line = { id: s.id, ok: true, blocked: blocked.length, blocked_urls: blocked.slice(0, 5), fonts: [...new Set(fonts)] };
  } catch (e) {
    line = { id: s.id, ok: false, error: String(e).slice(0, 200), blocked: blocked.length };
  }
  console.log(JSON.stringify(line));
  appendFileSync(resolve(out, 'capture_log.jsonl'), JSON.stringify(line) + '\n');
  await ctx.close();
}
await browser.close();
