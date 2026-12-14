import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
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

vi.mock('../utils/ga4', () => ({ trackGa4Event: vi.fn() }));

import WaitlistSignupModal from './WaitlistSignupModal';
import { alertAPI } from '../services/api';
import { trackGa4Event } from '../utils/ga4';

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

  it('fires waitlist_signup to GA4 only after a successful signup', async () => {
    alertAPI.subscribeAlert.mockResolvedValueOnce({ data: {} });
    render(
      <WaitlistSignupModal
        event={{ id: 187, name: 'NEXT', date: '2026-12-06T20:00:00+02:00' }}
        onClose={vi.fn()}
      />,
    );
    const box = screen.getAllByRole('checkbox').find((c) => !c.checked);
    fireEvent.click(box);
    fireEvent.click(screen.getAllByRole('button', { name: 'הצטרף לרשימת המתנה' })[0]);
    await waitFor(() => expect(trackGa4Event).toHaveBeenCalledWith('waitlist_signup', expect.any(Object)));
  });

  it('does not fire waitlist_signup when the request fails', async () => {
    trackGa4Event.mockClear();
    alertAPI.subscribeAlert.mockRejectedValueOnce({ response: { data: { error: 'x' } } });
    render(
      <WaitlistSignupModal
        event={{ id: 187, name: 'NEXT', date: '2026-12-06T20:00:00+02:00' }}
        onClose={vi.fn()}
      />,
    );
    fireEvent.click(screen.getAllByRole('checkbox').find((c) => !c.checked));
    fireEvent.click(screen.getAllByRole('button', { name: 'הצטרף לרשימת המתנה' })[0]);
    await waitFor(() => expect(alertAPI.subscribeAlert).toHaveBeenCalled());
    expect(trackGa4Event).not.toHaveBeenCalled();
  });
});

describe('WaitlistSignupModal close control', () => {
  it('has a labelled close button that calls onClose', () => {
    const onClose = vi.fn();
    render(
      <WaitlistSignupModal
        event={{ id: 5, name: 'אירוע', date: '2026-12-06T20:00:00+02:00' }}
        onClose={onClose}
      />,
    );
    const close = screen.getByRole('button', { name: 'סגירה' });
    expect(close.getAttribute('aria-label')).toBe('סגירה');
    fireEvent.click(close);
    expect(onClose).toHaveBeenCalled();
  });
});

describe('WaitlistSignupModal free-text query scope', () => {
  it('submits the free-text query without artist/event and hides date chips', async () => {
    alertAPI.subscribeAlert.mockResolvedValueOnce({ data: {} });
    const onClose = vi.fn();
    render(<WaitlistSignupModal query="  להקה   לא מוכרת  " onClose={onClose} />);

    expect(screen.getByText('להקה לא מוכרת')).toBeInTheDocument();
    expect(screen.queryByText('בחרו תאריכים')).toBeNull();
    fireEvent.click(screen.getByRole('checkbox', { name: /קראתי ואני מסכים/ }));
    fireEvent.click(screen.getByRole('button', { name: 'הצטרף לרשימת המתנה' }));

    await waitFor(() => expect(alertAPI.subscribeAlert).toHaveBeenCalled());
    const payload = alertAPI.subscribeAlert.mock.calls.at(-1)[0];
    expect(payload.query).toBe('להקה לא מוכרת');
    expect(payload.artist).toBeUndefined();
    expect(payload.event).toBeUndefined();
    await waitFor(() => expect(onClose).toHaveBeenCalled());
  });

  it('renders nothing without event, artist or query', () => {
    const { container } = render(<WaitlistSignupModal query="   " onClose={vi.fn()} />);
    expect(container.firstChild).toBeNull();
  });
});
