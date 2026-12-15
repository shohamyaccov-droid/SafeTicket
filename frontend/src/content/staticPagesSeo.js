import { createRequire } from 'module';
import { ogShareImageUrl } from '../utils/publicSite.js';
import { DEFAULT_SITE_DESCRIPTION, DEFAULT_SITE_TITLE } from '../utils/siteSeo.js';
import { buildHowItWorksCrawlerHtml, buildHowToJsonLd } from './howItWorksRender.js';
import { buildOrganizationJsonLd, buildWebSiteJsonLd, geoLandingSeo } from './geoLandingSeo.js';

const require = createRequire(import.meta.url);
const howItWorks = require('./how-it-works.json');
const howToSell = require('./how-to-sell.json');
const faqCrawler = require('./faq-crawler.json');
const staticPageMeta = require('./static-page-meta.json');
const geoAnswers = require('./geo-answers.json');
const safeBuyingGuide = require('./safe-ticket-buying-guide.json');
const facebookGuide = require('./facebook-vs-tradetix.json');
const quotableFacts = require('./quotable-facts.json');

function breadcrumbJsonLd(origin, route, name) {
  const items = [{ name: 'דף הבית', path: '/' }];
  if (route !== '/') items.push({ name, path: route });
  return {
    '@context': 'https://schema.org',
    '@type': 'BreadcrumbList',
    itemListElement: items.map((item, index) => ({
      '@type': 'ListItem',
      position: index + 1,
      name: item.name,
      item: item.path === '/' ? `${origin}/` : `${origin}${item.path}`,
    })),
  };
}

function escapeHtml(value) {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/"/g, '&quot;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
}

function quotableFactsHtml(heading) {
  const title = heading || quotableFacts.heading;
  const rows = (quotableFacts.items || [])
    .map((item) => `<dt>${escapeHtml(item.term)}</dt><dd>${escapeHtml(item.detail)}</dd>`)
    .join('');
  return `<section><h2>${escapeHtml(title)}</h2><dl>${rows}</dl></section>`;
}

function buildFaqCrawlerHtml(page = faqCrawler) {
  const items = (page.items || [])
    .map(
      (item) =>
        `<section><h2>${escapeHtml(item.question)}</h2><p>${escapeHtml(item.answer)}</p></section>`,
    )
    .join('');
  return (
    `<article class="seo-crawler-snapshot">` +
    `<h1>${escapeHtml(page.h1)}</h1>` +
    `<p>${escapeHtml(page.intro)}</p>` +
    items +
    `</article>`
  );
}

function buildHowToSellFaqJsonLd(page = howToSell) {
  return {
    '@context': 'https://schema.org',
    '@type': 'FAQPage',
    mainEntity: (page.faqs || []).map((item) => ({
      '@type': 'Question',
      name: item.question,
      acceptedAnswer: { '@type': 'Answer', text: item.answer },
    })),
  };
}

function buildHowToSellCrawlerHtml(page = howToSell) {
  const steps = (page.steps || [])
    .map((step) => `<li><strong>${escapeHtml(step.name)}</strong> ${escapeHtml(step.text)}</li>`)
    .join('');
  const faqs = (page.faqs || [])
    .map(
      (item) =>
        `<section><h2>${escapeHtml(item.question)}</h2><p>${escapeHtml(item.answer)}</p></section>`,
    )
    .join('');
  return (
    `<article class="seo-crawler-snapshot">` +
    `<h1>${escapeHtml(page.h1)}</h1>` +
    `<p>${escapeHtml(page.intro)}</p>` +
    `<section><h2>${escapeHtml(page.steps_h2)}</h2>` +
    `<p>${escapeHtml(page.steps_lead)}</p>` +
    `<ol>${steps}</ol></section>` +
    faqs +
    `</article>`
  );
}

function buildFaqJsonLd(page = faqCrawler) {
  return {
    '@context': 'https://schema.org',
    '@type': 'FAQPage',
    mainEntity: (page.items || []).map((item) => ({
      '@type': 'Question',
      name: item.question,
      acceptedAnswer: { '@type': 'Answer', text: item.answer },
    })),
  };
}

function buildGeoFaqJsonLd(items = geoAnswers.items) {
  return {
    '@context': 'https://schema.org',
    '@type': 'FAQPage',
    mainEntity: (items || []).map((item) => ({
      '@type': 'Question',
      name: item.question,
      acceptedAnswer: { '@type': 'Answer', text: item.answer },
    })),
  };
}

function buildGuideCrawlerHtml(page) {
  const sections = (page.sections || [])
    .map((section) => {
      const paragraphs = (section.paragraphs || [])
        .map((paragraph) => `<p>${escapeHtml(paragraph)}</p>`)
        .join('');
      const items = (section.items || []).map((item) => `<li>${escapeHtml(item)}</li>`).join('');
      const list = items ? `<ul>${items}</ul>` : '';
      return `<section><h2>${escapeHtml(section.h2)}</h2>${paragraphs}${list}</section>`;
    })
    .join('');
  const rows = page.comparison?.rows || [];
  const table = rows.length
    ? `<table><caption>${escapeHtml(page.comparison.caption)}</caption><thead><tr><th>נושא</th><th>קבוצות פייסבוק</th><th>TradeTix</th></tr></thead><tbody>${rows
        .map(
          (row) =>
            `<tr><th>${escapeHtml(row.topic)}</th><td>${escapeHtml(row.facebook)}</td><td>${escapeHtml(row.tradetix)}</td></tr>`,
        )
        .join('')}</tbody></table>`
    : '';
  const faqs = (page.faqs || [])
    .map(
      (item) =>
        `<section><h2>${escapeHtml(item.question)}</h2><p>${escapeHtml(item.answer)}</p></section>`,
    )
    .join('');
  return (
    `<article class="seo-crawler-snapshot">` +
    `<h1>${escapeHtml(page.h1)}</h1>` +
    `<p>${escapeHtml(page.intro)}</p>` +
    sections +
    table +
    faqs +
    `</article>`
  );
}

function buildGuideSeo(page, origin) {
  return withBreadcrumb(
    {
      seo_title: page.title,
      seo_description: page.description,
      canonical_url: `${origin}${page.path}`,
      og_image: ogShareImageUrl(origin),
      json_ld: buildGeoFaqJsonLd(page.faqs),
      crawler_html: buildGuideCrawlerHtml(page),
    },
    origin,
    page.path,
    page.h1,
  );
}

function buildHomeOrganizationJsonLd(origin) {
  return buildOrganizationJsonLd(origin);
}

function buildHomeCrawlerHtml() {
  return (
    `<article class="seo-crawler-snapshot">` +
    `<h1>${escapeHtml(DEFAULT_SITE_TITLE)}</h1>` +
    `<p>${escapeHtml(DEFAULT_SITE_DESCRIPTION)}</p>` +
    `<p>TradeTix היא זירת מסחר בטוחה לכרטיסים יד שנייה בישראל. קנייה ומכירה עם תשלום מאובטח והגנה על הכסף.</p>` +
    `<ol><li>בחירת כרטיס ומושב ותשלום מאובטח</li><li>קבלת הכרטיס דיגיטלית מיד</li><li>הכסף עובר למוכר 36 שעות אחרי תום האירוע</li></ol>` +
    `</article>`
  );
}

function withBreadcrumb(payload, origin, path, name) {
  return { ...payload, breadcrumb_json_ld: breadcrumbJsonLd(origin, path, name) };
}

export function getStaticPageSeo(pathname, origin) {
  const path = pathname === '' ? '/' : pathname.startsWith('/') ? pathname : `/${pathname}`;
  const base = String(origin || 'https://www.tradetix.co.il').replace(/\/$/, '');
  const geo = geoLandingSeo(path, base);
  if (geo) {
    return withBreadcrumb(
      {
        seo_title: geo.seo_title,
        seo_description: geo.seo_description,
        canonical_url: geo.canonical_url,
        og_image: geo.og_image,
        json_ld: geo.json_ld,
        extra_json_ld: geo.extra_json_ld,
        crawler_html: geo.crawler_html,
      },
      base,
      path,
      geo.crumb,
    );
  }
  if (path === '/how-it-works') {
    return withBreadcrumb(
      {
        seo_title: howItWorks.h1,
        seo_description: howItWorks.description,
        canonical_url: `${base}/how-it-works`,
        og_image: ogShareImageUrl(base),
        json_ld: buildHowToJsonLd(howItWorks),
        extra_json_ld: [buildGeoFaqJsonLd(geoAnswers.items)],
        crawler_html: buildHowItWorksCrawlerHtml(
          { ...howItWorks, answers: geoAnswers.items },
          quotableFactsHtml(),
        ),
      },
      base,
      path,
      'איך זה עובד',
    );
  }
  if (path === '/how-to-sell') {
    return withBreadcrumb(
      {
        seo_title: howToSell.title,
        seo_description: howToSell.description,
        canonical_url: `${base}/how-to-sell`,
        og_image: ogShareImageUrl(base),
        json_ld: buildHowToSellFaqJsonLd(howToSell),
        crawler_html: buildHowToSellCrawlerHtml(howToSell),
      },
      base,
      path,
      'איך למכור כרטיס',
    );
  }
  if (path === '/faq') {
    return withBreadcrumb(
      {
        seo_title: faqCrawler.title,
        seo_description: faqCrawler.description,
        canonical_url: `${base}/faq`,
        og_image: ogShareImageUrl(base),
        json_ld: buildFaqJsonLd(faqCrawler),
        crawler_html: buildFaqCrawlerHtml(faqCrawler),
      },
      base,
      path,
      'שאלות ותשובות',
    );
  }
  if (path === '/') {
    return withBreadcrumb(
      {
        seo_title: DEFAULT_SITE_TITLE,
        seo_description: DEFAULT_SITE_DESCRIPTION,
        canonical_url: `${base}/`,
        og_image: ogShareImageUrl(base),
        json_ld: buildWebSiteJsonLd(base, DEFAULT_SITE_DESCRIPTION),
        extra_json_ld: [buildHomeOrganizationJsonLd(base)],
        crawler_html: buildHomeCrawlerHtml(),
      },
      base,
      path,
      'דף הבית',
    );
  }
  if (path === '/safe-ticket-buying-guide') return buildGuideSeo(safeBuyingGuide, base);
  if (path === '/facebook-vs-tradetix') return buildGuideSeo(facebookGuide, base);
  if (path === '/sell/new') {
    const meta = staticPageMeta[path] || {};
    const steps = (howToSell.steps || [])
      .map((step) => `<li><strong>${escapeHtml(step.name)}</strong> ${escapeHtml(step.text)}</li>`)
      .join('');
    const faqs = (howToSell.faqs || [])
      .map(
        (item) =>
          `<section><h2>${escapeHtml(item.question)}</h2><p>${escapeHtml(item.answer)}</p></section>`,
      )
      .join('');
    return withBreadcrumb(
      {
        seo_title: meta.title || 'מכירת כרטיס להופעה ב-0% עמלה | TradeTix',
        seo_description: meta.description || howToSell.description,
        canonical_url: `${base}/sell/new`,
        og_image: ogShareImageUrl(base),
        json_ld: buildHowToSellFaqJsonLd(howToSell),
        crawler_html:
          `<article class="seo-crawler-snapshot">` +
          `<h1>מכירת כרטיס ב-TradeTix</h1>` +
          `<p>0% עמלה למוכרים, אימות טלפון חובה, והכסף מוחזק אצלנו עד 36 שעות לאחר ההופעה.</p>` +
          `<section><h2>איך למכור כרטיס ב-3 צעדים</h2><ol>${steps}</ol></section>` +
          faqs +
          `</article>`,
      },
      base,
      path,
      'מכירת כרטיס',
    );
  }
  if (path === '/buyer-guarantee') {
    const guarantee = staticPageMeta[path] || {};
    return withBreadcrumb(
      {
        seo_title: guarantee.title,
        seo_description: guarantee.description,
        canonical_url: `${base}${path}`,
        og_image: ogShareImageUrl(base),
        json_ld: {
          '@context': 'https://schema.org',
          '@type': 'WebPage',
          name: guarantee.title,
          url: `${base}${path}`,
          description: guarantee.description,
          inLanguage: 'he-IL',
        },
        crawler_html:
          `<article class="seo-crawler-snapshot">` +
          `<h1>הגנת הקונה</h1>` +
          `<p>${escapeHtml(guarantee.description)}</p>` +
          quotableFactsHtml('תנאי ההגנה בקצרה') +
          `<section><h2>איך פותחים מחלוקת בשער האירוע?</h2>` +
          `<ol><li>דווחו בהקדם, ולא יאוחר משעה אחת אחרי סיום האירוע.</li>` +
          `<li>צרפו ראיה סבירה מהמקום: סרטון, צילום שגיאה, או אישור בכתב או בהקלטה.</li>` +
          `<li>וואטסאפ 055-7214170 או tradetix.support@gmail.com.</li></ol></section>` +
          `</article>`,
      },
      base,
      path,
      'הגנת הקונה',
    );
  }
  const meta = staticPageMeta[path];
  if (meta) {
    return withBreadcrumb(
      {
        seo_title: meta.title,
        seo_description: meta.description,
        canonical_url: `${base}${path}`,
        og_image: ogShareImageUrl(base),
        json_ld: {
          '@context': 'https://schema.org',
          '@type': 'WebPage',
          name: meta.title,
          url: `${base}${path}`,
          description: meta.description,
          inLanguage: 'he-IL',
        },
        crawler_html:
          `<article class="seo-crawler-snapshot">` +
          `<h1>${escapeHtml(meta.title)}</h1>` +
          `<p>${escapeHtml(meta.description)}</p>` +
          `</article>`,
      },
      base,
      path,
      meta.title.split('|')[0].trim(),
    );
  }
  return null;
}
