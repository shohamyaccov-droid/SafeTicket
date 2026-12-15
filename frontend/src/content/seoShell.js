/** Pure helpers for seo-server.mjs (kept separate so they can be unit-tested). */

const PRIVATE_PREFIXES = [
  '/checkout',
  '/dashboard',
  '/my-tickets',
  '/profile',
  '/account',
  '/sell',
  '/login',
  '/register',
  '/payment',
  '/payments',
  '/payment-success',
  '/payment-failed',
];

/** Routes that must never be indexed (private / transactional). /sell/new stays public. */
export function isPrivatePath(pathname) {
  const p = normalizePath(pathname);
  if (p === '/sell/new') return false;
  return PRIVATE_PREFIXES.some((prefix) => p === prefix || p.startsWith(`${prefix}/`) || (prefix === '/payment' && p.startsWith('/payment-')));
}

export function normalizePath(pathname) {
  let p = String(pathname || '/').split('?')[0].split('#')[0] || '/';
  if (!p.startsWith('/')) p = `/${p}`;
  if (p.length > 1) p = p.replace(/\/+$/, '') || '/';
  return p;
}

export function selfCanonicalUrl(origin, pathname) {
  const base = String(origin || '').replace(/\/$/, '');
  const p = normalizePath(pathname);
  return p === '/' ? `${base}/` : `${base}${encodeURI(decodeURI(p))}`;
}

function escAttr(value) {
  return String(value ?? '').replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

/**
 * Replace the homepage canonical/og:url/robots baked into index.html with
 * self-referential values for the requested route.
 */
export function applySelfCanonical(html, origin, pathname) {
  const url = escAttr(selfCanonicalUrl(origin, pathname));
  const robots = isPrivatePath(pathname) ? 'noindex, nofollow' : 'index, follow';
  let out = String(html)
    .replace(/<link\s+rel=["']canonical["'][^>]*>/gi, '')
    .replace(/<meta\s+property=["']og:url["'][^>]*>/gi, '')
    .replace(/<meta\s+name=["']robots["'][^>]*>/gi, '');
  const block = `<meta name="robots" content="${robots}" /><link rel="canonical" href="${url}" /><meta property="og:url" content="${url}" />`;
  return out.replace(/<\/head>/i, `${block}</head>`);
}

/** Dedupe key: treat apex and www as the same host. */
export function sitemapLocKey(loc) {
  return String(loc).trim().replace(/^(https?:\/\/)www\./i, '$1').replace(/\/$/, '');
}

export function withStaticSitemapUrls(xml, paths, origin, lastmod, esc = (s) => s) {
  const base = String(origin).replace(/\/$/, '');
  const present = new Set(
    [...String(xml).matchAll(/<loc>\s*([^<]+?)\s*<\/loc>/gi)].map((m) => sitemapLocKey(m[1])),
  );
  let body = xml;
  for (const pathname of paths) {
    const loc = pathname === '/' ? `${base}/` : `${base}${pathname}`;
    const key = sitemapLocKey(loc);
    if (present.has(key)) continue;
    present.add(key);
    body = body.replace(
      '</urlset>',
      `  <url>\n    <loc>${esc(loc)}</loc>\n    <lastmod>${lastmod}</lastmod>\n    <changefreq>weekly</changefreq>\n  </url>\n</urlset>`,
    );
  }
  return body;
}
