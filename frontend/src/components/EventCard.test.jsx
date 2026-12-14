import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import EventCard from './EventCard';

const event = {
  id: 8,
  slug: 'last-show',
  name: 'הופעה אחרונה',
  date: '2026-09-10T20:00:00+03:00',
  venue: 'בלומפילד',
  city: 'תל אביב',
  waitlist_count: 5,
};

function renderCard(props = {}) {
  const onNavigate = vi.fn();
  const view = render(
    <MemoryRouter>
      <EventCard
        event={event}
        formatEventDateHe={() => '10 בספטמבר'}
        onNavigate={onNavigate}
        variant="lastMinute"
        {...props}
      />
    </MemoryRouter>,
  );
  return { ...view, onNavigate };
}

describe('EventCard dual CTAs and FOMO', () => {
  it('shows buy and sell links without navigating the card on sell click', async () => {
    const user = userEvent.setup();
    const { onNavigate } = renderCard({ variant: 'default' });
    const buy = screen.getByRole('link', { name: 'לרכישת כרטיסים' });
    const sell = screen.getByRole('link', { name: 'מכירת כרטיס' });
    expect(buy).toHaveAttribute('href', '/event/last-show');
    expect(sell).toHaveAttribute('href', '/sell/new?event=8');
    await user.click(sell);
    expect(onNavigate).not.toHaveBeenCalled();
  });

  it('exposes the title as a real link to the event page and navigates from city or date clicks', async () => {
    const user = userEvent.setup();
    const { onNavigate, container } = renderCard({ variant: 'default', hasListings: true });
    const titleLink = screen.getByRole('link', { name: 'הופעה אחרונה' });
    expect(titleLink).toHaveAttribute('href', '/event/last-show');
    expect(container.querySelectorAll('a a')).toHaveLength(0);
    await user.click(screen.getByText('תל אביב'));
    await user.click(screen.getByText('מועדים קרובים'));
    expect(onNavigate).toHaveBeenCalledTimes(2);
  });

  it('shows the fee-inclusive starting price only when the API provides it', () => {
    const { unmount } = renderCard({ event: { ...event, min_price: '100.00', min_price_with_fee: '112.00' } });
    expect(screen.getByText('החל מ-₪112, כולל עמלה')).toBeInTheDocument();
    unmount();
    renderCard({ event: { ...event, min_price: null, min_price_with_fee: null } });
    expect(screen.queryByText(/החל מ/)).not.toBeInTheDocument();
  });

  it('shows the event title, city, and upcoming-date count from the event', () => {
    renderCard({ variant: 'default', hasListings: true });
    expect(screen.getByText('הופעה אחרונה')).toBeInTheDocument();
    expect(screen.getByText('תל אביב')).toBeInTheDocument();
    expect(screen.getByText('מועדים קרובים')).toBeInTheDocument();
    expect(screen.getByText('10.09')).toBeInTheDocument();
    expect(screen.queryByText('תאריך')).not.toBeInTheDocument();
    expect(screen.queryByText('1 תאריך')).not.toBeInTheDocument();
  });

  it('drops a repeated city from the visible title and keeps the city line', () => {
    renderCard({
      event: { ...event, name: 'היסטריה - ירושלים', city: 'ירושלים' },
    });
    expect(screen.getByText('היסטריה')).toBeInTheDocument();
    expect(screen.getByText('ירושלים')).toBeInTheDocument();
    expect(screen.queryByText('היסטריה - ירושלים')).not.toBeInTheDocument();
  });
});

describe('EventCard photo and waitlist pill', () => {
  it('shows a compact single-line waitlist pill and hides it at zero', () => {
    const { unmount } = renderCard({ event: { ...event, waitlist_count: 2 } });
    expect(screen.getByText('2 ממתינים לכרטיס')).toBeInTheDocument();
    expect(screen.queryByText(/ברשימת ההמתנה/)).not.toBeInTheDocument();
    unmount();
    const one = renderCard({ event: { ...event, waitlist_count: 1 } });
    expect(screen.getByText('אדם אחד ממתין')).toBeInTheDocument();
    one.unmount();
    renderCard({ event: { ...event, waitlist_count: 0 } });
    expect(screen.queryByText(/ממתינ/)).not.toBeInTheDocument();
  });

  it('renders a lazy decorative photo from the event or its artist and falls back to the letter on error', () => {
    const { container } = renderCard({
      event: { ...event, image_url: '', artist_detail: { image_url: 'https://cdn.example.com/a.jpg' } },
    });
    const img = container.querySelector('img.ta-img');
    expect(img).not.toBeNull();
    expect(img).toHaveAttribute('src', 'https://cdn.example.com/a.jpg');
    expect(img).toHaveAttribute('alt', '');
    expect(img).toHaveAttribute('loading', 'lazy');
    expect(img).toHaveAttribute('decoding', 'async');
    fireEvent.error(img);
    expect(container.querySelector('img.ta-img')).toBeNull();
    expect(container.querySelector('.ta .lt')).not.toBeNull();
  });

  it('keeps the gradient and letter when there is no image', () => {
    const { container } = renderCard();
    expect(container.querySelector('img.ta-img')).toBeNull();
    expect(container.querySelector('.ta .lt')).not.toBeNull();
  });
});
