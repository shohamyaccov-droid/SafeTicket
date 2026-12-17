import { cleanup } from '@testing-library/react';
import { afterEach, beforeEach, vi } from 'vitest';
import '@testing-library/jest-dom/vitest';
import { COOKIE_CONSENT_KEY } from '../config/legalConfig';

// jsdom does not implement window.scrollTo; many pages call it on mount.
// Stub it so tests do not print "Not implemented: Window's scrollTo()" noise.
if (typeof window !== 'undefined') {
  window.scrollTo = vi.fn();
  if (typeof Element !== 'undefined' && !Element.prototype.scrollIntoView) {
    Element.prototype.scrollIntoView = vi.fn();
  }
}

// Tests must never inject real third-party tracking (Meta Pixel, Google Ads gtag, GTM).
// Default every test to "essential only" consent so ensureMetaPixel / ensureGoogleAdsTag
// bail out before creating <script src="https://..."> tags. Tests that exercise
// tracking opt in explicitly with localStorage.setItem(COOKIE_CONSENT_KEY, 'accepted').
beforeEach(() => {
  try {
    window.localStorage.setItem(COOKIE_CONSENT_KEY, 'essential_only');
  } catch {
    /* storage unavailable */
  }
});

afterEach(() => {
  cleanup();
});
