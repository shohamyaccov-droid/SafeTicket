import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('../services/api', () => ({
  authAPI: { confirmPasswordReset: vi.fn() },
}));
vi.mock('../components/PageSeo', () => ({ default: () => null }));

import ResetPassword from './ResetPassword';
import { authAPI } from '../services/api';

const renderPage = () =>
  render(
    <MemoryRouter initialEntries={['/reset-password/MQ/abc-123']}>
      <Routes>
        <Route path="/reset-password/:uid/:token" element={<ResetPassword />} />
      </Routes>
    </MemoryRouter>,
  );

const fill = (a, b) => {
  fireEvent.change(screen.getByLabelText('סיסמה חדשה'), { target: { value: a } });
  fireEvent.change(screen.getByLabelText('אימות סיסמה'), { target: { value: b } });
  fireEvent.click(screen.getByRole('button', { name: 'שמירת סיסמה חדשה' }));
};

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe('ResetPassword page', () => {
  it('blocks mismatched passwords client-side', () => {
    renderPage();
    fill('Aa123456!x', 'different');
    expect(screen.getByText('הסיסמאות אינן תואמות.')).toBeInTheDocument();
    expect(authAPI.confirmPasswordReset).not.toHaveBeenCalled();
  });

  it('sends uid/token from the URL and shows a login link on success', async () => {
    authAPI.confirmPasswordReset.mockResolvedValueOnce({ data: {} });
    renderPage();
    fill('Aa123456!x', 'Aa123456!x');
    await waitFor(() => expect(screen.getByText(/הסיסמה עודכנה בהצלחה/)).toBeInTheDocument());
    expect(authAPI.confirmPasswordReset).toHaveBeenCalledWith({
      uid: 'MQ',
      token: 'abc-123',
      new_password: 'Aa123456!x',
      new_password2: 'Aa123456!x',
    });
    expect(screen.getByRole('link', { name: 'להתחברות' })).toHaveAttribute('href', '/login');
  });

  it('renders API validation errors next to the field', async () => {
    authAPI.confirmPasswordReset.mockRejectedValueOnce({
      response: { status: 400, data: { new_password: ['הסיסמה קצרה מדי.', 'הסיסמה נפוצה מדי.'] } },
    });
    renderPage();
    fill('123', '123');
    await waitFor(() => expect(screen.getByText('הסיסמה קצרה מדי.')).toBeInTheDocument());
    expect(screen.getByText('הסיסמה נפוצה מדי.')).toBeInTheDocument();
    expect(screen.getByLabelText('סיסמה חדשה')).toHaveAttribute('aria-invalid', 'true');
  });

  it('shows the invalid-link error with a link to request a new one', async () => {
    authAPI.confirmPasswordReset.mockRejectedValueOnce({
      response: { status: 400, data: { error: 'קישור האיפוס אינו תקין או שפג תוקפו.', code: 'invalid_token' } },
    });
    renderPage();
    fill('Aa123456!x', 'Aa123456!x');
    await waitFor(() => expect(screen.getByText(/קישור האיפוס אינו תקין/)).toBeInTheDocument());
    expect(screen.getByRole('link', { name: 'בקשת קישור חדש' })).toHaveAttribute('href', '/forgot-password');
  });
});
