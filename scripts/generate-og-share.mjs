/**
 * Render frontend/public/og-share.png in Chromium so Hebrew stays RTL.
 * Pillow draws Hebrew left-to-right; this page uses dir="rtl" and Segoe UI.
 */
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import playwright from '../e2e/node_modules/playwright/index.js';

const { chromium } = playwright;
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const out = path.join(root, 'frontend', 'public', 'og-share.png');
const htmlPath = path.join(os.tmpdir(), 'tradetix-og-share.html');

const html = `<!DOCTYPE html>
<html lang="he" dir="rtl">
<head>
  <meta charset="utf-8" />
  <style>
    @font-face {
      font-family: "TradeTix UI";
      src: url("file:///C:/Windows/Fonts/segoeui.ttf") format("truetype");
      font-weight: 400;
    }
    @font-face {
      font-family: "TradeTix UI";
      src: url("file:///C:/Windows/Fonts/segoeuib.ttf") format("truetype");
      font-weight: 700;
    }
    html, body { margin: 0; width: 1200px; height: 630px; }
    body {
      display: flex;
      align-items: center;
      justify-content: center;
      background: linear-gradient(180deg, #0045af 0%, #001a44 100%);
      font-family: "TradeTix UI", "Segoe UI", sans-serif;
      color: #fff;
    }
    .card { text-align: center; }
    h1 {
      margin: 0 0 18px;
      font-size: 84px;
      font-weight: 700;
      letter-spacing: -0.03em;
      line-height: 1;
      direction: ltr;
    }
    p {
      margin: 0 0 36px;
      color: #c7d7ff;
      font-size: 36px;
      font-weight: 400;
      line-height: 1.3;
      direction: rtl;
      unicode-bidi: plaintext;
    }
    .bar {
      width: 360px;
      height: 8px;
      margin: 0 auto;
      border-radius: 4px;
      background: #4ade80;
    }
  </style>
</head>
<body>
  <div class="card">
    <h1>TradeTix</h1>
    <p id="subtitle">זירת מסחר בטוחה לכרטיסים בישראל</p>
    <div class="bar"></div>
  </div>
</body>
</html>`;

fs.writeFileSync(htmlPath, html, 'utf8');
const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({
  viewport: { width: 1200, height: 630 },
  deviceScaleFactor: 1,
});
await page.goto(pathToFileURL(htmlPath).href, { waitUntil: 'load' });
const rtl = await page.evaluate(() => {
  const node = document.querySelector('#subtitle').firstChild;
  const range = document.createRange();
  range.setStart(node, 0);
  range.setEnd(node, 1);
  const first = range.getBoundingClientRect();
  const box = document.querySelector('#subtitle').getBoundingClientRect();
  return { firstRight: first.right, boxRight: box.right, firstLeft: first.left, boxLeft: box.left };
});
if (rtl.firstRight < rtl.boxRight - 8) {
  throw new Error(`Hebrew is not RTL (first glyph right=${rtl.firstRight}, box right=${rtl.boxRight})`);
}
await page.screenshot({ path: out, type: 'png' });
await browser.close();
fs.unlinkSync(htmlPath);
console.log(`wrote ${out} (${fs.statSync(out).size} bytes); first letter sits on the right`);
