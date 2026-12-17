import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';

import AdminPayoutsPage from './AdminPayoutsPage';
import { copyText } from '../utils/clipboard';
import { adminAPI } from '../services/api';
import { toastError } from '../utils/toast';

vi.mock('../context/AuthContext', () => ({
  useAuth: () => ({ user: { username: 'owner', is_staff: true } }),
}));

vi.mock('../services/api', () => ({
  adminAPI: {
    getPayouts: vi.fn(),
    markPayoutPaid: vi.fn(),
    exportPayoutsCsv: vi.fn(),
  },
  ensureCsrfToken: vi.fn(() => Promise.resolve()),
}));

vi.mock('../utils/toast', () => ({
  toastError: vi.fn(),
  toastSuccess: vi.fn(),
}));

const summary = {
  total_pending_owed: '300.00',
  total_platform_revenue: '45.00',
  pending_count: 3,
  due_payable_total: '100.00',
  due_payable_count: 1,
  due_blocked_count: 1,
};

const bitRow = {
  id: 7,
  order_id: 70,
  event_name: 'עומר אדם בפארק הירקון',
  seller_username: 'bit_seller',
  seller_email: 'bit@example.com',
  payout_method: 'bit',
  payout_destination: '0501234567',
  seller_bank: { payout_method: 'bit', bit_phone_number: '0501234567' },
  total_seller_payout: '100.00',
  net_payout: '100.00',
  platform_fee: '15.00',
  platform_fee_percent: '15',
  payout_status: 'pending',
  payout_eligible_date: '2026-12-15T10:00:00Z',
  is_due: true,
  blocked_reason: null,
};

const blockedRow = {
  ...bitRow,
  id: 8,
  order_id: 80,
  seller_username: 'no_details',
  payout_method: 'bank',
  payout_destination: '',
  seller_bank: { payout_method: 'bank' },
  blocked_reason: 'missing_payout_details',
};

function renderPage() {
  return render(
    <MemoryRouter>
      <AdminPayoutsPage />
    </MemoryRouter>,
  );
}

describe('AdminPayoutsPage', () => {
  beforeEach(() => {
    adminAPI.getPayouts.mockResolvedValue({ data: { summary, payouts: [bitRow, blockedRow] } });
  });

  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it('loads the "due today" tab by default and shows the due total', async () => {
    renderPage();
    await screen.findByText('bit_seller');
    expect(adminAPI.getPayouts).toHaveBeenCalledWith({ status: 'due' });
    expect(screen.getByRole('tab', { name: 'לתשלום היום' })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByText('1 העברות מוכנות · 1 חסומות')).toBeInTheDocument();
    expect(screen.getAllByText('ביט').length).toBeGreaterThan(0);
    expect(screen.getAllByText('0501234567').length).toBeGreaterThan(0);
  });

  it('blocks marking a row with missing payout details', async () => {
    renderPage();
    await screen.findByText('no_details');
    expect(screen.getByText('למוכר חסרים פרטי בנק/ביט')).toBeInTheDocument();
    const buttons = screen.getAllByRole('button', { name: 'סמן כשולם' });
    expect(buttons[0]).toBeEnabled();
    expect(buttons[1]).toBeDisabled();
  });

  it('asks for confirmation and sends method + reference', async () => {
    const user = userEvent.setup();
    adminAPI.markPayoutPaid.mockResolvedValue({
      data: { summary: { ...summary, due_payable_total: '0.00', due_payable_count: 0 } },
    });
    renderPage();
    await screen.findByText('bit_seller');
    await user.click(screen.getAllByRole('button', { name: 'סמן כשולם' })[0]);
    expect(adminAPI.markPayoutPaid).not.toHaveBeenCalled();

    const dialog = screen.getByRole('dialog', { name: 'אישור העברה למוכר' });
    expect(within(dialog).getByText('bit_seller')).toBeInTheDocument();
    expect(within(dialog).getByText('0501234567')).toBeInTheDocument();
    await user.type(within(dialog).getByPlaceholderText('מספר אסמכתא מהבנק או מביט'), 'BIT-99');
    await user.click(within(dialog).getByRole('button', { name: /סמן כשולם/ }));

    await waitFor(() =>
      expect(adminAPI.markPayoutPaid).toHaveBeenCalledWith(7, {
        transfer_method: 'bit',
        transfer_reference: 'BIT-99',
        transfer_note: '',
      }),
    );
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(screen.queryByText('bit_seller')).not.toBeInTheDocument();
  });

  it('cancel closes the dialog without sending', async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByText('bit_seller');
    await user.click(screen.getAllByRole('button', { name: 'סמן כשולם' })[0]);
    await user.click(screen.getByRole('button', { name: 'ביטול' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(adminAPI.markPayoutPaid).not.toHaveBeenCalled();
  });

  it('keeps the dialog open and shows an error when marking fails', async () => {
    const user = userEvent.setup();
    adminAPI.markPayoutPaid.mockRejectedValue({ response: { data: { error: 'Payout is still locked in escrow.' } } });
    renderPage();
    await screen.findByText('bit_seller');
    await user.click(screen.getAllByRole('button', { name: 'סמן כשולם' })[0]);
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: /סמן כשולם/ }));
    await waitFor(() => expect(toastError).toHaveBeenCalledWith('Payout is still locked in escrow.'));
    expect(screen.getByRole('dialog')).toBeInTheDocument();
  });

  it('switches tab and shows the transfer audit on paid rows', async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByText('bit_seller');
    adminAPI.getPayouts.mockResolvedValueOnce({
      data: {
        summary,
        payouts: [
          {
            ...bitRow,
            payout_status: 'transferred',
            transferred_at: '2026-12-16T09:00:00Z',
            transferred_by_username: 'owner',
            transfer_method: 'bit',
            transfer_reference: 'REF-1',
          },
        ],
      },
    });
    await user.click(screen.getByRole('tab', { name: 'שולמו' }));
    await waitFor(() => expect(adminAPI.getPayouts).toHaveBeenLastCalledWith({ status: 'transferred' }));
    expect(await screen.findByText('REF-1')).toBeInTheDocument();
    expect(screen.getByText(/ע״י owner/)).toBeInTheDocument();
  });

  it('shows the empty state for the due tab', async () => {
    adminAPI.getPayouts.mockResolvedValue({ data: { summary, payouts: [] } });
    renderPage();
    expect(await screen.findByText('אין תשלומים שהגיע זמנם היום')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'ייצוא לאקסל' })).toBeDisabled();
  });

  it('exports the current tab as CSV', async () => {
    const user = userEvent.setup();
    const createUrl = vi.fn(() => 'blob:x');
    const revoke = vi.fn();
    const origCreate = URL.createObjectURL;
    const origRevoke = URL.revokeObjectURL;
    URL.createObjectURL = createUrl;
    URL.revokeObjectURL = revoke;
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    adminAPI.exportPayoutsCsv.mockResolvedValue({ data: new Blob(['a,b'], { type: 'text/csv' }) });
    try {
      renderPage();
      await screen.findByText('bit_seller');
      await user.click(screen.getByRole('button', { name: 'ייצוא לאקסל' }));
      await waitFor(() => expect(adminAPI.exportPayoutsCsv).toHaveBeenCalledWith({ status: 'due' }));
      expect(createUrl).toHaveBeenCalled();
      expect(clickSpy).toHaveBeenCalled();
    } finally {
      clickSpy.mockRestore();
      URL.createObjectURL = origCreate;
      URL.revokeObjectURL = origRevoke;
    }
  });

  it('shows an error toast when loading fails', async () => {
    adminAPI.getPayouts.mockRejectedValue(new Error('Network Error'));
    renderPage();
    await waitFor(() => expect(toastError).toHaveBeenCalledWith('Network Error'));
  });
});

describe('copyText', () => {
  it('uses the clipboard API when available', async () => {
    const writeText = vi.fn(() => Promise.resolve());
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true });
    await expect(copyText('123')).resolves.toBe(true);
    expect(writeText).toHaveBeenCalledWith('123');
  });

  it('falls back to selecting the text when clipboard fails', async () => {
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText: vi.fn(() => Promise.reject(new Error('denied'))) },
      configurable: true,
    });
    const origExec = document.execCommand;
    document.execCommand = vi.fn(() => false);
    const node = document.createElement('span');
    node.textContent = '0501234567';
    document.body.appendChild(node);
    try {
      await expect(copyText('0501234567', node)).resolves.toBe(false);
      expect(window.getSelection().toString()).toBe('0501234567');
    } finally {
      document.execCommand = origExec;
      node.remove();
    }
  });
});
