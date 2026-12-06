/** Public GEO and reputation links. Legal constants stay in legalConfig.js. */
export const SITE_URL = 'https://www.tradetix.co.il';
export const TRUSTPILOT_PROFILE_URL = 'https://www.trustpilot.com/review/tradetix.co.il';
export const TRUSTPILOT_EVALUATE_URL = 'https://www.trustpilot.com/evaluate/tradetix.co.il';

/** Empty until a Google Business Profile review link exists. Activate via this constant. */
export const GOOGLE_BUSINESS_REVIEW_URL = '';

/** Official profiles only. WhatsApp support is not a social profile. */
export const SOCIAL_SAME_AS = [TRUSTPILOT_PROFILE_URL, GOOGLE_BUSINESS_REVIEW_URL].filter(Boolean);

export function buildOrganizationJsonLd(origin) {
  const base = String(origin || SITE_URL).replace(/\/$/, '');
  return {
    '@context': 'https://schema.org',
    '@type': 'Organization',
    name: 'TradeTix',
    url: `${base}/`,
    logo: `${base}/icon-512.png`,
    email: 'tradetix.support@gmail.com',
    sameAs: SOCIAL_SAME_AS,
    contactPoint: {
      '@type': 'ContactPoint',
      contactType: 'customer support',
      email: 'tradetix.support@gmail.com',
      availableLanguage: ['Hebrew', 'he'],
    },
  };
}
