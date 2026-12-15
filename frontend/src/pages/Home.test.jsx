import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { HelmetProvider } from 'react-helmet-async';
import { MemoryRouter, Routes, Route, useLocation } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import Home from './Home';
import { eventAPI, artistAPI } from '../services/api';
import { waitlistBadgeLabel, pickFeaturedEvent, eventStartingPrice, startingPriceLabel } from '../components/home/homeLuxUtils';
import { DISPUTE_WINDOW_LABEL } from '../config/legalConfig';

vi.mock('../services/api', () => ({
  eventAPI: { getEvents: vi.fn() },
  artistAPI: { getArtists: vi.fn() },
  siteAPI: { getTrustStats: vi.fn(async () => ({ data: {} })) },
}));
vi.mock('../context/AuthContext', () => ({ useAuth: () => ({ user: null }) }));
vi.mock('../utils/routePrefetch', () => ({
  prefetchEventDetailsPage: vi.fn(),
  prefetchSellPage: vi.fn(),
}));

const future = (days) => new Date(Date.now() + days * 86400000).toISOString();
const ev = (id, over = {}) => ({
  id,
  slug: `ev-${id}`,
  name: `אירוע ${id}`,
  date: future(id + 3),
  venue: 'היכל',
  city: 'חיפה',
  category: 'concert',
  tickets_count: 3,
  waitlist_count: 0,
  canonical_path: `/event/ev-${id}`,
  ...over,
});

function mockApi(events = []) {
  eventAPI.getEvents.mockImplementation(async ({ params } = {}) => ({
    data: params ? [] : { results: events },
  }));
  artistAPI.getArtists.mockResolvedValue({ data: [] });
}

function Loc() {
  const l = useLocation();
  return <div data-testid="loc">{l.pathname + l.search}</div>;
}

function renderHome(initial = '/') {
  return render(
    <HelmetProvider>
      <MemoryRouter initialEntries={[initial]}>
        <Routes>
          <Route path="/" element={<><Home /><Loc /></>} />
          <Route path="*" element={<Loc />} />
        </Routes>
      </MemoryRouter>
    </HelmetProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  window.matchMedia = window.matchMedia || (() => ({ matches: false, addEventListener() {}, removeEventListener() {} }));
  Element.prototype.scrollIntoView = vi.fn();
});

describe('Home (luxury redesign)', () => {
  it('shows the waitlist badge only when waitlist_count > 0', async () => {
    mockApi([ev(1, { waitlist_count: 0 }), ev(2, { waitlist_count: 14 })]);
    renderHome();
    await screen.findAllByTestId('hl-stub');
    const badges = screen.getAllByTestId('waitlist-badge');
    expect(badges).toHaveLength(1);
    expect(badges[0].textContent).toBe('14 ממתינים לכרטיס');
  });

  it('badge helper hides at 0 and shows N', () => {
    expect(waitlistBadgeLabel(0)).toBe('');
    expect(waitlistBadgeLabel(undefined)).toBe('');
    expect(waitlistBadgeLabel(1)).toBe('אדם אחד ממתין לכרטיס');
    expect(waitlistBadgeLabel(7)).toBe('7 ממתינים לכרטיס');
  });

  it('hero featured ticket uses the top real event', async () => {
    mockApi([ev(1, { waitlist_count: 2 }), ev(2, { name: 'הכי מבוקש', waitlist_count: 9 })]);
    renderHome();
    const card = await screen.findByTestId('hero-featured-ticket');
    expect(within(card).getByText('הכי מבוקש')).toBeTruthy();
    expect(card.textContent).toContain('9 ממתינים');
    expect(card.getAttribute('href')).toBe('/event/ev-2');
  });

  it('hides the featured ticket when there is no data', async () => {
    mockApi([]);
    renderHome();
    await screen.findByText('הכי מבוקשים');
    await waitFor(() => expect(screen.queryByTestId('hero-featured-ticket')).toBeNull());
    expect(pickFeaturedEvent([])).toBeNull();
  });

  it('never invents a price', () => {
    expect(eventStartingPrice(ev(1))).toBeNull();
    expect(eventStartingPrice({ min_price: 120 }).text).toBe('₪120');
    expect(eventStartingPrice({ min_price: null, min_price_with_fee: null })).toBeNull();
  });

  it('prefers min_price_with_fee and labels it as including the fee', () => {
    const p = eventStartingPrice({ min_price: '100.00', min_price_with_fee: '112.00' });
    expect(p.text).toBe('₪112');
    expect(p.withFee).toBe(true);
    expect(startingPriceLabel({ min_price: '100.00', min_price_with_fee: '112.00' })).toBe('החל מ-₪112, כולל עמלה');
    expect(startingPriceLabel({ min_price: '100.00' })).toBe('החל מ-₪100');
    expect(startingPriceLabel({ min_price_with_fee: null })).toBe('');
  });

  it('search still syncs ?q= and filters', async () => {
    mockApi([ev(1, { name: 'עומר אדם' }), ev(2, { name: 'שלמה ארצי' })]);
    renderHome();
    await screen.findAllByTestId('hl-stub');
    const input = screen.getByLabelText('חיפוש אירועים');
    fireEvent.change(input, { target: { value: 'שלמה' } });
    expect(screen.getByTestId('loc').textContent).toBe('/?q=%D7%A9%D7%9C%D7%9E%D7%94');
    await waitFor(() => expect(screen.getAllByTestId('hl-stub')).toHaveLength(1));
    fireEvent.submit(input.closest('form'));
    expect(Element.prototype.scrollIntoView).toHaveBeenCalled();
  });

  it('initial ?q= fills the search input', async () => {
    mockApi([ev(1)]);
    renderHome('/?q=abc');
    expect(screen.getByLabelText('חיפוש אירועים').value).toBe('abc');
  });

  it('has the "how it works" link and the buyer steps in order', async () => {
    mockApi([ev(1)]);
    const { container } = renderHome();
    await screen.findAllByTestId('hl-stub');
    const pill = screen.getByRole('link', { name: 'איך זה עובד' });
    expect(pill.getAttribute('href')).toBe('#how');
    const how = container.querySelector('#how');
    expect(how).toBeTruthy();
    const heads = [...how.querySelectorAll('#how-flow-buy h3')].map((h) => h.textContent);
    expect(heads).toEqual(['בוחרים כרטיס', 'משלמים. הכסף נשמר אצלנו', 'הכרטיס אצלכם', 'אחרי האירוע, המוכר מקבל']);
    expect(how.textContent).toContain(`עד ${DISPUTE_WINDOW_LABEL} מסיום האירוע`);
    fireEvent.click(pill);
    expect(Element.prototype.scrollIntoView).toHaveBeenCalled();
  });

  it('hero keeps a single h1 holding both headline lines', async () => {
    mockApi([ev(1)]);
    renderHome();
    await screen.findAllByTestId('hl-stub');
    const h1s = screen.getAllByRole('heading', { level: 1 });
    expect(h1s).toHaveLength(1);
    expect(h1s[0].textContent).toContain('הערב שחיכיתם לו');
    expect(h1s[0].textContent).toContain('עד אחרי האירוע.');
  });

  it('how tabs switch panels, aria-selected and support arrow keys', async () => {
    mockApi([ev(1)]);
    renderHome();
    await screen.findAllByTestId('hl-stub');
    const buy = screen.getByRole('tab', { name: 'אני קונה' });
    const sell = screen.getByRole('tab', { name: 'אני מוכר' });
    const buyPanel = document.getElementById('how-flow-buy');
    const sellPanel = document.getElementById('how-flow-sell');
    expect(screen.getByRole('tablist', { name: 'בחירת מסלול' })).toBeTruthy();
    expect(buy.getAttribute('aria-selected')).toBe('true');
    expect(sell.getAttribute('aria-selected')).toBe('false');
    expect(buy.getAttribute('aria-controls')).toBe('how-flow-buy');
    expect(buyPanel.hidden).toBe(false);
    expect(sellPanel.hidden).toBe(true);
    expect(buyPanel.querySelector('.hl-how__money')).toBeTruthy();

    fireEvent.click(sell);
    expect(sell.getAttribute('aria-selected')).toBe('true');
    expect(buy.getAttribute('aria-selected')).toBe('false');
    expect(buyPanel.hidden).toBe(true);
    expect(sellPanel.hidden).toBe(false);
    expect(sellPanel.querySelector('.hl-how__money')).toBeNull();
    expect([...sellPanel.querySelectorAll('h3')].map((h) => h.textContent)).toEqual([
      'מעלים את הכרטיס',
      'קובעים מחיר',
      'מישהו קונה',
      'הכסף אצלכם',
    ]);

    fireEvent.keyDown(sell, { key: 'ArrowRight' });
    expect(buy.getAttribute('aria-selected')).toBe('true');
    expect(document.activeElement).toBe(buy);
    fireEvent.keyDown(buy, { key: 'ArrowLeft' });
    expect(sell.getAttribute('aria-selected')).toBe('true');
    expect(document.activeElement).toBe(sell);
  });

  it('sell band links to the sell route and the trust blocks are gone', async () => {
    mockApi([ev(1)]);
    const { container } = renderHome();
    await screen.findAllByTestId('hl-stub');
    const band = container.querySelector('#sell');
    expect(band).toBeTruthy();
    const cta = [...band.querySelectorAll('a')].find((a) => /מכירת כרטיס/.test(a.textContent));
    expect(cta.getAttribute('href')).toBe('/sell/new');
    expect(band.querySelector('img').getAttribute('loading')).toBe('lazy');
    expect(screen.queryByTestId('hero-trust-strip')).toBeNull();
    expect(screen.getByText('כרטיסים מיד שנייה, בתשלום מוגן')).toBeTruthy();
  });

  it('shows an error state with retry', async () => {
    eventAPI.getEvents.mockRejectedValue(new Error('boom'));
    artistAPI.getArtists.mockRejectedValue(new Error('boom'));
    renderHome();
    expect(await screen.findByRole('alert')).toBeTruthy();
    expect(screen.getByText('לא הצלחנו לטעון אירועים')).toBeTruthy();
    expect(screen.getByText('נסו שוב')).toBeTruthy();
  });

  it('retry button refetches events and recovers', async () => {
    eventAPI.getEvents.mockRejectedValue(new Error('boom'));
    artistAPI.getArtists.mockRejectedValue(new Error('boom'));
    renderHome();
    const retry = await screen.findByText('נסו שוב');
    const callsBefore = eventAPI.getEvents.mock.calls.length;
    mockApi([ev(1, { name: 'עומר אדם' })]);
    fireEvent.click(retry);
    await waitFor(() => expect(eventAPI.getEvents.mock.calls.length).toBeGreaterThan(callsBefore));
    await waitFor(() => expect(screen.queryByText('לא הצלחנו לטעון אירועים')).toBeNull());
  });

  it('shows the fee-inclusive price on the stub and nothing when the price is null', async () => {
    mockApi([ev(1, { min_price: '100.00', min_price_with_fee: '112.00' }), ev(2, { min_price: null, min_price_with_fee: null })]);
    renderHome();
    const stubs = await screen.findAllByTestId('hl-stub');
    const texts = stubs.map((s) => s.textContent);
    expect(texts.some((t) => t.includes('החל מ-₪112, כולל עמלה'))).toBe(true);
    expect(texts.filter((t) => t.includes('החל מ-')).length).toBe(1);
  });

  it('hides rows without data and shows only populated category rows', async () => {
    mockApi([ev(1, { category: 'theater', name: 'מחזה' }), ev(2, { category: 'football', name: 'משחק' })]);
    const { container } = renderHome();
    await screen.findAllByTestId('hl-stub');
    const rows = [...container.querySelectorAll('[data-home-row]')].map((r) => r.getAttribute('data-home-row'));
    expect(rows).toContain('theater');
    expect(rows).toContain('football');
    expect(rows).toContain('categories');
    expect(rows).not.toContain('basketball');
    expect(rows).not.toContain('festival');
    expect(rows).not.toContain('standup');
  });

  it('last-minute row title, badge and fee-inclusive price', async () => {
    const soon = new Date();
    soon.setDate(soon.getDate() + 1);
    soon.setHours(21, 0, 0, 0);
    const lm = ev(5, { date: soon.toISOString(), min_price: '90', min_price_with_fee: '100' });
    eventAPI.getEvents.mockImplementation(async ({ params } = {}) => ({
      data: params?.last_minute ? [lm] : params ? [] : { results: [lm] },
    }));
    artistAPI.getArtists.mockResolvedValue({ data: [] });
    const { container } = renderHome();
    await screen.findAllByTestId('hl-stub');
    const row = container.querySelector('[data-home-row="last-minute"]');
    expect(row).toBeTruthy();
    expect(row.textContent).toContain('דקה 90: כרטיסים לימים הקרובים');
    expect(row.textContent).toContain('מחר');
    expect(row.textContent).toContain('החל מ-₪100, כולל עמלה');
    expect(row.querySelector('a[data-testid="home-row-card"]').getAttribute('href')).toBe('/event/ev-5');
  });
});

describe('Home search feedback and load errors', () => {
  it('announces the result count in an aria-live line', async () => {
    mockApi([ev(1, { name: 'עומר אדם' }), ev(2, { name: 'שלמה ארצי' }), ev(3, { name: 'שלמה גרונימן' })]);
    renderHome();
    await screen.findAllByTestId('hl-stub');
    fireEvent.change(screen.getByLabelText('חיפוש אירועים'), { target: { value: 'שלמה' } });
    const line = await screen.findByTestId('search-results-line');
    expect(line.getAttribute('aria-live')).toBe('polite');
    expect(line.textContent).toBe('נמצאו 2 תוצאות עבור "שלמה"');
  });

  it('scrolls to the results when ?q= arrives from the URL', async () => {
    mockApi([ev(1, { name: 'עומר אדם' })]);
    renderHome('/?q=עומר');
    await screen.findByTestId('search-results-line');
    await waitFor(() => expect(Element.prototype.scrollIntoView).toHaveBeenCalled());
  });

  it('no results: shows the message, a waitlist action and "לכל האירועים" that clears the search', async () => {
    mockApi([ev(1, { name: 'עומר אדם' })]);
    renderHome();
    await screen.findAllByTestId('hl-stub');
    fireEvent.change(screen.getByLabelText('חיפוש אירועים'), { target: { value: 'קוקו' } });
    const box = await screen.findByTestId('search-no-results');
    expect(within(box).getByText('לא מצאנו אירועים עבור "קוקו"')).toBeTruthy();
    expect(screen.getByTestId('search-results-line').textContent).toBe('לא מצאנו אירועים עבור "קוקו"');
    expect(within(box).getByText('הצטרפו לרשימת המתנה')).toBeTruthy();
    fireEvent.click(within(box).getByText('לכל האירועים'));
    await waitFor(() => expect(screen.queryByTestId('search-no-results')).toBeNull());
    expect(screen.getByLabelText('חיפוש אירועים').value).toBe('');
    expect(screen.getByTestId('loc').textContent).toBe('/');
  });

  it('no results naming a known artist opens the waitlist modal', async () => {
    mockApi([ev(1, { name: 'עומר אדם' })]);
    artistAPI.getArtists.mockImplementation(async ({ params } = {}) => ({
      data: params ? [] : [{ id: 9, name: 'נועה קירל', slug: 'noa-kirel' }],
    }));
    renderHome('/?q=' + encodeURIComponent('נועה קירל 2031'));
    const box = await screen.findByTestId('search-no-results');
    fireEvent.click(within(box).getByText('הצטרפו לרשימת המתנה'));
    expect(await screen.findByRole('dialog')).toBeTruthy();
  });

  it('no results for an unknown query opens the waitlist modal with the free-text query', async () => {
    mockApi([ev(1, { name: 'עומר אדם' })]);
    renderHome();
    await screen.findAllByTestId('hl-stub');
    fireEvent.change(screen.getByLabelText('חיפוש אירועים'), { target: { value: 'קוקו' } });
    const box = await screen.findByTestId('search-no-results');
    expect(box.querySelector('a[href="/contact"]')).toBeNull();
    fireEvent.click(within(box).getByText('הצטרפו לרשימת המתנה'));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('קוקו')).toBeTruthy();
  });

  it('renders the branded error card when every fetch fails and retry refetches', async () => {
    eventAPI.getEvents.mockRejectedValue(new Error('down'));
    artistAPI.getArtists.mockRejectedValue(new Error('down'));
    const { container } = renderHome();
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('לא הצלחנו לטעון אירועים');
    expect(container.querySelector('[data-home-row]')).toBeNull();
    const before = eventAPI.getEvents.mock.calls.length;
    mockApi([ev(1)]);
    fireEvent.click(screen.getByRole('button', { name: 'נסו שוב' }));
    await waitFor(() => expect(eventAPI.getEvents.mock.calls.length).toBeGreaterThan(before));
    await screen.findAllByTestId('hl-stub');
    expect(screen.queryByText('לא הצלחנו לטעון אירועים')).toBeNull();
  });

  it('a failing secondary request does not hide the page, a failing events request shows the card', async () => {
    eventAPI.getEvents.mockImplementation(async ({ params } = {}) => {
      if (params) throw new Error('rows down');
      return { data: { results: [ev(1)] } };
    });
    artistAPI.getArtists.mockRejectedValue(new Error('artists down'));
    renderHome();
    await screen.findAllByTestId('hl-stub');
    expect(screen.queryByText('לא הצלחנו לטעון אירועים')).toBeNull();
  });

  it('empty events list shows the launch block with waitlist and sell CTAs', async () => {
    mockApi([]);
    renderHome();
    expect(await screen.findByText('בקרוב כאן: כרטיסים לאירועים הכי מבוקשים')).toBeTruthy();
    expect(screen.getByText('התשלום מוחזק אצלנו ומשתחרר למוכר רק אחרי האירוע.')).toBeTruthy();
    const sell = screen.getByRole('link', { name: 'יש לכם כרטיס למכור? פרסמו בחינם' });
    expect(sell.getAttribute('href')).toBe('/sell/new');
    fireEvent.click(screen.getByRole('button', { name: 'עדכנו אותי כשיש כרטיסים' }));
    expect(await screen.findByRole('dialog')).toBeTruthy();
  });
});
