import { render, screen } from '@testing-library/react';
import { HelmetProvider } from 'react-helmet-async';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import TodayEventsPage from './TodayEventsPage';
import LastMinuteEventsPage from './LastMinuteEventsPage';

vi.mock('../services/api', () => ({
  eventAPI: {
    getEvents: vi.fn(async () => ({
      data: [
        {
          id: 6,
          slug: 'show-2026-12-06',
          name: 'הופעה היום',
          date: `${new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Jerusalem', year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date())}T12:00:00+02:00`,
          city: 'תל אביב',
          status: 'פעיל',
        },
      ],
    })),
  },
}));

function renderPage(node) {
  return render(
    <HelmetProvider>
      <MemoryRouter>{node}</MemoryRouter>
    </HelmetProvider>,
  );
}

describe('GEO landing pages', () => {
  it('shows the real date on a single-date today card', async () => {
    renderPage(<TodayEventsPage />);
    expect(await screen.findByRole('heading', { name: 'הופעות ואירועים היום בישראל' })).toBeInTheDocument();
    expect(screen.queryByText('תאריך')).not.toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/1\s*תאריך/);
  });

  it('renders the last-minute FAQ', async () => {
    renderPage(<LastMinuteEventsPage />);
    expect(await screen.findByRole('heading', { name: 'כרטיסים של הדקה ה-90' })).toBeInTheDocument();
    expect(screen.getByText(/האם בטוח לקנות כרטיס דיגיטלי/)).toBeInTheDocument();
  });
});
