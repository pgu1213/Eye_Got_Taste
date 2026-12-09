// Material Web 컴포넌트와 동적 색 체계. build.mjs가 esbuild로 dist/material.js 하나로 묶는다.
import '@material/web/all.js';
import '@material/web/labs/card/elevated-card.js';
import '@material/web/labs/card/filled-card.js';
import '@material/web/labs/card/outlined-card.js';
import '@material/web/labs/navigationbar/navigation-bar.js';
import '@material/web/labs/navigationtab/navigation-tab.js';
import '@material/web/labs/segmentedbuttonset/outlined-segmented-button-set.js';
import '@material/web/labs/segmentedbutton/outlined-segmented-button.js';
import '@material/web/labs/badge/badge.js';
import { styles as typescaleStyles } from '@material/web/typography/md-typescale-styles.js';
import { argbFromHex, hexFromArgb, Hct, SchemeTonalSpot, MaterialDynamicColors } from '@material/material-color-utilities';

document.adoptedStyleSheets.push(typescaleStyles.styleSheet);

// <html data-seed="#386a20" data-dark="1">이면 그 씨앗 색으로 Material 3 색 체계(tonal spot)를 만들어
// surface-container 계열까지 모든 --md-sys-color-* 토큰을 넣는다
const root = document.documentElement;
if (root.dataset.seed) {
  const scheme = new SchemeTonalSpot(Hct.fromInt(argbFromHex(root.dataset.seed)), root.dataset.dark === '1', 0);
  for (const dc of new MaterialDynamicColors().allColors) {
    if (!dc || dc.name.endsWith('palette_key_color')) continue;
    root.style.setProperty('--md-sys-color-' + dc.name.replaceAll('_', '-'), hexFromArgb(dc.getArgb(scheme)));
  }
  root.style.colorScheme = root.dataset.dark === '1' ? 'dark' : 'light';
}
window.__ready = true;
