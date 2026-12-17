// @vitest-environment node
import fs from 'fs';
import os from 'os';
import path from 'path';
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest';
import { createApp } from '../../seo-server.mjs';

const ORIGIN = 'https://www.tradetix.co.il';
// Mirrors the real index.html: title carries data-rh, so the old /<title>[^<]*<\/title>/ missed it.
const INDEX_HTML = `<!doctype html><html lang="he" dir="rtl"><head><meta charset="UTF-8" />
<meta name="description" content="generic" data-rh="true" />
<meta name="robots" content="index, follow" />
<link rel="canonical" href="${ORIGIN}/" />
<title data-rh="true">TradeTix - generic</title>
</head><body><div id="root"></div></body></html>`;

let dir;
let server;
let base;
const apiCalls = [];

function jsonResponse(status, body) {
  return { ok: status >= 200 && status < 300, status, json: async () => body, text: async () => JSON.stringify(body) };
}

const apiRoutes = {
  '/api/users/events/eyal-golan-2027-01-10/seo/': () =>
    jsonResponse(200, { seo_title: 'כרטיסים לאייל גולן | 10.01.2027 - TradeTix', seo_description: 'd', canonical_url: `${ORIGIN}/event/eyal-golan-2027-01-10`, canonical_path: '/event/eyal-golan-2027-01-10', json_ld: { '@type': 'Event' } }),
  // Legacy Hebrew slug resolves to the same event → must 301.
  [`/api/users/events/${encodeURIComponent('אייל-גולן-ישן')}/seo/`]: () =>
    jsonResponse(200, { seo_title: 't', canonical_url: `${ORIGIN}/event/eyal-golan-2027-01-10`, canonical_path: '/event/eyal-golan-2027-01-10' }),
  '/api/users/events/missing/seo/': () => jsonResponse(404, { detail: 'Not found' }),
  '/api/users/artists/missing/seo/': () => jsonResponse(404, { detail: 'Not found' }),
  '/api/users/artists/eyal-golan/seo/': () =>
    jsonResponse(200, { seo_title: 'כרטיסים לאייל גולן', canonical_path: '/artist/eyal-golan', canonical_url: `${ORIGIN}/artist/eyal-golan` }),
  '/api/users/events/flaky/seo/': (() => {
    let n = 0;
    return () => {
      n += 1;
      if (n === 1) throw new Error('ECONNRESET');
      return jsonResponse(200, { seo_title: 'Flaky ok', canonical_path: '/event/flaky' });
    };
  })(),
  '/api/users/events/down/seo/': () => {
    throw new Error('ECONNREFUSED');
  },
};

async function fakeFetch(url) {
  const u = new URL(url);
  apiCalls.push(u.pathname);
  const handler = apiRoutes[u.pathname];
  if (!handler) return jsonResponse(404, {});
  return handler();
}

beforeAll(async () => {
  vi.spyOn(console, 'warn').mockImplementation(() => {});
  dir = fs.mkdtempSync(path.join(os.tmpdir(), 'seo-server-test-'));
  fs.mkdirSync(path.join(dir, 'assets'));
  fs.writeFileSync(path.join(dir, 'index.html'), INDEX_HTML);
  fs.writeFileSync(path.join(dir, 'assets', 'index-abc123.js'), 'console.log(1)');
  const app = createApp({ dist: dir, api: 'http://api.test', publicOrigin: ORIGIN, fetchImpl: fakeFetch, seoTimeoutMs: 200 });
  await new Promise((resolve) => {
    server = app.listen(0, '127.0.0.1', resolve);
  });
  base = `http://127.0.0.1:${server.address().port}`;
});

afterAll(async () => {
  await new Promise((resolve) => server.close(resolve));
  fs.rmSync(dir, { recursive: true, force: true });
  vi.restoreAllMocks();
});

const get = (p) => fetch(`${base}${p}`, { redirect: 'manual' });
const titles = (html) => html.match(/<title[^>]*>[\s\S]*?<\/title>/gi) || [];

describe('seo-server', () => {
  it('replaces the data-rh <title> so exactly one title equals the SEO title', async () => {
    const res = await get('/event/eyal-golan-2027-01-10');
    expect(res.status).toBe(200);
    const html = await res.text();
    expect(titles(html)).toEqual(['<title>כרטיסים לאייל גולן | 10.01.2027 - TradeTix</title>']);
    expect(html.match(/name="robots"/g)).toHaveLength(1);
    expect(html).toContain('content="index, follow"');
    expect(html).toContain(`<link rel="canonical" href="${ORIGIN}/event/eyal-golan-2027-01-10"`);
  });

  it('static marketing pages also end with a single title', async () => {
    const html = await (await get('/faq')).text();
    expect(titles(html)).toHaveLength(1);
  });

  it('301s a legacy slug to canonical_path and keeps the query string', async () => {
    const res = await get(`/event/${encodeURIComponent('אייל-גולן-ישן')}?utm_source=fb`);
    expect(res.status).toBe(301);
    expect(res.headers.get('location')).toBe('/event/eyal-golan-2027-01-10?utm_source=fb');
  });

  it('does not redirect when already canonical (artist)', async () => {
    const res = await get('/artist/eyal-golan');
    expect(res.status).toBe(200);
  });

  it('returns a real 404 with noindex when the SEO API says 404', async () => {
    for (const p of ['/event/missing', '/artist/missing']) {
      const res = await get(p);
      expect(res.status).toBe(404);
      const html = await res.text();
      expect(html).toContain('<meta name="robots" content="noindex, follow" />');
      expect(html).not.toContain('content="index, follow"');
    }
  });

  it('retries once on network failure', async () => {
    const before = apiCalls.filter((p) => p.includes('/flaky/')).length;
    const res = await get('/event/flaky');
    expect(res.status).toBe(200);
    expect(await res.text()).toContain('<title>Flaky ok</title>');
    expect(apiCalls.filter((p) => p.includes('/flaky/')).length - before).toBe(2);
  });

  it('serves the SPA shell (200, indexable self-canonical) when the API is down', async () => {
    const res = await get('/event/down');
    expect(res.status).toBe(200);
    const html = await res.text();
    expect(html).toContain(`<link rel="canonical" href="${ORIGIN}/event/down" />`);
    expect(html).not.toContain('noindex');
  });

  it('unknown paths get 404 + noindex; known SPA routes do not', async () => {
    const unknown = await get('/no-such-page');
    expect(unknown.status).toBe(404);
    expect(await unknown.text()).toContain('content="noindex, follow"');

    const known = await get('/today');
    expect(known.status).toBe(200);
    expect(await known.text()).not.toContain('noindex, follow');

    const ticket = await get('/ticket/123');
    expect(ticket.status).toBe(200);
  });

  it('private routes stay 200 but noindex, nofollow', async () => {
    const res = await get('/profile');
    expect(res.status).toBe(200);
    expect(await res.text()).toContain('noindex, nofollow');
  });

  it('sends security headers and hides x-powered-by', async () => {
    const res = await get('/');
    expect(res.headers.get('x-frame-options')).toBe('SAMEORIGIN');
    expect(res.headers.get('content-security-policy')).toBe("frame-ancestors 'self'");
    expect(res.headers.get('strict-transport-security')).toBe('max-age=31536000; includeSubDomains');
    expect(res.headers.get('x-content-type-options')).toBe('nosniff');
    expect(res.headers.get('referrer-policy')).toBe('strict-origin-when-cross-origin');
    expect(res.headers.get('x-powered-by')).toBeNull();
  });

  it('serves hashed assets immutable and 404s missing assets', async () => {
    const ok = await get('/assets/index-abc123.js');
    expect(ok.status).toBe(200);
    expect(ok.headers.get('cache-control')).toBe('public, max-age=31536000, immutable');

    const missing = await get('/assets/index-old999.js');
    expect(missing.status).toBe(404);
    expect(await missing.text()).not.toContain('<div id="root">');
  });

  it('fallback sitemap lists static pages without a fake lastmod', async () => {
    const res = await get('/sitemap.xml');
    expect(res.status).toBe(200);
    const xml = await res.text();
    expect(xml).toContain(`<loc>${ORIGIN}/faq</loc>`);
    expect(xml).not.toContain('<lastmod>');
  });
});
