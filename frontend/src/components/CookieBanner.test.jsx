import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import CookieBanner from './CookieBanner';
import { COOKIE_CONSENT_KEY } from '../config/legalConfig';

beforeEach(() => {
  localStorage.clear();
});

afterEach(() => {
  cleanup();
});

function renderBanner() {
  return render(
    <MemoryRouter>
      <CookieBanner />
    </MemoryRouter>,
  );
}

describe('CookieBanner compact strip', () => {
  it('offers accept, essential-only and a settings link in a short message', () => {
    renderBanner();
    expect(screen.getByRole('button', { name: 'אישור' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'חיוניות בלבד' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /הגדרות/ })).toHaveAttribute('href', '/privacy#cookies');
    expect(screen.getByRole('dialog').textContent.length).toBeLessThan(120);
  });

  it('stores the choice and disappears', async () => {
    const user = userEvent.setup();
    renderBanner();
    await user.click(screen.getByRole('button', { name: 'אישור' }));
    expect(localStorage.getItem(COOKIE_CONSENT_KEY)).toBeTruthy();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });
});
