import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, fireEvent } from '@testing-library/react';
import { HelmetProvider } from 'react-helmet-async';
import { MemoryRouter } from 'react-router-dom';
import FAQ from './FAQ';

vi.mock('../hooks/useBuyerServiceFeePercent', () => ({ default: () => 7 }));

afterEach(() => cleanup());

describe('FAQ', () => {
  it('opens only the first entry by default and toggles others', () => {
    const { container } = render(
      <HelmetProvider>
        <MemoryRouter>
          <FAQ />
        </MemoryRouter>
      </HelmetProvider>,
    );
    const items = container.querySelectorAll('details.faq-item');
    expect(items.length).toBeGreaterThan(3);
    expect(items[0].open).toBe(true);
    expect(Array.from(items).slice(1).every((d) => !d.open)).toBe(true);
    // answers stay in the DOM for crawlers
    expect(items[1].querySelector('.faq-answer p').textContent.length).toBeGreaterThan(10);
    items[1].open = true;
    fireEvent(items[1], new Event('toggle'));
    expect(items[1].open).toBe(true);
    expect(screen.getByRole('heading', { level: 1, name: 'שאלות ותשובות' })).toBeInTheDocument();
  });
});
