import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({
    user: {
      email: 'yaacov@example.com',
      phone_number: '0501234567',
      first_name: 'יעקב',
    },
  }),
}));

vi.mock('../services/api', () => ({
  alertAPI: { subscribeAlert: vi.fn() },
}));

vi.mock('../utils/toast', () => ({
  toastError: vi.fn(),
  toastSuccess: vi.fn(),
}));

vi.mock('../hooks/useBodyScrollLock', () => ({
  useBodyScrollLock: () => {},
}));

import WaitlistSignupModal from './WaitlistSignupModal';

afterEach(() => {
  cleanup();
});

describe('WaitlistSignupModal', () => {
  it('prefills email and phone for a logged-in user and keeps them editable', () => {
    render(
      <WaitlistSignupModal
        event={{ id: 187, name: 'NEXT - פיס ארנה ירושלים', date: '2026-12-06T20:00:00+02:00' }}
        onClose={vi.fn()}
      />,
    );

    const email = screen.getByPlaceholderText('you@example.com');
    const phone = screen.getByPlaceholderText('05X-XXXXXXX');
    expect(email).toHaveValue('yaacov@example.com');
    expect(phone).toHaveValue('0501234567');
    expect(email).not.toBeDisabled();
    expect(phone).not.toBeDisabled();
    expect(email).not.toHaveAttribute('readOnly');
    expect(phone).not.toHaveAttribute('readOnly');

    expect(screen.getByRole('button', { name: 'סגירה' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'הצטרף לרשימת המתנה' })).toBeInTheDocument();
  });
});
