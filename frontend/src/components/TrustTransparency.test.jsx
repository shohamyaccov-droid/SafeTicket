import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import TrustTransparency from './TrustTransparency';
import { buildTrustCards } from '../utils/trustTransparencyCards';

vi.mock('../services/api', () => ({
  siteAPI: {
    getTrustStats: vi.fn(),
  },
}));

import { siteAPI } from '../services/api';

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe('buildTrustCards', () => {
  it('uses the three guarantees when every metric is unavailable', () => {
    const cards = buildTrustCards({
      completed_orders: { available: false },
      successful_entry: { available: false },
      verified_reviews: { available: false },
    });
    expect(cards.map((card) => card.id)).toEqual(['escrow', 'refund', 'whatsapp']);
    expect(cards.every((card) => card.kind === 'guarantee')).toBe(true);
    expect(JSON.stringify(cards)).not.toMatch(/(^|[^0-9])0([^0-9]|$)/);
  });

  it('shows a real order count and keeps guarantees in the empty slots', () => {
    const cards = buildTrustCards({
      completed_orders: { available: true, value: 12 },
      successful_entry: { available: false },
      verified_reviews: { available: true, value: 0, count: 0 },
    });
    expect(cards[0]).toMatchObject({ id: 'orders', kind: 'metric', value: '12' });
    expect(cards.map((card) => card.id)).toEqual(['orders', 'escrow', 'refund']);
  });

  it('hides a zero entry rate and a review average without enough reviews', () => {
    const cards = buildTrustCards({
      completed_orders: { available: true, value: 0 },
      successful_entry: { available: true, value: 0, sample_size: 10 },
      verified_reviews: { available: true, value: 4.8, count: 2 },
    });
    expect(cards.map((card) => card.kind)).toEqual(['guarantee', 'guarantee', 'guarantee']);
  });

  it('publishes entry rate and review average only with a real sample', () => {
    const cards = buildTrustCards({
      completed_orders: { available: true, value: 40 },
      successful_entry: { available: true, value: 96.5, sample_size: 20 },
      verified_reviews: { available: true, value: 4.8, count: 11 },
    });
    expect(cards.map((card) => card.value)).toEqual(['40', '96.5%', '4.8']);
  });
});

describe('TrustTransparency', () => {
  it('renders guarantees when the stats request fails', async () => {
    siteAPI.getTrustStats.mockRejectedValue(new Error('offline'));
    render(<TrustTransparency />);
    expect(await screen.findByRole('heading', { name: 'שקיפות ונתוני אמת' })).toBeInTheDocument();
    expect(screen.getByText('הכסף מוגן')).toBeInTheDocument();
    expect(screen.getByText('החזר מלא')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /וואטסאפ/ })).toHaveAttribute('href', 'https://wa.me/972557214170');
    expect(screen.queryByText('עסקאות שהושלמו')).not.toBeInTheDocument();
  });

  it('metricsOnly renders nothing without real metrics and hides the static guarantees', async () => {
    siteAPI.getTrustStats.mockRejectedValue(new Error('offline'));
    const { container } = render(<TrustTransparency metricsOnly />);
    await Promise.resolve();
    expect(container.querySelector('[data-testid="trust-transparency"]')).toBeNull();
  });

  it('metricsOnly shows only measured numbers', async () => {
    siteAPI.getTrustStats.mockResolvedValue({
      data: { completed_orders: { available: true, value: 40 } },
    });
    render(<TrustTransparency metricsOnly />);
    expect(await screen.findByText('עסקאות שהושלמו')).toBeInTheDocument();
    expect(screen.queryByText('החזר מלא')).not.toBeInTheDocument();
  });
});
