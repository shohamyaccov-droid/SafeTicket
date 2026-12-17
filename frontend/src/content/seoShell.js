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
    const lastmodTag = lastmod ? `\n    <lastmod>${lastmod}</lastmod>` : '';
    body = body.replace(
      '</urlset>',
      `  <url>\n    <loc>${esc(loc)}</loc>${lastmodTag}\n    <changefreq>weekly</changefreq>\n  </url>\n</urlset>`,
    );
  }
  return body;
}

function escHtml(value) {
  return escAttr(value);
}

/** Matches every <title …>…</title>, including index.html's <title data-rh="true">. */
const TITLE_TAG_RE = /<title[^>]*>[\s\S]*?<\/title>/gi;

/** Replace the first <title> in place (keeps it after <meta charset>) and drop any others. */
export function replaceTitle(html, title) {
  const tag = `<title>${escHtml(title)}</title>`;
  let seen = 0;
  const out = String(html).replace(TITLE_TAG_RE, () => (seen++ === 0 ? tag : ''));
  return seen ? out : out.replace(/<\/head>/i, `${tag}</head>`);
}

/**
 * Inject crawler-visible <title>, meta, canonical, Open Graph and JSON-LD into index.html.
 * opts.robots overrides the robots directive (e.g. "noindex, follow" for 404s).
 */
export function injectSeo(html, seo, origin, opts = {}) {
  const base = String(origin || '').replace(/\/$/, '');
  const rawTitle = seo.seo_title || 'TradeTix';
  const title = escHtml(rawTitle);
  const description = escHtml(seo.seo_description || '');
  // Always the public www origin, even if the backend is configured with another host.
  const canonical = escHtml(seo.canonical_url ? seo.canonical_url.replace(/^https?:\/\/[^/]+/i, base) : '');
  const ogImage = escHtml(seo.og_image || `${base}/og-share.png?v=2`);
  const robots = escHtml(opts.robots || 'index, follow');
  const scripts = [];
  const pushLd = (data, id) => {
    if (!data) return;
    scripts.push(`<script type="application/ld+json" id="${id}">${JSON.stringify(data).replace(/</g, '\\u003c')}</script>`);
  };
  pushLd(seo.json_ld || {}, 'tradetix-jsonld');
  pushLd(seo.breadcrumb_json_ld, 'tradetix-breadcrumb-jsonld');
  const extra = Array.isArray(seo.extra_json_ld) ? seo.extra_json_ld : seo.extra_json_ld ? [seo.extra_json_ld] : [];
  extra.forEach((node, index) => pushLd(node, `tradetix-extra-jsonld-${index}`));
  const crawlerHtml = String(seo.crawler_html || '').trim();

  let out = replaceTitle(html, rawTitle);
  out = out
    .replace(/<meta\s+name=["']description["'][^>]*>/gi, '')
    .replace(/<meta\s+name=["']robots["'][^>]*>/gi, '')
    .replace(/<link\s+rel=["']canonical["'][^>]*>/gi, '')
    .replace(/<meta\s+property=["']og:[^"']+["'][^>]*>/gi, '')
    .replace(/<meta\s+name=["']twitter:[^"']+["'][^>]*>/gi, '');

  const block = `
    <!-- TradeTix SEO (Node inject; crawler-visible) -->
    <meta name="robots" content="${robots}" />
    <meta name="description" content="${description}" />
    ${canonical ? `<link rel="canonical" href="${canonical}" />` : ''}
    <meta property="og:type" content="website" />
    <meta property="og:site_name" content="TradeTix" />
    <meta property="og:locale" content="he_IL" />
    <meta property="og:title" content="${title}" />
    <meta property="og:description" content="${description}" />
    ${canonical ? `<meta property="og:url" content="${canonical}" />` : ''}
    <meta property="og:image" content="${ogImage}" />
    <meta name="twitter:card" content="summary_large_image" />
    <meta name="twitter:title" content="${title}" />
    <meta name="twitter:description" content="${description}" />
    <meta name="twitter:image" content="${ogImage}" />
    ${scripts.join('\n    ')}
  `;
  out = out.replace(/<\/head>/i, `${block}</head>`);
  if (crawlerHtml) {
    return out.replace('<div id="root"></div>', `<div id="root">${crawlerHtml}</div>`);
  }
  const noscript = `<noscript><article><h1>${title}</h1><p>${description}</p></article></noscript>`;
  return out.replace('<div id="root"></div>', `<div id="root"></div>${noscript}`);
}

/** Replace (or add) the robots meta, e.g. noindex for soft-404 / unknown routes. */
export function setRobots(html, content) {
  const tag = `<meta name="robots" content="${escAttr(content)}" />`;
  return String(html).replace(/<meta\s+name=["']robots["'][^>]*>/gi, '').replace(/<\/head>/i, `${tag}</head>`);
}

/**
 * SPA routes declared in src/App.jsx (<Route path=…>). Anything else renders NotFoundPage,
 * so the shell marks it noindex. Keep in sync when adding routes (test guards this).
 */
export const KNOWN_SPA_ROUTE_PATTERNS = [
  '/',
  '/artist/:p',
  '/event/:p',
  '/event-group/:p',
  '/ticket/:p',
  '/login',
  '/register',
  '/forgot-password',
  '/reset-password/:p/:p',
  '/sell',
  '/sell/new',
  '/profile',
  '/profile/wallet',
  '/dashboard',
  '/admin-dashboard',
  '/admin-panel/offers',
  '/admin-panel/payouts',
  '/admin-panel',
  '/admin/verification',
  '/today',
  '/last-minute',
  '/venues',
  '/venues/:p',
  '/faq',
  '/how-it-works',
  '/how-to-sell',
  '/safe-ticket-buying-guide',
  '/facebook-vs-tradetix',
  '/contact',
  '/terms',
  '/privacy',
  '/refunds',
  '/cancel-transaction',
  '/about',
  '/buyer-guarantee',
  '/buyer-protection',
  '/accessibility',
  '/checkout/payme/success',
  '/checkout/cancel',
  '/checkout/payme/failure',
];

const KNOWN_ROUTE_RES = KNOWN_SPA_ROUTE_PATTERNS.map(
  (pattern) => new RegExp(`^${pattern.replace(/:p/g, '[^/]+')}$`),
);

export function isKnownSpaRoute(pathname) {
  const p = normalizePath(pathname);
  return KNOWN_ROUTE_RES.some((re) => re.test(p));
}

/**
 * Path to 301 to when the SEO payload's canonical_path differs from the requested path
 * (legacy Hebrew slug, numeric id, trailing slash…). Returns null when already canonical.
 */
export function canonicalRedirectPath(requestPath, canonicalPath) {
  const target = String(canonicalPath || '').trim();
  if (!target.startsWith('/') || target.startsWith('//')) return null;
  let current = normalizePath(requestPath);
  let wanted = normalizePath(target);
  try {
    current = decodeURIComponent(current);
  } catch {
    /* keep raw */
  }
  try {
    wanted = decodeURIComponent(wanted);
  } catch {
    /* keep raw */
  }
  if (current === wanted) return null;
  return encodeURI(wanted);
}

/**
 * GET JSON with a per-attempt timeout and retries (default: 4s, one retry).
 * Resolves { status, data } — status 0 means network failure/timeout on every attempt.
 * 4xx answers are final (no retry); 5xx and network errors are retried.
 */
export async function fetchJsonWithRetry(url, { fetchImpl = globalThis.fetch, timeoutMs = 4000, retries = 1, label = 'seo' } = {}) {
  let last = { status: 0, data: null };
  for (let attempt = 0; attempt <= retries; attempt += 1) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    try {
      const response = await fetchImpl(url, { headers: { Accept: 'application/json' }, signal: controller.signal });
      if (response.ok) {
        return { status: response.status, data: await response.json() };
      }
      last = { status: response.status, data: null };
      if (response.status < 500) return last;
      console.warn(`[seo-server] ${label} fetch HTTP ${response.status} (attempt ${attempt + 1})`);
    } catch (err) {
      last = { status: 0, data: null };
      console.warn(`[seo-server] ${label} fetch failed (attempt ${attempt + 1}):`, err?.name === 'AbortError' ? `timeout ${timeoutMs}ms` : err?.message || err);
    } finally {
      clearTimeout(timer);
    }
  }
  return last;
}

/** Response headers for every HTML/asset response from seo-server. */
export const SECURITY_HEADERS = {
  'X-Frame-Options': 'SAMEORIGIN',
  // Only frame-ancestors here; the full CSP lives in index.html's <meta http-equiv>
  // (frame-ancestors is ignored in a meta CSP, so it must be a header).
  'Content-Security-Policy': "frame-ancestors 'self'",
  'Strict-Transport-Security': 'max-age=31536000; includeSubDomains',
  'X-Content-Type-Options': 'nosniff',
  'Referrer-Policy': 'strict-origin-when-cross-origin',
};
