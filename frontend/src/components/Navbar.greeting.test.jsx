import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router-dom';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({
    user: {
      first_name: 'יעקב',
      last_name: 'כהן',
      username: 'yaacov',
      email: 'yaacov@example.com',
    },
    logout: vi.fn(),
    loading: false,
  }),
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

vi.mock('../utils/routePrefetch', () => ({
  prefetchSellPage: vi.fn(),
}));

import Navbar from './Navbar';

afterEach(() => {
  cleanup();
});

describe('Navbar greeting', () => {
  it('shows the first name without clipping the username in the middle', () => {
    render(
      <MemoryRouter>
        <Navbar />
      </MemoryRouter>,
    );
    const name = document.querySelector('.nav-user-name');
    expect(name).toHaveTextContent('יעקב');
    expect(name).not.toHaveTextContent('yaacov');
    expect(screen.getByText('שלום,')).toBeInTheDocument();
  });
});
