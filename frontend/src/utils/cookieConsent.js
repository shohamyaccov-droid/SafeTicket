import {
  COOKIE_CONSENT_KEY,
  GA4_MEASUREMENT_ID,
  STRICT_COOKIE_OPT_IN,
} from '../config/legalConfig';

export function readCookieConsent() {
  try {
    return localStorage.getItem(COOKIE_CONSENT_KEY);
  } catch {
    return null;
  }
}

export function nonEssentialAllowed(value = readCookieConsent()) {
  if (value === 'essential_only') return false;
  if (STRICT_COOKIE_OPT_IN && value !== 'accepted') return false;
  return true;
}

export function applyCookieConsent(value) {
  if (typeof window === 'undefined') return;
  const allow = nonEssentialAllowed(value);
  window[`ga-disable-${GA4_MEASUREMENT_ID}`] = !allow;
  const consent = allow
    ? { ad_storage: 'granted', analytics_storage: 'granted', ad_user_data: 'granted', ad_personalization: 'granted' }
    : { ad_storage: 'denied', analytics_storage: 'denied', ad_user_data: 'denied', ad_personalization: 'denied' };
  if (typeof window.gtag === 'function') {
    window.gtag('consent', 'update', consent);
  }
  if (!allow && typeof window.fbq === 'function') {
    window.fbq('consent', 'revoke');
  }
  const posthog = window.posthog;
  if (posthog) {
    if (allow && typeof posthog.opt_in_capturing === 'function') posthog.opt_in_capturing();
    if (!allow && typeof posthog.opt_out_capturing === 'function') posthog.opt_out_capturing();
  }
}

export function writeCookieConsent(value) {
  try {
    localStorage.setItem(COOKIE_CONSENT_KEY, value);
  } catch {
    /* private mode */
  }
  applyCookieConsent(value);
  window.dispatchEvent(new CustomEvent('tradetix-cookie-consent', { detail: value }));
}

export function openCookieSettings() {
  window.dispatchEvent(new Event('tradetix-open-cookie-settings'));
}
