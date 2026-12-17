import { render, screen, waitFor, within } from '@testing-library/react';
import { HelmetProvider } from 'react-helmet-async';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import EventDetailsPage from './EventDetailsPage';
import { eventAPI, artistAPI } from '../services/api';

vi.mock('../services/api', async (importOriginal) => {
  const actual = await importOriginal();
  return {
    ...actual,
    eventAPI: { getEvent: vi.fn(), getEventTickets: vi.fn() },
    artistAPI: { getArtistEvents: vi.fn() },
  };
});
vi.mock('../context/AuthContext', () => ({ useAuth: () => ({ user: null }) }));
vi.mock('../context/AuthModalContext', () => ({ useAuthModal: () => ({ openLogin: vi.fn() }) }));
vi.mock('../services/pricingSettings', async (orig) => {
  const real = await orig();
  return { ...real, loadPricingSettings: vi.fn(async () => real.getCachedPricingSettings()) };
});
vi.mock('../utils/analytics', async (orig) => {
  const real = await orig();
  return { ...real, Analytics: new Proxy({}, { get: () => () => {} }) };
});

const future = (d) => new Date(Date.now() + d * 864e5).toISOString();
const event = {
  id: 7,
  slug: 'ev-7',
  name: 'הופעה לדוגמה',
  date: future(20),
  venue: 'היכל',
  city: 'חיפה',
  category: 'concert',
  waitlist_count: 5,
  min_price_with_fee: '321.00',
  canonical_path: '/event/ev-7',
};
const ticket = (id, price) => ({
  id,
  event: 7,
  status: 'active',
  asking_price: price,
  original_price: price,
  section: 'יציע 1',
  available_quantity: 2,
  quantity: 2,
  split_type: 'any',
  listing_group_id: `g${id}`,
  seller: 90 + id,
  currency: 'ILS',
});

function renderPage() {
  return render(
    <HelmetProvider>
      <MemoryRouter initialEntries={['/event/ev-7']}>
        <Routes>
          <Route path="/event/:eventSlug" element={<EventDetailsPage />} />
        </Routes>
      </MemoryRouter>
    </HelmetProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  window.matchMedia = vi.fn().mockImplementation((query) => ({
    matches: false,
    media: query,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    addListener: vi.fn(),
    removeListener: vi.fn(),
  }));
  eventAPI.getEvent.mockResolvedValue({ data: event });
  artistAPI.getArtistEvents.mockResolvedValue({ data: [] });
});

describe('EventDetailsPage redesign', () => {
  it('shows the fee-inclusive price with the "כולל עמלה" label and a "לרכישה" CTA', async () => {
    eventAPI.getEventTickets.mockResolvedValue({ data: [ticket(1, '300.00')] });
    renderPage();
    const row = await waitFor(() => {
      const el = document.querySelector('.viagogo-ticket-row');
      expect(el).toBeTruthy();
      return el;
    });
    // 300 + 7% service fee = 321 (same buyerChargeFromBase math as checkout)
    expect(within(row).getByText('₪321')).toBeInTheDocument();
    expect(within(row).getByText('כולל עמלה')).toBeInTheDocument();
    expect(within(row).queryByText('₪300')).not.toBeInTheDocument();
    expect(within(row).getByRole('button', { name: 'לרכישה' })).toBeInTheDocument();
  });

  it('shows the trust line once above the list, not under each row CTA', async () => {
    eventAPI.getEventTickets.mockResolvedValue({ data: [ticket(1, '300.00'), ticket(2, '500.00')] });
    renderPage();
    const rows = await waitFor(() => {
      const els = document.querySelectorAll('.viagogo-ticket-row');
      expect(els.length).toBe(2);
      return els;
    });
    rows.forEach((row) => {
      expect(within(row).queryByText('הכסף נשמר אצלנו עד אחרי האירוע')).not.toBeInTheDocument();
    });
    const header = document.querySelector('.tickets-list-container');
    expect(within(header).getAllByText('הכסף נשמר אצלנו עד אחרי האירוע')).toHaveLength(1);
    expect(document.querySelectorAll('.ticket-list-trust')).toHaveLength(1);
  });

  it('renders one protection disclosure linking to /#how and the hero price/waiting badge from API data', async () => {
    eventAPI.getEventTickets.mockResolvedValue({ data: [ticket(1, '300.00'), ticket(2, '500.00')] });
    renderPage();
    await waitFor(() => expect(document.querySelector('.viagogo-ticket-row')).toBeTruthy());
    expect(document.querySelectorAll('[data-testid="event-protect"]')).toHaveLength(1);
    expect(screen.getByRole('link', { name: /איך זה עובד/ })).toHaveAttribute('href', '/#how');
    expect(screen.getByTestId('event-hero-from-price')).toHaveTextContent('החל מ-₪321, כולל עמלה');
    expect(screen.getByTestId('event-hero-waiting')).toHaveTextContent('5 ממתינים לכרטיס');
  });

  it('mobile trust strip above the map shows the API min price with fee', async () => {
    eventAPI.getEventTickets.mockResolvedValue({ data: [ticket(1, '300.00')] });
    renderPage();
    await waitFor(() => expect(document.querySelector('.viagogo-ticket-row')).toBeTruthy());
    const strip = document.querySelector('.event-mobile-trust-strip');
    expect(strip).toBeTruthy();
    expect(strip).toHaveTextContent('החל מ-₪321 כולל עמלה');
    expect(strip).toHaveTextContent('הכסף נשמר אצלנו עד אחרי האירוע');
  });

  it('empty state offers the waitlist signup button', async () => {
    eventAPI.getEventTickets.mockResolvedValue({ data: [] });
    renderPage();
    expect(await screen.findByText('אין כרגע כרטיסים לאירוע')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'הצטרף לרשימת המתנה' })).toBeInTheDocument();
  });

  it('hides hero price and waiting badge when the API does not provide them', async () => {
    eventAPI.getEvent.mockResolvedValue({ data: { ...event, min_price_with_fee: null, waitlist_count: 0 } });
    eventAPI.getEventTickets.mockResolvedValue({ data: [] });
    renderPage();
    await screen.findByText('אין כרגע כרטיסים לאירוע');
    expect(screen.queryByTestId('event-hero-from-price')).not.toBeInTheDocument();
    expect(screen.queryByTestId('event-hero-waiting')).not.toBeInTheDocument();
  });
});
