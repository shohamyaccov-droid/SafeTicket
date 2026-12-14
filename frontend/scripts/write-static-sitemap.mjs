/**
 * The production web service is a Render *Static Site*: every unknown path (including
 * /sitemap.xml) falls back to index.html, so crawlers got HTML instead of XML.
 * After `vite build`, fetch the live sitemap from the API and write it to dist/sitemap.xml
 * so the static host serves real XML. Never fails the build: if the API is unreachable
 * the step is skipped with a warning (the previous behaviour).
 */
import { writeFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const here = path.dirname(fileURLToPath(import.meta.url));
const out = path.resolve(here, '..', 'dist', 'sitemap.xml');
const api = (process.env.API_URL || process.env.VITE_API_URL || 'https://safeticket-api.onrender.com')
  .replace(/\/+$/, '')
  .replace(/\/api$/, '');

if (/localhost|127\.0\.0\.1/.test(api)) {
  console.log('[sitemap] local API, skipping static sitemap');
  process.exit(0);
}

try {
  const ctrl = new AbortController();
  // Free-tier API may be cold: allow time to wake up.
  const timer = setTimeout(() => ctrl.abort(), 90_000);
  const res = await fetch(`${api}/sitemap.xml`, { signal: ctrl.signal, headers: { Accept: 'application/xml' } });
  clearTimeout(timer);
  const body = await res.text();
  if (!res.ok || !body.trimStart().startsWith('<?xml') || !body.includes('<urlset')) {
    throw new Error(`unexpected response ${res.status}`);
  }
  await writeFile(out, body, 'utf8');
  console.log(`[sitemap] wrote ${out} (${body.length} bytes)`);
} catch (err) {
  console.warn(`[sitemap] skipped: ${err?.message || err}`);
}
