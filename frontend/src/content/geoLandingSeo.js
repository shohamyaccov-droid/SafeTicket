import { GEO_VENUES, venueBySlug } from '../data/venuesGeo.js';
import { ogShareImageUrl } from '../utils/publicSite.js';
import { buildOrganizationJsonLd, buildWebSiteJsonLd } from '../config/geoConfig.js';
import { eventHref } from '../utils/eventSeo.js';

export const TODAY_PAGE = {
  path: '/today',
  title: 'הופעות ואירועים היום בישראל — כרטיסים זמינים | TradeTix',
  h1: 'הופעות ואירועים היום בישראל',
  description:
    'כרטיסים יד שנייה להופעות ולאירועים שמתקיימים היום בישראל. מסירה דיגיטלית מיד אחרי התשלום, החזקת הכסף עד 36 שעות, ו-0% עמלה למוכר.',
  intro:
    'בעמוד הזה מופיעים אירועים שתאריכם היום לפי שעון ישראל ושיש להם מודעות פעילות ב-TradeTix. הכרטיס נשלח דיגיטלית מיד אחרי אישור התשלום, הכסף מוחזק אצלנו ומשוחרר למוכר 36 שעות לאחר תום האירוע, בכפוף לתקינות הכרטיס ולהיעדר תלונה מבוססת, ומוכרים לא משלמים עמלת פלטפורמה.',
};

export const LAST_MINUTE_PAGE = {
  path: '/last-minute',
  title: 'כרטיסים של הדקה ה-90 — הופעות ואירועים ב-72 השעות הקרובות | TradeTix',
  h1: 'כרטיסים של הדקה ה-90',
  description:
    'הופעות ואירועים שמתחילים ב-72 השעות הקרובות, עם כרטיס דיגיטלי מיידי והחזקת הכסף עד 36 שעות אחרי האירוע.',
  intro:
    'הדקה ה-90 ב-TradeTix היא אירועים שההתחלה שלהם בתוך 72 השעות הקרובות. הכרטיס מגיע דיגיטלית מיד אחרי התשלום, והכסף מוחזק אצלנו ומשוחרר למוכר 36 שעות לאחר תום האירוע, בכפוף לתקינות הכרטיס ולהיעדר תלונה מבוססת.',
  faqs: [
    {
      question: 'האם בטוח לקנות כרטיס דיגיטלי כמה שעות לפני ההופעה?',
      answer:
        'התשלום מוחזק אצלנו עד 36 שעות אחרי תום האירוע. אם הכרטיס לא תקין אפשר לפתוח פנייה, והמוכר לא מקבל את הכסף לפני שהחלון הזה עובר בלי תלונה מבוססת.',
    },
    {
      question: 'מתי הכרטיס מגיע?',
      answer: 'אחרי אישור התשלום הכרטיס נשלח דיגיטלית למייל ולאזור האישי. אין המתנה למשלוח פיזי.',
    },
    {
      question: 'איך מבדילים בין שני ימים של אותו אמן?',
      answer: 'במופע של יום אחד מוצג התאריך עצמו, למשל 06.12, ולא ספירת ימים.',
    },
  ],
};

export const VENUES_INDEX = {
  path: '/venues',
  title: 'אולמות והיכלים בישראל — כרטיסים יד שנייה | TradeTix',
  h1: 'אולמות והיכלים',
  description:
    'כרטיסים יד שנייה לפיס ארנה, היכל מנורה מבטחים, פארק הירקון, אמפי קיסריה, בלומפילד ולייב פארק.',
  intro:
    'בחרו אולם כדי לראות את האירועים שרשומים אליו עכשיו ב-TradeTix. כל כרטיס נמסר דיגיטלית, והתשלום נשמר בהחזקת הכסף 36 שעות אחרי תום האירוע.',
};

function faqJsonLd(faqs) {
  return {
    '@context': 'https://schema.org',
    '@type': 'FAQPage',
    mainEntity: (faqs || []).map((item) => ({
      '@type': 'Question',
      name: item.question,
      acceptedAnswer: { '@type': 'Answer', text: item.answer },
    })),
  };
}

export function itemListJsonLd(events, origin) {
  const base = String(origin || '').replace(/\/$/, '');
  return {
    '@context': 'https://schema.org',
    '@type': 'ItemList',
    itemListElement: (events || []).slice(0, 50).map((event, index) => ({
      '@type': 'ListItem',
      position: index + 1,
      name: event.name || 'אירוע',
      url: `${base}${eventHref(event)}`,
    })),
  };
}

export function placeJsonLd(venue, origin) {
  const base = String(origin || '').replace(/\/$/, '');
  return {
    '@context': 'https://schema.org',
    '@type': 'Place',
    name: venue.name,
    url: `${base}/venues/${venue.slug}`,
    address: {
      '@type': 'PostalAddress',
      addressLocality: venue.city,
      addressCountry: 'IL',
    },
  };
}

function crawlerArticle(title, intro, faqs = []) {
  const blocks = (faqs || [])
    .map((item) => `<section><h2>${item.question}</h2><p>${item.answer}</p></section>`)
    .join('');
  return `<article class="seo-crawler-snapshot"><h1>${title}</h1><p>${intro}</p>${blocks}</article>`;
}

export function geoLandingSeo(pathname, origin) {
  const path = pathname === '' ? '/' : pathname.startsWith('/') ? pathname : `/${pathname}`;
  const base = String(origin || 'https://www.tradetix.co.il').replace(/\/$/, '');
  if (path === '/today') {
    return {
      seo_title: TODAY_PAGE.title,
      seo_description: TODAY_PAGE.description,
      canonical_url: `${base}/today`,
      og_image: ogShareImageUrl(base),
      json_ld: faqJsonLd([
        {
          question: 'אילו אירועים מופיעים היום?',
          answer: TODAY_PAGE.intro,
        },
      ]),
      crawler_html: crawlerArticle(TODAY_PAGE.h1, TODAY_PAGE.intro),
      crumb: 'הופעות היום',
    };
  }
  if (path === '/last-minute') {
    return {
      seo_title: LAST_MINUTE_PAGE.title,
      seo_description: LAST_MINUTE_PAGE.description,
      canonical_url: `${base}/last-minute`,
      og_image: ogShareImageUrl(base),
      json_ld: faqJsonLd(LAST_MINUTE_PAGE.faqs),
      crawler_html: crawlerArticle(LAST_MINUTE_PAGE.h1, LAST_MINUTE_PAGE.intro, LAST_MINUTE_PAGE.faqs),
      crumb: 'הדקה ה-90',
    };
  }
  if (path === '/venues') {
    const names = GEO_VENUES.map((venue) => venue.name).join(', ');
    return {
      seo_title: VENUES_INDEX.title,
      seo_description: VENUES_INDEX.description,
      canonical_url: `${base}/venues`,
      og_image: ogShareImageUrl(base),
      json_ld: {
        '@context': 'https://schema.org',
        '@type': 'ItemList',
        itemListElement: GEO_VENUES.map((venue, index) => ({
          '@type': 'ListItem',
          position: index + 1,
          name: venue.name,
          url: `${base}/venues/${venue.slug}`,
        })),
      },
      crawler_html: crawlerArticle(VENUES_INDEX.h1, `${VENUES_INDEX.intro} ${names}.`),
      crumb: 'אולמות והיכלים',
    };
  }
  if (path.startsWith('/venues/')) {
    const venue = venueBySlug(path.slice('/venues/'.length));
    if (!venue) return null;
    return {
      seo_title: `כרטיסים ל${venue.name} | TradeTix`,
      seo_description: venue.overview,
      canonical_url: `${base}/venues/${venue.slug}`,
      og_image: ogShareImageUrl(base),
      json_ld: placeJsonLd(venue, base),
      extra_json_ld: [faqJsonLd(venue.faqs)],
      crawler_html: crawlerArticle(venue.name, `${venue.overview} ${venue.tips}`, venue.faqs),
      crumb: venue.name,
    };
  }
  return null;
}

export { buildOrganizationJsonLd, buildWebSiteJsonLd };
