import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import EventMobileBuyBar from './EventMobileBuyBar';

describe('EventMobileBuyBar', () => {
  it('shows the listing base price with no fee copy', async () => {
    const onBuy = vi.fn();
    render(
      <EventMobileBuyBar
        ticket={{ asking_price: '150.00', original_price: '150.00', currency: 'ILS' }}
        onBuy={onBuy}
      />
    );
    expect(screen.getByText(/₪\s*150(?!\.)/)).toBeInTheDocument();
    expect(screen.queryByText(/₪\s*161/)).not.toBeInTheDocument();
    expect(screen.queryByText(/דמי שירות/)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'לרכישה' }));
    expect(onBuy).toHaveBeenCalledTimes(1);
  });

  it('shows the fee-inclusive price with a label and the trust line when a fee percent is given', () => {
    render(
      <EventMobileBuyBar
        ticket={{ asking_price: '300.00', original_price: '300.00', currency: 'ILS' }}
        serviceFeePercent={7}
        onBuy={() => {}}
      />
    );
    expect(screen.getByText('₪321')).toBeInTheDocument();
    expect(screen.getByText('כולל עמלה')).toBeInTheDocument();
    expect(screen.getByText('הכסף נשמר אצלנו עד אחרי האירוע')).toBeInTheDocument();
  });

  it('renders nothing without a ticket', () => {
    const { container } = render(<EventMobileBuyBar ticket={null} onBuy={() => {}} />);
    expect(container.firstChild).toBeNull();
  });

  it('shows a scarcity cue when three or fewer tickets remain', () => {
    render(
      <EventMobileBuyBar
        ticket={{ asking_price: '90.00', currency: 'ILS' }}
        remainingCount={2}
        onBuy={() => {}}
      />
    );
    expect(screen.getByText('נשארו 2 כרטיסים בקבוצה הזו')).toBeInTheDocument();
  });

  it('sets body.has-buybar while mounted with a ticket and clears it on unmount', () => {
    const { unmount } = render(
      <EventMobileBuyBar ticket={{ asking_price: '90.00', currency: 'ILS' }} onBuy={() => {}} />
    );
    expect(document.body.classList.contains('has-buybar')).toBe(true);
    unmount();
    expect(document.body.classList.contains('has-buybar')).toBe(false);
  });

  it('does not set body.has-buybar without a ticket', () => {
    render(<EventMobileBuyBar ticket={null} onBuy={() => {}} />);
    expect(document.body.classList.contains('has-buybar')).toBe(false);
  });
});
