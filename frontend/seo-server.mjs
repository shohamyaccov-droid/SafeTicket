/**
 * Server-side SEO injection for the public frontend host (tradetix.co.il).
 *
 * A pure Vite CSR SPA only exposes generic index.html meta to crawlers that do not
 * execute JS. This Node shell keeps the Vite assets, injects <title>/Open Graph/JSON-LD,
 * and embeds static article HTML inside #root for / , /how-it-works, /how-to-sell, /faq, /event/*, and /artist/*.
 *
 * Start: node seo-server.mjs  (Render startCommand)
 */
import express from 'express';
import fs from 'fs';
import path from 'path';
import { fileURLToPath, pathToFileURL } from 'url';
import { getStaticPageSeo } from './src/content/staticPagesSeo.js';
import { buildRobotsTxt } from './src/content/robotsTxt.js';
import {
  SECURITY_HEADERS,
  applySelfCanonical,
  canonicalRedirectPath,
  fetchJsonWithRetry,
  injectSeo as injectSeoShell,
  isKnownSpaRoute,
  isPrivatePath,
  setRobots,
  withStaticSitemapUrls as mergeSitemapUrls,
} from './src/content/seoShell.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const DEFAULT_DIST = path.join(__dirname, 'dist');
const DEFAULT_API = (process.env.VITE_API_URL || process.env.API_URL || 'https://safeticket-api.onrender.com').replace(
  /\/$/,
  ''
);
const PORT = Number(process.env.PORT || 3000);
/** Public origin (www; apex 301s to www) for robots/sitemap — never the Render staging hostname. */
const DEFAULT_PUBLIC_ORIGIN = (
  process.env.PUBLIC_SITE_ORIGIN ||
  process.env.VITE_PUBLIC_SITE_ORIGIN ||
  'https://www.tradetix.co.il'
).replace(/\/$/, '');

function esc(value) {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/"/g, '&quot;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
}

const SEO_PAGE_CACHE = 'public, max-age=60, stale-while-revalidate=300';
const NOT_FOUND_CACHE = 'public, max-age=60';

/**
 * Build the Express app. Options exist for tests (temp dist, stub fetch); production
 * uses the defaults via the bottom-of-file listen().
 */
export function createApp({
  dist = DEFAULT_DIST,
  api = DEFAULT_API,
  publicOrigin = DEFAULT_PUBLIC_ORIGIN,
  fetchImpl = (...args) => globalThis.fetch(...args),
  seoTimeoutMs = 4000,
} = {}) {
  const DIST = dist;
  const INDEX = path.join(DIST, 'index.html');
  const API = String(api).replace(/\/$/, '');
  const PUBLIC_ORIGIN = String(publicOrigin).replace(/\/$/, '');
  const INDEX_CACHE = { html: '', mtime: 0 };
  const fetch = fetchImpl;

  function injectSeo(html, seo, opts) {
    return injectSeoShell(html, seo, PUBLIC_ORIGIN, opts);
  }

  function readIndex() {
    if (!fs.existsSync(INDEX)) {
      throw new Error(`Missing ${INDEX} — run npm run build first`);
    }
    const mtime = fs.statSync(INDEX).mtimeMs;
    if (INDEX_CACHE.html && INDEX_CACHE.mtime === mtime) {
      return INDEX_CACHE.html;
    }
    INDEX_CACHE.html = fs.readFileSync(INDEX, 'utf8');
    INDEX_CACHE.mtime = mtime;
    return INDEX_CACHE.html;
  }

  function sendHtml(res, html, cacheControl) {
    res.set('Cache-Control', cacheControl);
    res.type('html').send(html);
  }

  const app = express();
  app.disable('x-powered-by');
  app.use((_req, res, next) => {
    res.set(SECURITY_HEADERS);
    next();
  });

  const INDEXNOW_KEY = (process.env.INDEXNOW_KEY || 'tradetixindexnow2026').trim();

  app.get(`/${INDEXNOW_KEY}.txt`, (_req, res) => {
    res
      .type('text/plain; charset=utf-8')
      .set('Cache-Control', 'public, max-age=3600')
      .send(INDEXNOW_KEY);
  });

  app.get('/robots.txt', (_req, res) => {
    res
      .type('text/plain; charset=utf-8')
      .set('Cache-Control', 'public, max-age=3600')
      .send(buildRobotsTxt(PUBLIC_ORIGIN));
  });

  app.get('/llms.txt', (_req, res) => {
    const candidates = [path.join(__dirname, 'public', 'llms.txt'), path.join(DIST, 'llms.txt')];
    const file = candidates.find((candidate) => fs.existsSync(candidate));
    if (!file) {
      res.status(404).type('text/plain; charset=utf-8').send('llms.txt missing');
      return;
    }
    res
      .type('text/plain; charset=utf-8')
      .set('Cache-Control', 'public, max-age=3600')
      .send(fs.readFileSync(file, 'utf8'));
  });

  const SITEMAP_STATIC_PATHS = ['/', '/today', '/last-minute', '/venues', '/venues/pais-arena-jerusalem', '/venues/menora-mivtachim', '/venues/park-hayarkon', '/venues/caesarea-amphitheater', '/venues/bloomfield-stadium', '/venues/live-park-rishon', '/how-it-works', '/how-to-sell', '/faq', '/safe-ticket-buying-guide', '/facebook-vs-tradetix', '/about', '/contact', '/terms', '/privacy', '/refunds', '/buyer-guarantee', '/accessibility', '/sell/new'];

  function sitemapLoc(pathname) {
    return pathname === '/' ? `${PUBLIC_ORIGIN}/` : `${PUBLIC_ORIGIN}${pathname}`;
  }

  // Static pages carry no <lastmod>: stamping "today" on every request is a false freshness signal.
  function withStaticSitemapUrls(xml) {
    xml = xml.replace(/<loc>\s*https?:\/\/[^/<\s]+/gi, `<loc>${PUBLIC_ORIGIN}`);
    return mergeSitemapUrls(xml, SITEMAP_STATIC_PATHS, PUBLIC_ORIGIN, '', esc);
  }

  app.get('/sitemap.xml', async (_req, res) => {
    try {
      const response = await fetch(`${API}/sitemap.xml`, {
        headers: { Accept: 'application/xml' },
      });
      if (response.ok) {
        const body = await response.text();
        if (body.includes('<urlset') && body.includes('</urlset>')) {
          res.type('application/xml').set('Cache-Control', 'public, max-age=300, stale-while-revalidate=3600').send(withStaticSitemapUrls(body));
          return;
        }
      }
    } catch (err) {
      console.warn('[seo-server] sitemap proxy failed:', err?.message || err);
    }
    const urls = SITEMAP_STATIC_PATHS.map(
      (pathname) => `  <url>\n    <loc>${esc(sitemapLoc(pathname))}</loc>\n    <changefreq>weekly</changefreq>\n  </url>`,
    ).join('\n');
    const body = `<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n${urls}\n</urlset>\n`;
    res.type('application/xml').set('Cache-Control', 'public, max-age=120').send(body);
  });

  app.get('/.well-known/apple-developer-merchantid-domain-association', async (_req, res) => {
    try {
      const response = await fetch(`${API}/.well-known/apple-developer-merchantid-domain-association`);
      const body = await response.text();
      res
        .status(response.status)
        .type('text/plain')
        .set('Cache-Control', 'no-store, must-revalidate')
        .send(body);
    } catch (err) {
      res.status(502).type('text/plain').send('association unavailable');
    }
  });

  /**
   * /event/:key and /artist/:key — inject SEO from the API.
   * - API 404 → real 404 + noindex (no soft-404s for deleted/unknown slugs).
   * - canonical_path differs (legacy Hebrew slug, numeric id) → 301 to it.
   * - API down/timeout → serve the shell with a self canonical (SPA still works).
   */
  function seoEntityRoute(kind, apiSegment) {
    return async (req, res) => {
      let html = readIndex();
      const key = encodeURIComponent(req.params.key);
      const { status, data } = await fetchJsonWithRetry(`${API}/api/users/${apiSegment}/${key}/seo/`, {
        fetchImpl: fetch,
        timeoutMs: seoTimeoutMs,
        retries: 1,
        label: kind,
      });
      if (data) {
        const redirect = canonicalRedirectPath(req.path, data.canonical_path);
        if (redirect) {
          res.set('Cache-Control', 'public, max-age=300');
          const q = req.originalUrl.indexOf('?');
          res.redirect(301, q >= 0 ? `${redirect}${req.originalUrl.slice(q)}` : redirect);
          return;
        }
        sendHtml(res, injectSeo(html, data), SEO_PAGE_CACHE);
        return;
      }
      if (status === 404) {
        html = setRobots(applySelfCanonical(html, PUBLIC_ORIGIN, req.path), 'noindex, follow');
        res.status(404);
        sendHtml(res, html, NOT_FOUND_CACHE);
        return;
      }
      if (status) console.warn(`[seo-server] ${kind} SEO unavailable: HTTP ${status}`);
      sendHtml(res, applySelfCanonical(html, PUBLIC_ORIGIN, req.path), SEO_PAGE_CACHE);
    };
  }

  app.get('/event/:key', seoEntityRoute('event', 'events'));
  app.get('/artist/:key', seoEntityRoute('artist', 'artists'));

  function sendStaticMarketingPage(req, res) {
    const page = getStaticPageSeo(req.path, PUBLIC_ORIGIN);
    let html = readIndex();
    if (page) {
      html = injectSeo(html, page);
    }
    sendHtml(res, html, 'public, max-age=300, stale-while-revalidate=3600');
  }

  app.get('/', sendStaticMarketingPage);
  app.get('/how-it-works', sendStaticMarketingPage);
  app.get('/how-to-sell', sendStaticMarketingPage);
  app.get('/faq', sendStaticMarketingPage);

  // Hashed Vite bundles never change → cache forever. Missing files under /assets must 404
  // (an index.html 200 there breaks chunk-load error recovery and pollutes caches).
  app.use(
    '/assets',
    express.static(path.join(DIST, 'assets'), {
      index: false,
      fallthrough: true,
      immutable: true,
      maxAge: '365d',
    }),
  );
  app.use('/assets', (_req, res) => {
    res.status(404).set('Cache-Control', 'no-store').type('text/plain; charset=utf-8').send('Not found');
  });

  app.use(express.static(DIST, { index: false, maxAge: '1h' }));

  app.get('*', (req, res) => {
    const page = getStaticPageSeo(req.path, PUBLIC_ORIGIN);
    let html = readIndex();
    if (page && !isPrivatePath(req.path)) {
      html = injectSeo(html, page);
    } else {
      html = applySelfCanonical(html, PUBLIC_ORIGIN, req.path);
      if (!isKnownSpaRoute(req.path)) {
        // Unknown path → React renders NotFoundPage; tell crawlers not to index it.
        html = setRobots(html, 'noindex, follow');
        res.status(404);
        sendHtml(res, html, NOT_FOUND_CACHE);
        return;
      }
    }
    sendHtml(res, html, SEO_PAGE_CACHE);
  });

  return app;
}

const isMain = process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href;
if (isMain) {
  createApp().listen(PORT, () => {
    console.log(`[seo-server] listening on :${PORT} api=${DEFAULT_API}`);
  });
}
