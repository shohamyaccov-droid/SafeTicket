import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('../services/api', () => ({
  authAPI: { requestPasswordReset: vi.fn() },
}));
vi.mock('../components/PageSeo', () => ({ default: () => null }));

import ForgotPassword from './ForgotPassword';
import { authAPI } from '../services/api';

const renderPage = () =>
  render(
    <MemoryRouter>
      <ForgotPassword />
    </MemoryRouter>,
  );

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe('ForgotPassword page', () => {
  it('has a labelled email field and a back-to-login link', () => {
    renderPage();
    expect(screen.getByLabelText('אימייל')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'חזרה להתחברות' })).toHaveAttribute('href', '/login');
  });

  it('rejects an invalid email without calling the API', () => {
    renderPage();
    fireEvent.change(screen.getByLabelText('אימייל'), { target: { value: 'nope' } });
    fireEvent.click(screen.getByRole('button', { name: 'שלחו לי קישור לאיפוס' }));
    expect(screen.getByText('נא להזין כתובת אימייל תקינה')).toBeInTheDocument();
    expect(authAPI.requestPasswordReset).not.toHaveBeenCalled();
  });

  it('shows the generic success state after submit', async () => {
    authAPI.requestPasswordReset.mockResolvedValueOnce({ data: { message: 'x' } });
    renderPage();
    fireEvent.change(screen.getByLabelText('אימייל'), { target: { value: ' a@b.co ' } });
    fireEvent.click(screen.getByRole('button', { name: 'שלחו לי קישור לאיפוס' }));
    await waitFor(() =>
      expect(screen.getByText(/אם קיים חשבון עם כתובת האימייל הזו/)).toBeInTheDocument(),
    );
    expect(authAPI.requestPasswordReset).toHaveBeenCalledWith('a@b.co');
    expect(screen.queryByLabelText('אימייל')).toBeNull();
  });

  it('shows a throttle message on 429 and keeps the form', async () => {
    authAPI.requestPasswordReset.mockRejectedValueOnce({ response: { status: 429 } });
    renderPage();
    fireEvent.change(screen.getByLabelText('אימייל'), { target: { value: 'a@b.co' } });
    fireEvent.click(screen.getByRole('button', { name: 'שלחו לי קישור לאיפוס' }));
    await waitFor(() => expect(screen.getByText(/יותר מדי בקשות/)).toBeInTheDocument());
    expect(screen.getByLabelText('אימייל')).toBeInTheDocument();
  });
});
