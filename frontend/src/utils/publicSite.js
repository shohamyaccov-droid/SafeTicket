/** Production origin for canonical / Open Graph URLs (never Render staging). The apex host 301-redirects to www. */
export const PUBLIC_SITE_ORIGIN = 'https://www.tradetix.co.il';

/** Bump when og-share.png changes so WhatsApp, Facebook, and Reddit refetch it. */
export const OG_SHARE_IMAGE_PATH = '/og-share.png?v=2';

export function ogShareImageUrl(origin = PUBLIC_SITE_ORIGIN) {
  const base = String(origin || PUBLIC_SITE_ORIGIN).replace(/\/$/, '');
  return `${base}${OG_SHARE_IMAGE_PATH}`;
}

const STAGING_HOST_RE = /https?:\/\/safeticket-web\.onrender\.com/i;
const APEX_HOST_RE = /https?:\/\/tradetix\.co\.il/i;

/**
 * Normalize any absolute URL so crawlers always see the production www domain.
 */
export function toPublicAbsoluteUrl(urlOrPath) {
  const raw = String(urlOrPath || '').trim();
  if (!raw) return PUBLIC_SITE_ORIGIN + '/';
  if (raw.startsWith('/')) {
    return `${PUBLIC_SITE_ORIGIN}${raw}`;
  }
  return raw
    .replace(STAGING_HOST_RE, PUBLIC_SITE_ORIGIN)
    .replace(APEX_HOST_RE, PUBLIC_SITE_ORIGIN);
}
