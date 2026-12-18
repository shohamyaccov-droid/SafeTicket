/**
 * Build-time SEO prerender (free alternative to running seo-server.mjs on a paid service).
 *
 * After `vite build` (and the sitemap step) this writes dist/<path>/index.html for every public
 * artist / event / static page: the built dist/index.html shell with that page's title, description,
 * canonical, OG/Twitter tags and JSON-LD injected via the SAME helpers seo-server.mjs uses
 * (src/content/seoShell.js + staticPagesSeo.js). The React app boots normally from these files
 * (same /assets/... tags). dist/index.html itself is never overwritten.
 *
 * Never fails the build: any error skips the page (or the whole step) with a warning.
 * Pages are a snapshot of build time: trigger a Render rebuild (e.g. daily deploy hook / cron) to refresh.
 */
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { getStaticPageSeo } from '../src/content/staticPagesSeo.js';
import { fetchJsonWithRetry, injectSeo, isPrivatePath, normalizePath } from '../src/content/seoShell.js';

export const MAX_PAGES = 2000;
export const CONCURRENCY = 6;
const PUBLIC_ORIGIN = (process.env.PUBLIC_SITE_ORIGIN || process.env.VITE_PUBLIC_SITE_ORIGIN || 'https://www.tradetix.co.il').replace(/\/$/, '');

const ENTITY_API = { event: 'events', artist: 'artists' };
const STATIC_PATHS = [
  '/today', '/last-minute', '/venues', '/venues/pais-arena-jerusalem', '/venues/menora-mivtachim',
  '/venues/park-hayarkon', '/venues/caesarea-amphitheater', '/venues/bloomfield-stadium', '/venues/live-park-rishon',
  '/how-it-works', '/how-to-sell', '/faq', '/safe-ticket-buying-guide', '/facebook-vs-tradetix', '/about',
  '/contact', '/terms', '/privacy', '/refunds', '/buyer-guarantee', '/accessibility',
];

/** Extract URL pathnames from sitemap XML (<loc> entries), deduped, in order. */
export function extractPathsFromSitemap(xml) {
  const out = [];
  const seen = new Set();
  for (const m of String(xml || '').matchAll(/<loc>\s*([^<\s]+)\s*<\/loc>/gi)) {
    let pathname;
    try {
      pathname = new URL(m[1].replace(/&amp;/g, '&')).pathname;
    } catch {
      continue;
    }
    const p = normalizePath(pathname);
    if (!seen.has(p)) {
      seen.add(p);
      out.push(p);
    }
  }
  return out;
}

/**
 * Validate a URL path and map it to a safe relative output file inside dist, or null.
 * Rejects '/', traversal, backslashes, control chars, encoded separators, and unknown prefixes.
 */
export function safeOutputRelPath(urlPath) {
  const p = normalizePath(urlPath);
  if (p === '/' || isPrivatePath(p)) return null;
  const segments = p.slice(1).split('/');
  const decoded = [];
  for (const seg of segments) {
    let d;
    try {
      d = decodeURIComponent(seg);
    } catch {
      return null;
    }
    if (!d || d === '.' || d === '..' || /[\\/\u0000-\u001f:*?"<>|]/.test(d) || d.length > 200 || d.trim() !== d) return null;
    decoded.push(d);
  }
  if (decoded.length > 3) return null;
  return path.posix.join(...decoded, 'index.html');
}

/** Classify a path: { kind: 'event'|'artist', key } | { kind: 'static' } | null. */
export function classifyPath(urlPath) {
  const p = normalizePath(urlPath);
  const m = p.match(/^\/(event|artist)\/([^/]+)$/);
  if (m) return { kind: m[1], key: m[2] };
  return { kind: 'static' };
}

/** Build the final HTML for one page, or null when it should be skipped. */
export async function buildPageHtml(urlPath, shell, { api, fetchImpl = globalThis.fetch, timeoutMs = 30_000, retries = 2, origin = PUBLIC_ORIGIN } = {}) {
  const p = normalizePath(urlPath);
  const info = classifyPath(p);
  if (info.kind === 'static') {
    const page = getStaticPageSeo(p, origin);
    return page ? injectSeo(shell, page, origin) : null;
  }
  const { data } = await fetchJsonWithRetry(`${api}/api/users/${ENTITY_API[info.kind]}/${info.key}/seo/`, {
    fetchImpl,
    timeoutMs,
    retries,
    label: `prerender ${info.kind}`,
  });
  if (!data || !data.seo_title) return null;
  // Legacy slug / numeric id: the canonical page is prerendered under its own path.
  if (data.canonical_path && normalizePath(data.canonical_path) !== p) {
    try {
      if (normalizePath(decodeURI(data.canonical_path)) !== normalizePath(decodeURI(p))) return null;
    } catch {
      return null;
    }
  }
  return injectSeo(shell, data, origin);
}

/** Run fn over items with bounded concurrency. */
export async function mapLimit(items, limit, fn) {
  let i = 0;
  const worker = async () => {
    while (i < items.length) {
      const idx = i++;
      await fn(items[idx], idx);
    }
  };
  await Promise.all(Array.from({ length: Math.min(limit, items.length) }, worker));
}

export async function prerender({ dist, api, fetchImpl = globalThis.fetch, maxPages = MAX_PAGES, concurrency = CONCURRENCY, timeoutMs = 30_000, log = console } = {}) {
  const stats = { generated: 0, skipped: 0, total: 0 };
  const shell = await readFile(path.join(dist, 'index.html'), 'utf8');
  let sitemapPaths = [];
  try {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 90_000); // free-tier API may be cold
    const res = await fetchImpl(`${api}/sitemap.xml`, { signal: ctrl.signal, headers: { Accept: 'application/xml' } });
    clearTimeout(timer);
    if (res.ok) sitemapPaths = extractPathsFromSitemap(await res.text());
    else log.warn(`[prerender] sitemap HTTP ${res.status}`);
  } catch (err) {
    log.warn(`[prerender] sitemap unavailable: ${err?.message || err}`);
  }
  const all = [...new Set([...sitemapPaths, ...STATIC_PATHS])].filter((p) => safeOutputRelPath(p));
  const paths = all.slice(0, maxPages);
  stats.total = paths.length;
  const root = path.resolve(dist);
  await mapLimit(paths, concurrency, async (p) => {
    try {
      const rel = safeOutputRelPath(p);
      const target = path.resolve(root, rel);
      if (!rel || !target.startsWith(root + path.sep) || target === path.join(root, 'index.html')) throw new Error('unsafe path');
      const html = await buildPageHtml(p, shell, { api, fetchImpl, timeoutMs });
      if (!html) {
        stats.skipped += 1;
        return;
      }
      await mkdir(path.dirname(target), { recursive: true });
      await writeFile(target, html, 'utf8');
      stats.generated += 1;
    } catch (err) {
      stats.skipped += 1;
      log.warn(`[prerender] skipped ${p}: ${err?.message || err}`);
    }
  });
  log.log(`[prerender] generated=${stats.generated} skipped=${stats.skipped} total=${stats.total}`);
  return stats;
}

const isMain = process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (isMain) {
  const here = path.dirname(fileURLToPath(import.meta.url));
  const api = (process.env.API_URL || process.env.VITE_API_URL || 'https://safeticket-api.onrender.com').replace(/\/+$/, '').replace(/\/api$/, '');
  if (/localhost|127\.0\.0\.1/.test(api)) {
    console.log('[prerender] local API, skipping');
  } else {
    try {
      await prerender({ dist: path.resolve(here, '..', 'dist'), api });
    } catch (err) {
      console.warn(`[prerender] skipped: ${err?.message || err}`);
    }
  }
}
