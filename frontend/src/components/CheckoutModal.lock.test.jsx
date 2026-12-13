import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';

import CheckoutModal from './CheckoutModal';
import { orderAPI, paymentAPI, ticketAPI } from '../services/api';
import { paymeDeadlineNotice } from '../utils/paymentDeadline';
import {
  openBlankPaymeTab,
  openPaymeCheckoutTab,
  shouldUsePaymeCheckout,
} from '../utils/paymeCheckout';

const navigateMock = vi.fn();

vi.mock('react-router-dom', async (importOriginal) => {
  const actual = await importOriginal();
  return { ...actual, useNavigate: () => navigateMock };
});

vi.mock('../utils/paymeCheckout', async (importOriginal) => {
  const actual = await importOriginal();
  return {
    ...actual,
    shouldUsePaymeCheckout: vi.fn(() => false),
    openBlankPaymeTab: vi.fn(() => null),
    openPaymeCheckoutTab: vi.fn(() => null),
  };
});

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ refreshProfile: vi.fn() }),
}));

vi.mock('../context/AuthModalContext', () => ({
  useAuthModal: () => ({ openLogin: vi.fn(), openRegister: vi.fn() }),
}));

vi.mock('../hooks/useBuyerServiceFeePercent', () => ({
  usePricingSettings: () => ({ serviceFeePercent: 7 }),
  default: () => 7,
}));

vi.mock('../hooks/useBodyScrollLock', () => ({
  useBodyScrollLock: () => {},
}));

vi.mock('../hooks/useFocusScrollIntoView', () => ({
  default: () => {},
}));

vi.mock('../hooks/useVisualViewportInset', () => ({
  default: () => {},
}));

vi.mock('../utils/toast', () => ({
  toastError: vi.fn(),
  toastSuccess: vi.fn(),
}));

vi.mock('../utils/analytics', () => ({
  Analytics: { checkoutStart: vi.fn(), checkoutComplete: vi.fn() },
}));

vi.mock('../services/api', () => ({
  authAPI: { getCsrf: vi.fn().mockResolvedValue({}) },
  orderAPI: {
    createOrder: vi.fn(),
    guestCheckout: vi.fn(),
    confirmPayment: vi.fn(),
    validateCoupon: vi.fn(),
    getPaymentStatus: vi.fn(),
    cancelPendingPayment: vi.fn(),
    cancelPendingPaymentKeepalive: vi.fn(),
  },
  paymentAPI: {
    getShabbatStatus: vi.fn(),
    simulatePayment: vi.fn(),
    mockPaymentSuccess: vi.fn(),
    paymeInitCheckout: vi.fn(),
  },
  ticketAPI: {
    reserveTicket: vi.fn(),
    releaseReservation: vi.fn(),
    releaseReservationKeepalive: vi.fn(),
    unlockTicket: vi.fn(),
    downloadPDF: vi.fn(),
  },
  ensureCsrfToken: vi.fn().mockResolvedValue(undefined),
  getEffectiveBearerAccess: vi.fn().mockReturnValue('test-access-token'),
  syncAxiosDefaultAuthHeader: vi.fn(),
  notifySessionExpired: vi.fn(),
  refreshAccessToken: vi.fn(),
}));

const ticket = {
  id: 42,
  asking_price: 100,
  original_price: 100,
  listing_price: 100,
  available_quantity: 1,
  status: 'reserved',
  event_name: 'הופעת בדיקה',
  currency: 'ILS',
};

const buyer = {
  id: 7,
  username: 'buyer',
  email: 'buyer@example.com',
  first_name: 'ישראל',
  last_name: 'ישראלי',
  phone_number: '0500000000',
};

function renderCheckout(onClose = vi.fn()) {
  const view = render(
    <MemoryRouter>
      <CheckoutModal ticket={ticket} user={buyer} onClose={onClose} />
    </MemoryRouter>,
  );
  return { ...view, onClose };
}

async function acceptTermsAndFindPayButton() {
  const payBtn = await screen.findByRole('button', { name: 'המשך לתשלום' });
  const tos = screen.getByLabelText(/קראתי ואני מאשר/);
  if (!tos.checked) {
    await userEvent.click(tos);
  }
  await waitFor(() => expect(payBtn).toBeEnabled());
  return payBtn;
}

beforeEach(() => {
  ticketAPI.reserveTicket.mockResolvedValue({ data: { success: true } });
  ticketAPI.releaseReservation.mockResolvedValue({ data: { success: true } });
  ticketAPI.unlockTicket.mockResolvedValue({ data: { success: true } });
  paymentAPI.getShabbatStatus.mockResolvedValue({ data: { is_shabbat: false } });
  paymentAPI.mockPaymentSuccess.mockResolvedValue({ data: { finalized: true } });
  paymentAPI.paymeInitCheckout.mockResolvedValue({
    data: { redirect_url: 'https://payme.test/hosted' },
  });
  orderAPI.createOrder.mockResolvedValue({
    data: {
      id: 77,
      payment_confirm_token: 'tok-1',
      lock_expires_at: new Date(Date.now() + 10 * 60 * 1000).toISOString(),
    },
  });
  orderAPI.getPaymentStatus.mockResolvedValue({ data: { status: 'pending_payment' } });
  orderAPI.cancelPendingPayment.mockResolvedValue({
    data: { success: true, ticket_ids: [42], status: 'cancelled' },
  });
  shouldUsePaymeCheckout.mockReturnValue(false);
  openBlankPaymeTab.mockReturnValue(null);
  openPaymeCheckoutTab.mockReturnValue(null);
  navigateMock.mockReset();
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe('CheckoutModal submit lock', () => {
  it('fires a single create-order POST when Pay is multi-tapped', async () => {
    let resolveCreate;
    orderAPI.createOrder.mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveCreate = resolve;
        }),
    );

    renderCheckout();
    const payBtn = await acceptTermsAndFindPayButton();

    fireEvent.click(payBtn);
    fireEvent.click(payBtn);
    fireEvent.click(payBtn);
    fireEvent.click(payBtn);
    fireEvent.click(payBtn);

    await waitFor(() => expect(orderAPI.createOrder).toHaveBeenCalledTimes(1));
    expect(screen.getByRole('button', { name: /מעבירים לעמוד התשלום/ })).toBeDisabled();

    resolveCreate({ data: { id: 77 } });
    await waitFor(() => expect(paymentAPI.mockPaymentSuccess).toHaveBeenCalledTimes(1));
    expect(orderAPI.createOrder).toHaveBeenCalledTimes(1);
  });

  it('unlocks the Pay button and shows a connection error after a timeout', async () => {
    const timeoutErr = Object.assign(new Error('timeout of 15000ms exceeded'), {
      code: 'ECONNABORTED',
    });
    orderAPI.createOrder.mockRejectedValue(timeoutErr);

    renderCheckout();
    const payBtn = await acceptTermsAndFindPayButton();
    fireEvent.click(payBtn);

    expect(
      await screen.findByText('יש בעיית חיבור לשרת. בדקו את האינטרנט ונסו שוב.'),
    ).toBeInTheDocument();

    const unlocked = await screen.findByRole('button', { name: 'המשך לתשלום' });
    await waitFor(() => expect(unlocked).toBeEnabled());
    expect(orderAPI.createOrder).toHaveBeenCalledTimes(1);
  });
});

describe('CheckoutModal coupon field', () => {
  it('does not close the modal when the coupon input is clicked or typed into', async () => {
    const { onClose } = renderCheckout();
    const input = await screen.findByPlaceholderText('הזן קוד קופון');

    await userEvent.click(input);
    await userEvent.type(input, 'SAVE10');

    expect(input).toHaveValue('SAVE10');
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByText('סיכום והמשך לתשלום')).toBeInTheDocument();
  });

  it('does not close or submit checkout when Enter is pressed in the coupon field', async () => {
    orderAPI.validateCoupon.mockResolvedValue({
      data: {
        code: 'SAVE10',
        discount_type: 'percentage',
        total_amount: '100.00',
      },
    });
    const { onClose } = renderCheckout();
    const input = await screen.findByPlaceholderText('הזן קוד קופון');

    await userEvent.click(input);
    await userEvent.type(input, 'SAVE10{enter}');

    await waitFor(() => expect(orderAPI.validateCoupon).toHaveBeenCalledTimes(1));
    expect(onClose).not.toHaveBeenCalled();
    expect(orderAPI.createOrder).not.toHaveBeenCalled();
    expect(screen.getByText('סיכום והמשך לתשלום')).toBeInTheDocument();
  });

  it('does not close when a click completes on the overlay after pointerdown on the coupon input', async () => {
    const { onClose } = renderCheckout();
    const input = await screen.findByPlaceholderText('הזן קוד קופון');
    const overlay = document.querySelector('.checkout-modal-overlay');
    expect(overlay).toBeTruthy();

    fireEvent.pointerDown(input);
    fireEvent.click(overlay);

    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByPlaceholderText('הזן קוד קופון')).toBeInTheDocument();
  });

  it('shows full 7% service fee plus a separate coupon line', async () => {
    orderAPI.validateCoupon.mockResolvedValue({
      data: {
        code: 'SAVE20',
        discount_type: 'fixed',
        fixed_discount_amount: '20.00',
        total_amount: '512.86',
      },
    });
    render(
      <MemoryRouter>
        <CheckoutModal
          ticket={{
            ...ticket,
            asking_price: 249,
            original_price: 249,
            listing_price: 249,
            available_quantity: 2,
          }}
          ticketGroup={{ available_count: 2, tickets: [{ ...ticket, asking_price: 249, status: 'active', available_quantity: 1 }] }}
          user={buyer}
          quantity={2}
          onClose={vi.fn()}
        />
      </MemoryRouter>,
    );
    expect(await screen.findByText('מחיר הכרטיס:')).toBeInTheDocument();
    const input = await screen.findByPlaceholderText('הזן קוד קופון');
    await userEvent.type(input, 'SAVE20');
    await userEvent.click(screen.getByRole('button', { name: 'הפעל' }));
    await waitFor(() => expect(orderAPI.validateCoupon).toHaveBeenCalled());
    expect(
      screen.getByText((_, el) => el?.tagName === 'SPAN' && el.textContent === 'דמי ניהול ותפעול האתר (7%):')
        .closest('.price-row'),
    ).toHaveTextContent('34.86');
    expect(screen.queryByText(/14\.86/)).not.toBeInTheDocument();
    expect(screen.getByText(/הנחת קופון/).closest('.price-row')).toHaveTextContent('20');
    expect(screen.getByText('סך הכל לתשלום:').closest('.price-row')).toHaveTextContent('512.86');
  });
});

describe('CheckoutModal cart unlock', () => {
  it('starts the details-form hold timer at two minutes', async () => {
    renderCheckout();
    expect(await screen.findByText(/02:00/)).toBeInTheDocument();
    expect(screen.getByText(/שמור לך ל-02:00/)).toBeInTheDocument();
  });

  it('releases the hold when the X button is clicked', async () => {
    const { onClose } = renderCheckout();
    await screen.findByRole('button', { name: 'המשך לתשלום' });
    await userEvent.click(screen.getByRole('button', { name: 'סגירה' }));
    await waitFor(() => expect(ticketAPI.releaseReservationKeepalive).toHaveBeenCalled());
    expect(onClose).toHaveBeenCalled();
  });

  it('releases the hold when ביטול is clicked', async () => {
    const { onClose } = renderCheckout();
    await screen.findByRole('button', { name: 'ביטול' });
    await userEvent.click(screen.getByRole('button', { name: 'ביטול' }));
    await waitFor(() => expect(ticketAPI.releaseReservationKeepalive).toHaveBeenCalled());
    expect(onClose).toHaveBeenCalled();
  });
});

describe('CheckoutModal PayMe waiting room', () => {
  beforeEach(() => {
    shouldUsePaymeCheckout.mockReturnValue(true);
    openBlankPaymeTab.mockReturnValue(null);
    openPaymeCheckoutTab.mockReturnValue({ closed: false, close: vi.fn() });
  });

  async function startPaymeWait() {
    const view = renderCheckout();
    const payBtn = await acceptTermsAndFindPayButton();
    fireEvent.click(payBtn);
    expect(await screen.findByRole('heading', { name: 'ממתינים להשלמת התשלום' })).toBeInTheDocument();
    return view;
  }

  it('opens PayMe in a new tab and keeps a waiting screen with cancel', async () => {
    await startPaymeWait();
    expect(openPaymeCheckoutTab).not.toHaveBeenCalled();
    expect(screen.getByText('מעבירים אתכם ל-PayMe בעוד 5...')).toBeInTheDocument();
    const payLink = screen.getByRole('link', { name: /מעבר לעמוד התשלום/ });
    expect(payLink).toHaveAttribute('href', 'https://payme.test/hosted');
    expect(payLink).toHaveAttribute('target', '_blank');
    expect(screen.getByRole('button', { name: 'ביטול הזמנה' })).toBeInTheDocument();
    const init = paymentAPI.paymeInitCheckout.mock.calls[0][0];
    expect(init.failure_url).toContain('/checkout/cancel');
    expect(init.failure_url).toContain('order_id=77');
    expect(init.failure_url).toContain('token=tok-1');
  });

  it('redirects to PayMe when the five second countdown ends', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      await startPaymeWait();
      expect(openPaymeCheckoutTab).not.toHaveBeenCalled();
      await vi.advanceTimersByTimeAsync(5000);
      expect(openPaymeCheckoutTab).toHaveBeenCalledWith('https://payme.test/hosted');
    } finally {
      vi.useRealTimers();
    }
  });

  it('jumps the waiting-room timer to ten minutes', async () => {
    await startPaymeWait();
    expect(screen.getByText('זמן שנותר להשלמת התשלום')).toBeInTheDocument();
    expect(screen.getByText(/10:00|09:59/)).toBeInTheDocument();
  });

  it('unlocks immediately when ביטול הזמנה is clicked', async () => {
    const { onClose } = await startPaymeWait();
    await userEvent.click(screen.getByRole('button', { name: 'ביטול הזמנה' }));
    await waitFor(() => expect(orderAPI.cancelPendingPayment).toHaveBeenCalled());
    expect(ticketAPI.releaseReservationKeepalive).toHaveBeenCalled();
    expect(onClose).toHaveBeenCalled();
  });

  it('redirects the current window to success when polling sees paid', async () => {
    orderAPI.getPaymentStatus.mockResolvedValue({ data: { status: 'paid' } });
    renderCheckout();
    const payBtn = await acceptTermsAndFindPayButton();
    fireEvent.click(payBtn);
    await waitFor(() =>
      expect(navigateMock).toHaveBeenCalledWith('/checkout/payme/success?order_id=77'),
    );
  });
});

describe('CheckoutModal server-authoritative PayMe deadline', () => {
  let deadlineMs;
  beforeEach(() => {
    shouldUsePaymeCheckout.mockReturnValue(true);
    openBlankPaymeTab.mockReturnValue(null);
    openPaymeCheckoutTab.mockReturnValue({ closed: false, close: vi.fn() });
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const now = Date.now();
    deadlineMs = now + 10 * 60 * 1000 + 30_000; // server clock is 30s ahead of this browser
    orderAPI.createOrder.mockResolvedValue({
      data: {
        id: 77,
        payment_confirm_token: 'tok-1',
        payment_deadline: new Date(deadlineMs).toISOString(),
        lock_expires_at: new Date(deadlineMs).toISOString(),
        server_now: new Date(now + 30_000).toISOString(),
      },
    });
    paymentAPI.paymeInitCheckout.mockResolvedValue({
      data: {
        redirect_url: 'https://payme.test/hosted',
        payment_deadline: new Date(deadlineMs).toISOString(),
        server_now: new Date(now + 30_000).toISOString(),
      },
    });
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  async function startWait() {
    const view = renderCheckout();
    const payBtn = await acceptTermsAndFindPayButton();
    fireEvent.click(payBtn);
    expect(await screen.findByRole('heading', { name: 'ממתינים להשלמת התשלום' })).toBeInTheDocument();
    return view;
  }

  function goBackTo(ms) {
    vi.setSystemTime(ms);
    document.dispatchEvent(new Event('visibilitychange'));
  }

  it('shows the deadline notice before redirecting and a server-derived countdown', async () => {
    await startWait();
    expect(screen.getByText(paymeDeadlineNotice(deadlineMs))).toBeInTheDocument();
    expect(screen.getByText(/^(10:00|09:59)$/)).toBeInTheDocument();
  });

  it('resumes the real remaining time after the buyer returns (visibilitychange)', async () => {
    await startWait();
    const t0 = Date.now();
    // Browser clock jumps 60s while the tab was throttled; no interval ticks ran.
    goBackTo(t0 + 60_000);
    await waitFor(() => expect(screen.getByText(/^(09:00|08:59)$/)).toBeInTheDocument());
    expect(orderAPI.getPaymentStatus).toHaveBeenCalled();
  });

  it('shows the expired state after the deadline but checks order status once first', async () => {
    await startWait();
    orderAPI.getPaymentStatus.mockClear();
    goBackTo(deadlineMs + 5_000);
    expect(
      await screen.findByRole('heading', { name: 'הזמן להשלמת התשלום הסתיים' }),
    ).toBeInTheDocument();
    expect(orderAPI.getPaymentStatus).toHaveBeenCalled();
    expect(screen.getByRole('button', { name: 'להתחיל מחדש' })).toBeInTheDocument();
    expect(orderAPI.cancelPendingPayment).not.toHaveBeenCalled();
  });

  it('goes to success instead of expired when the late status check says paid', async () => {
    await startWait();
    orderAPI.getPaymentStatus.mockResolvedValue({ data: { status: 'paid' } });
    goBackTo(deadlineMs + 5_000);
    await waitFor(() =>
      expect(navigateMock).toHaveBeenCalledWith('/checkout/payme/success?order_id=77'),
    );
    expect(screen.queryByRole('heading', { name: 'הזמן להשלמת התשלום הסתיים' })).not.toBeInTheDocument();
  });

  it('does not cancel the order on pagehide / unmount while awaiting PayMe', async () => {
    const view = await startWait();
    window.dispatchEvent(new Event('pagehide'));
    window.dispatchEvent(new Event('beforeunload'));
    view.unmount();
    expect(orderAPI.cancelPendingPaymentKeepalive).not.toHaveBeenCalled();
    expect(orderAPI.cancelPendingPayment).not.toHaveBeenCalled();
    expect(ticketAPI.releaseReservationKeepalive).not.toHaveBeenCalled();
  });

  it('still cancels on explicit user cancel', async () => {
    await startWait();
    fireEvent.click(screen.getByRole('button', { name: 'ביטול הזמנה' }));
    await waitFor(() => expect(orderAPI.cancelPendingPayment).toHaveBeenCalled());
  });

  it('already_paid init response navigates to the success page without a config error', async () => {
    paymentAPI.paymeInitCheckout.mockResolvedValue({
      data: { order_id: 77, order_status: 'paid', already_paid: true },
    });
    const { onClose } = renderCheckout();
    fireEvent.click(await acceptTermsAndFindPayButton());
    await waitFor(() =>
      expect(navigateMock).toHaveBeenCalledWith('/checkout/payme/success?order_id=77'),
    );
    expect(onClose).toHaveBeenCalled();
    expect(screen.queryByText(/PAYME_/)).not.toBeInTheDocument();
    expect(orderAPI.cancelPendingPayment).not.toHaveBeenCalled();
  });

  it('payment_deadline_passed (409) shows the expired state with a restart button', async () => {
    paymentAPI.paymeInitCheckout.mockRejectedValue({
      response: {
        status: 409,
        data: {
          error: 'expired',
          code: 'payment_deadline_passed',
          payment_deadline: new Date(deadlineMs - 20 * 60 * 1000).toISOString(),
          server_now: new Date().toISOString(),
        },
      },
    });
    renderCheckout();
    fireEvent.click(await acceptTermsAndFindPayButton());
    expect(
      await screen.findByRole('heading', { name: 'הזמן להשלמת התשלום הסתיים' }),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'להתחיל מחדש' })).toBeInTheDocument();
    expect(screen.queryByText(/PAYME_/)).not.toBeInTheDocument();
  });
});
