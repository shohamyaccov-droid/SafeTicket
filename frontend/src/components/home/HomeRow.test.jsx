import { render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import HomeRow from './HomeRow';
import { eventRowItem, lastMinuteBadge, dateRangeText } from './homeRowUtils';

const item = (over = {}) => ({
  key: 'a', name: 'הופעה', href: '/event/a', imageUrl: '', dateText: '', metaText: '', priceLabel: '', waitLabel: '', dayBadge: '', ...over,
});
const wrap = (ui) => render(<MemoryRouter>{ui}</MemoryRouter>);

describe('HomeRow', () => {
  it('renders nothing when there are no items', () => {
    const { container } = wrap(<HomeRow id="x" title="ריק" items={[]} />);
    expect(container.firstChild).toBeNull();
  });

  it('each card is a single link with the right href and no nested anchors', () => {
    const { container } = wrap(<HomeRow id="x" title="שורה" items={[item(), item({ key: 'b', href: '/artist/b', name: 'ב' })]} />);
    const cards = screen.getAllByTestId('home-row-card');
    expect(cards).toHaveLength(2);
    expect(cards[0].tagName).toBe('A');
    expect(cards[0].getAttribute('href')).toBe('/event/a');
    expect(cards[1].getAttribute('href')).toBe('/artist/b');
    expect(container.querySelectorAll('a a')).toHaveLength(0);
  });

  it('shows the price label only when present', () => {
    wrap(<HomeRow id="x" title="שורה" items={[item({ priceLabel: 'החל מ-₪112, כולל עמלה' }), item({ key: 'b' })]} />);
    const prices = screen.getAllByTestId('row-price');
    expect(prices).toHaveLength(1);
    expect(prices[0].textContent).toContain('כולל עמלה');
  });

  it('renders a placeholder (no img) without an image, lazy img with one', () => {
    const { container } = wrap(<HomeRow id="x" title="שורה" items={[item(), item({ key: 'b', imageUrl: 'https://x/y.png' })]} />);
    const imgs = container.querySelectorAll('img');
    expect(imgs).toHaveLength(1);
    expect(imgs[0].getAttribute('loading')).toBe('lazy');
    expect(imgs[0].getAttribute('decoding')).toBe('async');
  });

  it('feature cards overlay the name; arrows have Hebrew labels; more link is a real link', () => {
    wrap(<HomeRow id="x" title="שורה" variant="feature" items={[item({ dateText: '3 בינו׳' })]} moreHref="/last-minute" moreLabel="לכולם" />);
    const card = screen.getByTestId('home-row-card');
    expect(within(card).getByText('הופעה')).toBeTruthy();
    expect(screen.getByLabelText('גלילה אחורה ברשימה')).toBeTruthy();
    expect(screen.getByLabelText('גלילה קדימה ברשימה')).toBeTruthy();
    expect(screen.getByText('לכולם').closest('a').getAttribute('href')).toBe('/last-minute');
  });

  it('category tiles render an aria-hidden 28px icon per known category and none for unknown', () => {
    const tiles = ['concert', 'football', 'basketball', 'standup', 'theater', 'festival', 'other'].map((id) => ({
      key: id, label: id, href: `/?category=${id}`, icon: id,
    }));
    wrap(<HomeRow id="categories" title="קטגוריות" variant="tiles" items={tiles} />);
    const links = screen.getAllByTestId('home-row-tile');
    expect(links).toHaveLength(7);
    links.slice(0, 6).forEach((a) => {
      const svg = a.querySelector('svg.hr-tile__ic');
      expect(svg).not.toBeNull();
      expect(svg.getAttribute('aria-hidden')).toBe('true');
      expect(svg.getAttribute('width')).toBe('28');
    });
    expect(links[6].querySelector('svg')).toBeNull();
  });
});

describe('homeRowUtils', () => {
  const at = (days, h = 20) => {
    const d = new Date();
    d.setDate(d.getDate() + days);
    d.setHours(h, 0, 0, 0);
    return d.toISOString();
  };
  it('last-minute badge uses local day: today, tomorrow, this week', () => {
    const now = new Date();
    now.setHours(23, 30, 0, 0);
    expect(lastMinuteBadge(at(0, 23), now)).toBe('היום');
    expect(lastMinuteBadge(at(0, 0), now)).toBe('היום');
    expect(lastMinuteBadge(at(1, 0), now)).toBe('מחר');
    expect(lastMinuteBadge(at(4), now)).toBe('השבוע');
    expect(lastMinuteBadge(at(9), now)).toBe('');
    expect(lastMinuteBadge(null, now)).toBe('');
  });
  it('event item carries the badge only in lastMinute mode and hides null price', () => {
    const ev = { id: 1, name: 'x', date: at(1), slug: 's', canonical_path: '/event/s', min_price: null };
    expect(eventRowItem(ev, { badgeMode: 'lastMinute' }).dayBadge).toBe('מחר');
    expect(eventRowItem(ev).dayBadge).toBe('');
    expect(eventRowItem(ev).priceLabel).toBe('');
  });
  it('date range collapses a single day', () => {
    expect(dateRangeText([])).toBe('');
    expect(dateRangeText([at(2), at(2, 21)])).not.toContain(' - ');
    expect(dateRangeText([at(2), at(40)])).toContain(' - ');
  });
});
