// 캡처용 정적 자산을 dist/에 만든다. dist/는 git에 넣지 않는다(node build.mjs로 다시 만든다).
// file:// 에서는 ES 모듈 스크립트가 막히므로 일반 스크립트(iife)로 묶는다
import { build } from 'esbuild';
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';

mkdirSync('dist', { recursive: true });
await build({ entryPoints: ['material-entry.js'], bundle: true, format: 'iife', outfile: 'dist/material.js', minify: true, legalComments: 'external' });
console.log('dist/material.js');

// Carbon CSS는 IBM CDN의 Plex 글꼴을 부른다(네트워크 차단). @font-face를 빼고
// npm의 @fontsource/ibm-plex-sans(OFL)를 같은 이름으로 대신 넣는다.
const carbon = readFileSync('node_modules/@carbon/styles/css/styles.min.css', 'utf8').replace(/@font-face\{[^}]*\}/g, '');
const plex = [300, 400, 600].map((w) => `@font-face{font-family:"IBM Plex Sans";font-style:normal;font-weight:${w};font-display:block;src:url(../node_modules/@fontsource/ibm-plex-sans/files/ibm-plex-sans-latin-${w}-normal.woff2) format("woff2")}`).join('\n');
writeFileSync('dist/carbon.css', plex + '\n' + carbon);
console.log('dist/carbon.css');
