import { describe, it, expect, vi } from 'vitest';
import { applySelfCanonical, isPrivatePath, selfCanonicalUrl, withStaticSitemapUrls } from './seoShell';

const HTML = '<html><head><meta name="robots" content="index, follow" data-rh="true" /><link rel="canonical" href="https://www.tradetix.co.il/" data-rh="true" /><meta property="og:url" content="https://www.tradetix.co.il/" /></head><body></body></html>';
const O = 'https://www.tradetix.co.il';

describe('seoShell', () => {
  it('flags private routes', () => {
    ['/checkout', '/checkout/5', '/dashboard', '/my-tickets', '/profile', '/account', '/sell', '/login', '/register', '/payment/success', '/payment-success'].forEach((p) =>
      expect(isPrivatePath(p), p).toBe(true));
    ['/', '/faq', '/event/abc', '/sell/new', '/sellers'].forEach((p) => expect(isPrivatePath(p), p).toBe(false));
  });
  it('builds self canonical without query', () => {
    expect(selfCanonicalUrl(O, '/event/abc?x=1')).toBe(`${O}/event/abc`);
    expect(selfCanonicalUrl(O, '/')).toBe(`${O}/`);
  });
  it('rewrites canonical/og:url for a route and keeps indexable', () => {
    const out = applySelfCanonical(HTML, O, '/event/abc');
    expect(out).toContain(`<link rel="canonical" href="${O}/event/abc" />`);
    expect(out).toContain(`<meta property="og:url" content="${O}/event/abc" />`);
    expect(out).toContain('content="index, follow"');
    expect(out.match(/rel="canonical"/g)).toHaveLength(1);
  });
  it('adds noindex on private routes', () => {
    const out = applySelfCanonical(HTML, O, '/checkout/1');
    expect(out).toContain('content="noindex, nofollow"');
    expect(out).not.toContain('index, follow');
  });
  it('dedupes sitemap urls across apex/www', () => {
    const xml = '<urlset><url><loc>https://tradetix.co.il/faq</loc></url></urlset>';
    const out = withStaticSitemapUrls(xml, ['/faq', '/about'], O, '2026-12-15');
    expect(out).not.toContain(`${O}/faq`);
    expect(out).toContain(`<loc>${O}/about</loc>`);
  });
});

describe('seoShell injection helpers', () => {
  it('replaceTitle handles attributes and leaves exactly one title', async () => {
    const { replaceTitle } = await import('./seoShell');
    const html = '<head><meta charset="utf-8"><title data-rh="true">Old</title><title>Dup</title></head>';
    const out = replaceTitle(html, 'New & <b>');
    expect(out.match(/<title/g)).toHaveLength(1);
    expect(out).toContain('<title>New &amp; &lt;b&gt;</title>');
    expect(out.indexOf('charset')).toBeLessThan(out.indexOf('<title>'));
    expect(replaceTitle('<head></head>', 'X')).toBe('<head><title>X</title></head>');
  });

  it('canonicalRedirectPath compares decoded paths', async () => {
    const { canonicalRedirectPath } = await import('./seoShell');
    expect(canonicalRedirectPath('/event/abc', '/event/abc')).toBeNull();
    expect(canonicalRedirectPath('/event/abc/', '/event/abc')).toBeNull();
    expect(canonicalRedirectPath(`/event/${encodeURIComponent('שלום')}`, '/event/שלום')).toBeNull();
    expect(canonicalRedirectPath('/event/12', '/event/abc')).toBe('/event/abc');
    expect(canonicalRedirectPath('/event/12', '//evil.com')).toBeNull();
    expect(canonicalRedirectPath('/event/12', '')).toBeNull();
  });

  it('isKnownSpaRoute mirrors App.jsx routes', async () => {
    const { isKnownSpaRoute, KNOWN_SPA_ROUTE_PATTERNS } = await import('./seoShell');
    const fs = await import('fs');
    const app = fs.readFileSync(`${globalThis.process.cwd()}/src/App.jsx`, 'utf8');
    const declared = [...app.matchAll(/path="([^"]+)"/g)].map((m) => m[1]).filter((p) => p !== '*');
    const normalized = declared.map((p) => p.replace(/:[A-Za-z]+/g, ':p'));
    expect(new Set(KNOWN_SPA_ROUTE_PATTERNS)).toEqual(new Set(normalized));
    expect(isKnownSpaRoute('/event/x')).toBe(true);
    expect(isKnownSpaRoute('/event/x/y')).toBe(false);
    expect(isKnownSpaRoute('/nope')).toBe(false);
    expect(isKnownSpaRoute('/faq/')).toBe(true);
  });

  it('fetchJsonWithRetry does not retry 4xx and times out', async () => {
    const { fetchJsonWithRetry } = await import('./seoShell');
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    let calls = 0;
    const r404 = await fetchJsonWithRetry('http://x', { fetchImpl: async () => { calls += 1; return { ok: false, status: 404 }; } });
    expect(r404).toEqual({ status: 404, data: null });
    expect(calls).toBe(1);
    calls = 0;
    const hang = (_u, { signal }) => { calls += 1; return new Promise((_, rej) => signal.addEventListener('abort', () => rej(Object.assign(new Error('a'), { name: 'AbortError' })))); };
    const rt = await fetchJsonWithRetry('http://x', { fetchImpl: hang, timeoutMs: 20 });
    expect(rt.status).toBe(0);
    expect(calls).toBe(2);
    expect(warn).toHaveBeenCalled();
    warn.mockRestore();
  });

  it('withStaticSitemapUrls omits lastmod when none is given', async () => {
    const { withStaticSitemapUrls: merge } = await import('./seoShell');
    const out = merge('<urlset></urlset>', ['/faq'], 'https://www.tradetix.co.il', '');
    expect(out).toContain('<loc>https://www.tradetix.co.il/faq</loc>');
    expect(out).not.toContain('<lastmod>');
  });
});
