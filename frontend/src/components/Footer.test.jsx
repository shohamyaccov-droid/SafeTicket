import { cleanup, render } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import Footer from './Footer';

afterEach(() => {
  cleanup();
  delete window.matchMedia;
});

const mockMatchMedia = (matches) => {
  window.matchMedia = () => ({
    matches,
    addEventListener: () => {},
    removeEventListener: () => {},
  });
};

const renderFooter = () =>
  render(
    <MemoryRouter>
      <Footer />
    </MemoryRouter>,
  );

describe('Footer', () => {
  it('renders three link columns as details elements, open on desktop', () => {
    mockMatchMedia(true);
    renderFooter();
    const cols = document.querySelectorAll('details.footer-column');
    expect(cols).toHaveLength(3);
    cols.forEach((d) => expect(d.open).toBe(true));
  });

  it('collapses the columns on mobile', () => {
    mockMatchMedia(false);
    renderFooter();
    document.querySelectorAll('details.footer-column').forEach((d) => expect(d.open).toBe(false));
  });

  it('isolates phone, email and brand name from bidi punctuation', () => {
    mockMatchMedia(true);
    renderFooter();
    const ltr = [...document.querySelectorAll('bdi[dir="ltr"]')].map((n) => n.textContent);
    expect(ltr).toContain('055-7214170');
    expect(ltr.some((t) => t.includes('@'))).toBe(true);
    expect(document.querySelectorAll('bdi').length).toBeGreaterThanOrEqual(4);
  });
});
