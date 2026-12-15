import { describe, it, expect } from 'vitest';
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
