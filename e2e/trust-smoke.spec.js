// @ts-check
/**
 * Public smoke: homepage JSON-LD, event layout, legal pages, robots.txt, llms.txt.
 * API calls are proxied from the test runner so a local preview can use live catalog data.
 */
import { test, expect } from '@playwright/test';

const API_ORIGIN = (process.env.E2E_API_URL || 'https://safeticket-api.onrender.com').replace(/\/+$/, '');
const BUSINESS_MARK = 'ע.פ. 213116213';

const LEGAL_PAGES = [
  { path: '/terms', heading: /תקנון ותנאי שימוש/ },
  { path: '/privacy', heading: 'מדיניות פרטיות' },
  { path: '/buyer-protection', heading: 'הגנת הקונה' },
  { path: '/faq', heading: 'שאלות ותשובות' },
  { path: '/contact', heading: 'צור קשר' },
];

function isThirdPartyNoise(text) {
  return /googletagmanager|google-analytics|googleads|doubleclick|facebook\.net|facebook\.com|connect\.facebook|posthog|hotjar|gtm\.js/i.test(
    text || '',
  );
}

async function proxyLiveApi(page) {
  await page.route('**/api/**', async (route) => {
    const req = route.request();
    const incoming = new URL(req.url());
    if (req.method() !== 'GET') {
      await route.fulfill({ status: 204, body: '' });
      return;
    }
    if (incoming.pathname.includes('/site/trust-stats')) {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          completed_orders: { available: false },
          successful_entry: { available: false },
          verified_reviews: { available: false },
        }),
      });
      return;
    }
    const target = `${API_ORIGIN}${incoming.pathname}${incoming.search}`;
    try {
      const res = await fetch(target, { method: 'GET', headers: { Accept: 'application/json' } });
      const body = Buffer.from(await res.arrayBuffer());
      await route.fulfill({
        status: res.status,
        contentType: res.headers.get('content-type') || 'application/json',
        body,
      });
    } catch (err) {
      await route.fulfill({
        status: 503,
        contentType: 'application/json',
        body: JSON.stringify({ error: String(err) }),
      });
    }
  });
}

async function trackErrors(page) {
  const pageErrors = [];
  const consoleErrors = [];
  const httpErrors = [];
  page.on('pageerror', (err) => {
    const text = `${err.message}\n${err.stack || ''}`;
    if (!isThirdPartyNoise(text)) pageErrors.push(err.message);
  });
  page.on('console', (msg) => {
    if (msg.type() !== 'error') return;
    const where = msg.location()?.url || '';
    const text = msg.text();
    if (isThirdPartyNoise(`${where} ${text}`)) return;
    // Guest session probe: AuthContext calls GET /profile/ and a 401 means logged out.
    if (/status of 401/.test(text)) return;
    consoleErrors.push(text);
  });
  page.on('response', (res) => {
    const status = res.status();
    if (status < 400) return;
    const url = res.url();
    if (status === 401 && /\/users\/(profile\/|token\/refresh\/)/.test(url)) return;
    httpErrors.push(`${status} ${url}`);
  });
  return { pageErrors, consoleErrors, httpErrors };
}

async function overflowPx(page) {
  return page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
}

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    try {
      localStorage.setItem('tradetix_cookie_consent_v1', 'essential_only');
    } catch {
      /* ignore */
    }
  });
  await proxyLiveApi(page);
});

test('homepage loads with Organization JSON-LD and no page errors', async ({ page }) => {
  const errors = await trackErrors(page);
  const response = await page.goto('/', { waitUntil: 'domcontentloaded' });
  expect(response?.status() ?? 0).toBeLessThan(400);
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'שקיפות ונתוני אמת' })).toBeVisible();
  await expect.poll(async () =>
    page.evaluate(() =>
      [...document.querySelectorAll('script[type="application/ld+json"]')].some((el) => {
        try {
          return JSON.parse(el.textContent || '{}')['@type'] === 'Organization';
        } catch {
          return false;
        }
      }),
    ),
  ).toBe(true);
  const values = await page.locator('.trust-transparency__value').allTextContents();
  expect(values.length).toBeGreaterThan(0);
  for (const value of values) {
    expect(value.trim()).not.toBe('0');
    expect(value.trim()).not.toBe('0%');
  }
  expect(errors.pageErrors, errors.pageErrors.join('\n')).toEqual([]);
  expect(errors.consoleErrors, errors.consoleErrors.join('\n')).toEqual([]);
  expect(errors.httpErrors, errors.httpErrors.join('\n')).toEqual([]);
});

for (const viewport of [
  { width: 390, height: 844 },
  { width: 1440, height: 900 },
]) {
  test(`event page has no horizontal overflow at ${viewport.width}x${viewport.height}`, async ({ page }) => {
    const errors = await trackErrors(page);
    await page.setViewportSize(viewport);
    await page.goto('/', { waitUntil: 'domcontentloaded' });
    const eventLink = page.locator('a[href*="/event/"]').first();
    await expect(eventLink).toBeVisible({ timeout: 30_000 });
    const href = await eventLink.getAttribute('href');
    expect(href).toBeTruthy();
    await page.goto(href, { waitUntil: 'domcontentloaded' });
    await expect(page.locator('h1:visible, .event-mobile-sticky-title:visible').first()).toBeVisible({
      timeout: 30_000,
    });
    await expect.poll(async () => overflowPx(page), { timeout: 15_000 }).toBeLessThanOrEqual(1);
    expect(errors.pageErrors, errors.pageErrors.join('\n')).toEqual([]);
    expect(errors.consoleErrors, errors.consoleErrors.join('\n')).toEqual([]);
    expect(errors.httpErrors, errors.httpErrors.join('\n')).toEqual([]);
  });
}

for (const legal of LEGAL_PAGES) {
  test(`${legal.path} renders with business id ${'213116213'}`, async ({ page }) => {
    const errors = await trackErrors(page);
    await page.setViewportSize({ width: 390, height: 844 });
    const response = await page.goto(legal.path, { waitUntil: 'domcontentloaded' });
    expect(response?.status() ?? 0).toBeLessThan(400);
    await expect(page.getByRole('heading', { level: 1, name: legal.heading })).toBeVisible();
    await expect(page.locator('body')).toContainText(BUSINESS_MARK);
    if (legal.path === '/buyer-protection') {
      await expect(page.getByRole('heading', { name: 'שקיפות ונתוני אמת' })).toBeVisible();
    }
    await expect.poll(async () => overflowPx(page)).toBeLessThanOrEqual(1);
    expect(errors.pageErrors, errors.pageErrors.join('\n')).toEqual([]);
    expect(errors.consoleErrors, errors.consoleErrors.join('\n')).toEqual([]);
    expect(errors.httpErrors, errors.httpErrors.join('\n')).toEqual([]);
  });
}

test('robots.txt and llms.txt are reachable', async ({ page }) => {
  const robots = await page.request.get('/robots.txt');
  expect(robots.status()).toBe(200);
  const robotsBody = await robots.text();
  expect(robotsBody).toMatch(/User-agent:\s*\*/);
  expect(robotsBody).toContain('Sitemap:');
  expect(robotsBody.length).toBeGreaterThan(40);

  const llms = await page.request.get('/llms.txt');
  expect(llms.status()).toBe(200);
  const llmsBody = await llms.text();
  expect(llmsBody).toContain('TradeTix');
  expect(llmsBody).toContain('36');
  expect(llmsBody).toContain('אין להמציא');
});
