import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import BloomfieldTicketListPanel from './BloomfieldTicketListPanel';

const buyableGroup = {
  id: 'g1',
  listing_group_id: 'g1',
  available_count: 2,
  split_type: 'any',
  tickets: [
    {
      id: 11,
      asking_price: '90.00',
      original_price: '90.00',
      section: 'A',
      row: '3',
      allow_negotiation: true,
      status: 'active',
    },
  ],
};

describe('BloomfieldTicketListPanel buy CTA', () => {
  it('shows לרכישה on the collapsed row without expanding', async () => {
    const onBuy = vi.fn();
    render(
      <BloomfieldTicketListPanel
        rows={[
          {
            stableId: 'g1',
            group: buyableGroup,
            firstTicket: buyableGroup.tickets[0],
            bloomfield: { row: '3', sectionId: 'A', zone: 'north', blockId: 'n1' },
          },
        ]}
        onBuy={onBuy}
        onOffer={vi.fn()}
        onToggleRow={vi.fn()}
        onHoverRow={vi.fn()}
        onListingQuantityChange={vi.fn()}
        onOpenFilters={vi.fn()}
        isSellerFn={() => false}
        user={null}
        totalListingsBeforeQuantityFilter={1}
      />
    );
    const buy = screen.getByRole('button', { name: 'לרכישה' });
    expect(buy).toBeVisible();
    expect(screen.queryByText('כמות')).not.toBeInTheDocument();
    await userEvent.click(buy);
    expect(onBuy).toHaveBeenCalledTimes(1);
    // 90 + 7% service fee (same buyerChargeFromBase math as checkout) = 96.3, shown rounded
    expect(screen.getByText(/₪\s*96(?!\d)/)).toBeInTheDocument();
    expect(screen.getByText('כולל עמלה')).toBeInTheDocument();
    expect(screen.queryByText(/₪\s*90(?!\.)/)).not.toBeInTheDocument();
    expect(screen.queryByText('הכסף נשמר אצלנו עד אחרי האירוע')).not.toBeInTheDocument();
  });

  it('greys out a cart-locked listing and shows the Hebrew countdown instead of Buy', () => {
    const lockedUntil = new Date(Date.now() + 90_000).toISOString();
    const lockedGroup = {
      id: 'g-lock',
      listing_group_id: 'g-lock',
      available_count: 0,
      is_cart_locked: true,
      locked_until: lockedUntil,
      split_type: 'any',
      tickets: [
        {
          id: 22,
          asking_price: '90.00',
          original_price: '90.00',
          section: 'A',
          row: '3',
          status: 'reserved',
          is_locked: true,
          locked_until: lockedUntil,
        },
      ],
    };
    render(
      <BloomfieldTicketListPanel
        rows={[
          {
            stableId: 'g-lock',
            group: lockedGroup,
            firstTicket: lockedGroup.tickets[0],
            bloomfield: { row: '3', sectionId: 'A', zone: 'north', blockId: 'n1' },
          },
        ]}
        onBuy={vi.fn()}
        onOffer={vi.fn()}
        onToggleRow={vi.fn()}
        onHoverRow={vi.fn()}
        onListingQuantityChange={vi.fn()}
        onOpenFilters={vi.fn()}
        isSellerFn={() => false}
        user={null}
        totalListingsBeforeQuantityFilter={1}
      />,
    );
    expect(screen.queryByRole('button', { name: 'לרכישה' })).not.toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent(/מישהו בתהליך קנייה\. משתחרר בעוד/);
    expect(screen.getByText(/הכרטיס נעול לשתי דקות בזמן שמישהו משלם/)).toBeInTheDocument();
  });
});
