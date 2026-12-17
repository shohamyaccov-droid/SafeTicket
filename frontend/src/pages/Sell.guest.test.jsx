import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { HelmetProvider } from 'react-helmet-async';

import Sell from './Sell';
import { artistAPI, eventAPI } from '../services/api';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ user: null, refreshProfile: vi.fn(), login: vi.fn(), register: vi.fn() }),
}));
vi.mock('../services/api', async (importOriginal) => ({
  ...(await importOriginal()),
  ticketAPI: { createTicket: vi.fn() },
  eventAPI: { getEvents: vi.fn(), getEvent: vi.fn() },
  artistAPI: { getArtists: vi.fn() },
  eventRequestAPI: { create: vi.fn() },
}));
vi.mock('../utils/toast', () => ({ toastError: vi.fn(), toastSuccess: vi.fn() }));

afterEach(() => {
  cleanup();
  sessionStorage.clear();
});

describe('Sell page for logged-out visitors', () => {
  beforeEach(() => {
    sessionStorage.clear();
    Element.prototype.scrollIntoView = vi.fn();
    artistAPI.getArtists.mockResolvedValue({ data: [] });
    eventAPI.getEvents.mockResolvedValue({ data: [] });
  });

  it('shows a login strip, wizard-aligned steps and the honest fee banner', async () => {
    render(
      <HelmetProvider>
        <MemoryRouter>
          <Sell />
        </MemoryRouter>
      </HelmetProvider>,
    );
    expect(await screen.findByText(/כדי לפרסם תצטרכו להתחבר בסוף/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'התחברות' })).toHaveAttribute('href', '/login');
    expect(screen.getByRole('link', { name: 'הרשמה' })).toHaveAttribute('href', '/register');
    expect(screen.getByText('מחיר והעלאת הכרטיס')).toBeInTheDocument();
    expect(screen.getByText('חשבון ואימות')).toBeInTheDocument();
    expect(screen.getByText(/0% עמלה למוכר · הקונה משלם דמי שירות של 7%/)).toBeInTheDocument();
  });
});
