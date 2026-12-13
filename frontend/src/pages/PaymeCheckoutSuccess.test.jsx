import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

import PaymeCheckoutSuccess from './PaymeCheckoutSuccess';
import { orderAPI } from '../services/api';
import { Analytics } from '../utils/analytics';
import { clearPaymePendingOrder } from '../utils/checkoutGuest';
import { trackGoogleAdsPurchase } from '../utils/googleAdsConversions';
import { trackMetaPurchase } from '../utils/metaPixel';
import { downloadTicketFromAxiosBlob } from '../utils/ticketDownload';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ user: null, loading: false }),
}));

vi.mock('../services/api', () => ({
  orderAPI: { getReceipt: vi.fn(), getPaymentStatus: vi.fn(), downloadTickets: vi.fn() },
}));

vi.mock('../utils/analytics', () => ({
  Analytics: { checkoutComplete: vi.fn() },
}));

vi.mock('../utils/checkoutGuest', () => ({
  clearPaymePendingOrder: vi.fn(),
  readOrderAccessToken: vi.fn(() => null),
}));

vi.mock('../utils/googleAdsConversions', () => ({
  trackGoogleAdsPurchase: vi.fn(),
}));

vi.mock('../utils/metaPixel', () => ({
  trackMetaPurchase: vi.fn(),
}));

vi.mock('../utils/ticketDownload', () => ({
  downloadTicketFromAxiosBlob: vi.fn(),
}));

function renderSuccess(search = '?order_id=42') {
  return render(
    <MemoryRouter initialEntries={[`/checkout/payme/success${search}`]}>
      <Routes>
        <Route path="/checkout/payme/success" element={<PaymeCheckoutSuccess />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('PaymeCheckoutSuccess purchase attribution', () => {
  beforeEach(() => {
    vi.mocked(orderAPI.getPaymentStatus).mockReset();
    vi.mocked(orderAPI.getReceipt).mockReset();
    vi.mocked(orderAPI.downloadTickets).mockReset();
    vi.mocked(downloadTicketFromAxiosBlob).mockReset();
    vi.mocked(trackGoogleAdsPurchase).mockClear();
    vi.mocked(trackMetaPurchase).mockClear();
    vi.mocked(Analytics.checkoutComplete).mockClear();
    vi.mocked(clearPaymePendingOrder).mockClear();
  });

  afterEach(() => {
    cleanup();
    vi.useRealTimers();
  });

  it('does not fire Purchase while PayMe is still processing', async () => {
    vi.mocked(orderAPI.getPaymentStatus).mockResolvedValue({
      data: { status: 'pending_payment', payme_status: 'pending' },
    });
    renderSuccess();
    expect(await screen.findByRole('heading', { name: 'מעבדים את התשלום...' })).toBeInTheDocument();
    expect(trackGoogleAdsPurchase).not.toHaveBeenCalled();
    expect(Analytics.checkoutComplete).not.toHaveBeenCalled();
  });

  it('fires Purchase once with paid amount and order id after PayMe confirms', async () => {
    vi.mocked(orderAPI.getPaymentStatus).mockResolvedValue({
      data: {
        status: 'paid',
        total_paid_by_buyer: 187.5,
        currency: 'ILS',
      },
    });
    renderSuccess();
    expect(await screen.findByRole('heading', { name: 'התשלום הושלם בהצלחה!' })).toBeInTheDocument();
    await waitFor(() => {
      expect(trackGoogleAdsPurchase).toHaveBeenCalledTimes(1);
    });
    expect(Analytics.checkoutComplete).toHaveBeenCalledWith(42, {
      value: 187.5,
      currency: 'ILS',
    });
    expect(trackMetaPurchase).toHaveBeenCalledWith({
      orderId: 42,
      value: 187.5,
      currency: 'ILS',
    });
    expect(trackGoogleAdsPurchase).toHaveBeenCalledWith({
      value: 187.5,
      transactionId: '42',
      currency: 'ILS',
    });
  });

  it('does not fire Purchase on an invalid success URL', async () => {
    renderSuccess('');
    expect(await screen.findByRole('heading', { name: 'קישור לא תקין' })).toBeInTheDocument();
    expect(trackGoogleAdsPurchase).not.toHaveBeenCalled();
  });

  it('shows neutral checking state (no success claim) after soft timeout, keeps polling until paid', async () => {
    vi.useFakeTimers();
    vi.mocked(orderAPI.getPaymentStatus).mockResolvedValue({
      data: { status: 'pending_payment', payme_status: 'pending', total_amount: '100' },
    });
    renderSuccess();
    expect(screen.getByRole('heading', { name: 'מעבדים את התשלום...' })).toBeInTheDocument();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(15000);
    });
    expect(
      screen.getByRole('heading', { name: 'אנחנו בודקים את התשלום מול PayMe…' }),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'בדיקה חוזרת' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'חזרה לדף הבית' })).toHaveAttribute('href', '/');
    expect(screen.queryByText(/התשלום התקבל בהצלחה/)).not.toBeInTheDocument();
    expect(screen.queryByText(/התשלום הושלם בהצלחה/)).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'ניתן להוריד את הכרטיסים כאן' })).not.toBeInTheDocument();
    expect(Analytics.checkoutComplete).not.toHaveBeenCalled();
    expect(trackGoogleAdsPurchase).not.toHaveBeenCalled();
    expect(clearPaymePendingOrder).not.toHaveBeenCalled();

    vi.mocked(orderAPI.getPaymentStatus).mockResolvedValue({
      data: {
        status: 'paid',
        total_paid_by_buyer: 100,
        currency: 'ILS',
        download_token: 'dl',
      },
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3000);
    });
    expect(screen.getByRole('heading', { name: 'התשלום הושלם בהצלחה!' })).toBeInTheDocument();
    expect(Analytics.checkoutComplete).toHaveBeenCalledWith(42, {
      value: 100,
      currency: 'ILS',
    });
    expect(clearPaymePendingOrder).toHaveBeenCalled();
  });

  it('does NOT fire purchase when payme_status is success but the order is not paid', async () => {
    vi.mocked(orderAPI.getPaymentStatus).mockResolvedValue({
      data: {
        status: 'pending_payment',
        payme_status: 'success',
        total_paid_by_buyer: 210,
        currency: 'ILS',
      },
    });
    renderSuccess();
    await waitFor(() => expect(orderAPI.getPaymentStatus).toHaveBeenCalled());
    await act(async () => {
      await Promise.resolve();
    });
    expect(Analytics.checkoutComplete).not.toHaveBeenCalled();
    expect(trackMetaPurchase).not.toHaveBeenCalled();
    expect(trackGoogleAdsPurchase).not.toHaveBeenCalled();
  });

  it('renders needs_refund with refund message, support link and no purchase analytics', async () => {
    vi.mocked(orderAPI.getPaymentStatus).mockResolvedValue({
      data: { status: 'needs_refund', total_paid_by_buyer: 100, currency: 'ILS' },
    });
    renderSuccess();
    expect(
      await screen.findByRole('heading', { name: 'התשלום הגיע אחרי שהזמן לשמירת הכרטיסים הסתיים' }),
    ).toBeInTheDocument();
    expect(screen.getByText(/הכרטיסים כבר אינם זמינים/)).toBeInTheDocument();
    expect(screen.getByText(/החזר כספי/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'פנייה לתמיכה' })).toHaveAttribute('href', '/contact');
    expect(screen.queryByRole('button', { name: 'ניתן להוריד את הכרטיסים כאן' })).not.toBeInTheDocument();
    expect(Analytics.checkoutComplete).not.toHaveBeenCalled();
    expect(trackGoogleAdsPurchase).not.toHaveBeenCalled();
  });

  it('treats a hung status poll as checking (not success) instead of logging out', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.mocked(orderAPI.getPaymentStatus).mockImplementation(
      () =>
        new Promise((_, reject) => {
          const err = new Error('timeout of 8000ms exceeded');
          err.code = 'ECONNABORTED';
          window.setTimeout(() => reject(err), 8000);
        }),
    );
    renderSuccess();
    expect(screen.getByRole('heading', { name: 'מעבדים את התשלום...' })).toBeInTheDocument();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(15000);
    });
    expect(
      screen.getByRole('heading', { name: 'אנחנו בודקים את התשלום מול PayMe…' }),
    ).toBeInTheDocument();
    expect(screen.queryByText(/התשלום התקבל בהצלחה/)).not.toBeInTheDocument();
  });

  it('shows download tickets button after paid confirmation and fetches the bulk file', async () => {
    const blobResponse = { data: new Blob(['pdf']), headers: { 'content-type': 'application/pdf' } };
    vi.mocked(orderAPI.getPaymentStatus).mockResolvedValue({
      data: {
        status: 'paid',
        total_paid_by_buyer: 187.5,
        currency: 'ILS',
        download_token: 'signed-dl',
      },
    });
    vi.mocked(orderAPI.downloadTickets).mockResolvedValue(blobResponse);
    renderSuccess();
    const button = await screen.findByRole('button', { name: 'ניתן להוריד את הכרטיסים כאן' });
    expect(
      screen.getByText('הכרטיסים נשלחו למייל (אנא בדקו גם בתיבת הספאם/קידומי מכירות).'),
    ).toBeInTheDocument();
    fireEvent.click(button);
    await waitFor(() => {
      expect(orderAPI.downloadTickets).toHaveBeenCalledWith(42, {
        guestEmail: undefined,
        downloadToken: 'signed-dl',
      });
    });
    expect(downloadTicketFromAxiosBlob).toHaveBeenCalledWith(blobResponse, { ticketId: 'order-42' });
  });

  it('does not auto-redirect away from the success page', async () => {
    vi.mocked(orderAPI.getPaymentStatus).mockResolvedValue({
      data: {
        status: 'paid',
        total_paid_by_buyer: 80,
        currency: 'ILS',
        download_token: 'dl',
      },
    });
    renderSuccess();
    expect(await screen.findByRole('heading', { name: 'התשלום הושלם בהצלחה!' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'חזרה לדף הבית' })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'קישור לא תקין' })).not.toBeInTheDocument();
  });
});
