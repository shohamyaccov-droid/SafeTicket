import { cleanup, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router-dom';

const authState = { user: null };

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ user: authState.user, logout: vi.fn(), loading: false }),
}));

vi.mock('../context/AuthModalContext', () => ({
  useAuthModal: () => ({ openLogin: vi.fn(), openRegister: vi.fn() }),
}));

vi.mock('../services/api', () => ({
  offerAPI: {
    getReceivedOffers: vi.fn(() => Promise.resolve({ data: [] })),
    getSentOffers: vi.fn(() => Promise.resolve({ data: [] })),
  },
}));

vi.mock('../utils/routePrefetch', () => ({ prefetchSellPage: vi.fn() }));

import Navbar from './Navbar';

afterEach(() => {
  cleanup();
  authState.user = null;
});

const renderNav = () =>
  render(
    <MemoryRouter>
      <Navbar />
    </MemoryRouter>,
  );

describe('Navbar drawer', () => {
  it('groups links under קנייה / מכירה / עזרה / משפטי', () => {
    renderNav();
    for (const label of ['קנייה', 'מכירה', 'עזרה', 'משפטי']) {
      expect(screen.getAllByText(label, { selector: '.nav-drawer-group-label' })).toHaveLength(1);
    }
  });

  it('puts the search first and login/register above the links for logged-out users', () => {
    renderNav();
    const drawer = document.getElementById('nav-side-drawer');
    const search = drawer.querySelector('.nav-search-form--drawer');
    const auth = drawer.querySelector('.nav-drawer-auth');
    const links = drawer.querySelector('.nav-drawer-links');
    expect(search.compareDocumentPosition(auth) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(auth.compareDocumentPosition(links) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(within(auth).getByRole('button', { name: 'התחברות', hidden: true })).toBeInTheDocument();
    expect(within(auth).getByRole('button', { name: 'הרשמה', hidden: true })).toBeInTheDocument();
  });

  it('offers a WhatsApp link to the support number and a labelled 44px-class close button', () => {
    renderNav();
    const wa = screen.getByRole('link', { name: 'וואטסאפ', hidden: true });
    expect(wa.getAttribute('href')).toContain('wa.me/972557214170');
    expect(screen.getByRole('button', { name: 'סגור', hidden: true })).toHaveClass('nav-drawer-close');
  });

  it('hides login/register in the drawer for a logged-in user and shows a copper initial', () => {
    authState.user = { first_name: 'דנה', username: 'dana' };
    renderNav();
    expect(document.querySelector('.nav-drawer-auth')).toBeNull();
    expect(document.querySelector('.nav-user-initial')).toHaveTextContent('ד');
  });

  it('wraps the logo so "Tix" can be coloured while the text stays TradeTix', () => {
    renderNav();
    const logo = document.querySelector('.nav-logo');
    expect(logo).toHaveTextContent('TradeTix');
    expect(logo.querySelector('.nav-logo-tix')).toHaveTextContent('Tix');
  });
});
