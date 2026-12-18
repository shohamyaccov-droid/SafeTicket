import { describe, it, expect, vi } from 'vitest';
import { mkdtemp, mkdir, readFile, writeFile, stat } from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { extractPathsFromSitemap, safeOutputRelPath, buildPageHtml, prerender } from '../../scripts/prerender-seo-pages.mjs';

const SHELL = '<!doctype html><html><head><title>TradeTix</title></head><body><div id="root"></div><script type="module" src="/assets/index-abc.js"></script></body></html>';
const SEO = { seo_title: 'כרטיסים לעומר אדם', seo_description: 'תיאור', canonical_url: 'https://x.onrender.com/event/omer', json_ld: { '@type': 'Event' }, canonical_path: '/event/omer' };
const json = (data, status = 200) => ({ ok: status < 400, status, json: async () => data, text: async () => '' });

describe('safeOutputRelPath', () => {
  it('accepts normal paths', () => {
    expect(safeOutputRelPath('/event/omer-adam')).toBe('event/omer-adam/index.html');
    expect(safeOutputRelPath('/event/%D7%A2%D7%95%D7%9E%D7%A8')).toBe('event/עומר/index.html');
  });
  it('rejects root, traversal, separators and private paths', () => {
    for (const p of ['/', '/event/..', '/event/%2e%2e', '/event/a%2Fb', '/event/a%5Cb', '/event/%00', '/a/b/c/d', '/event/%E0%A4%A', '/checkout/x', '/event/a:b']) {
      expect(safeOutputRelPath(p), p).toBeNull();
    }
  });
});

describe('extractPathsFromSitemap', () => {
  it('returns deduped pathnames', () => {
    const xml = '<urlset><url><loc>https://a.com/event/1</loc></url><url><loc>https://a.com/event/1/</loc></url><url><loc>https://a.com/artist/x</loc></url><loc>bad</loc></urlset>';
    expect(extractPathsFromSitemap(xml)).toEqual(['/event/1', '/artist/x']);
  });
});

describe('buildPageHtml', () => {
  it('injects event SEO and keeps asset tags', async () => {
    const f = vi.fn().mockResolvedValue(json(SEO));
    const html = await buildPageHtml('/event/omer', SHELL, { api: 'https://api', fetchImpl: f, retries: 0 });
    expect(f.mock.calls[0][0]).toBe('https://api/api/users/events/omer/seo/');
    expect(html).toContain('<title>כרטיסים לעומר אדם');
    expect(html).toContain('rel="canonical" href="https://www.tradetix.co.il/event/omer"');
    expect(html).toContain('application/ld+json');
    expect(html).toContain('src="/assets/index-abc.js"');
  });
  it('skips on 404, error and canonical mismatch', async () => {
    const opts = (f) => ({ api: 'https://api', fetchImpl: f, retries: 0 });
    expect(await buildPageHtml('/event/x', SHELL, opts(vi.fn().mockResolvedValue(json({}, 404))))).toBeNull();
    expect(await buildPageHtml('/event/x', SHELL, opts(vi.fn().mockRejectedValue(new Error('net'))))).toBeNull();
    expect(await buildPageHtml('/event/123', SHELL, opts(vi.fn().mockResolvedValue(json(SEO))))).toBeNull();
  });
  it('builds static pages without fetching', async () => {
    const f = vi.fn();
    const html = await buildPageHtml('/faq', SHELL, { api: 'https://api', fetchImpl: f });
    expect(html).toContain('<title>');
    expect(f).not.toHaveBeenCalled();
  });
});

describe('prerender', () => {
  it('writes files, never touches dist/index.html, never throws on API failure', async () => {
    const dist = await mkdtemp(path.join(os.tmpdir(), 'prerender-'));
    await writeFile(path.join(dist, 'index.html'), SHELL);
    const f = vi.fn(async (url) => {
      if (url.endsWith('/sitemap.xml')) return { ok: true, status: 200, text: async () => '<urlset><loc>https://a.com/</loc><loc>https://a.com/event/omer</loc><loc>https://a.com/event/..%2Fx</loc></urlset>' };
      return json(SEO);
    });
    const log = { log() {}, warn() {} };
    const stats = await prerender({ dist, api: 'https://api', fetchImpl: f, log, timeoutMs: 100 });
    expect(stats.generated).toBeGreaterThan(1);
    expect(await readFile(path.join(dist, 'event/omer/index.html'), 'utf8')).toContain('כרטיסים לעומר אדם');
    expect(await readFile(path.join(dist, 'index.html'), 'utf8')).toBe(SHELL);
    await expect(stat(path.join(dist, 'x'))).rejects.toThrow();

    const down = vi.fn().mockRejectedValue(new Error('down'));
    const s2 = await prerender({ dist, api: 'https://api', fetchImpl: down, log, timeoutMs: 50 });
    expect(s2.generated).toBeGreaterThan(0); // static pages still work
    await mkdir(dist, { recursive: true });
  });
});
