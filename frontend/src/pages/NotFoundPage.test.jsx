import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { HelmetProvider } from 'react-helmet-async';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import NotFoundPage from './NotFoundPage';
import { artistAPI } from '../services/api';

vi.mock('../services/api', () => ({ artistAPI: { getArtists: vi.fn() } }));

afterEach(() => {
  cleanup();
  artistAPI.getArtists.mockReset();
});

function Where() {
  const loc = useLocation();
  return <div data-testid="where">{loc.pathname + loc.search}</div>;
}

function renderPage() {
  if (!artistAPI.getArtists.getMockImplementation()) artistAPI.getArtists.mockResolvedValue({ data: [] });
  return render(
    <HelmetProvider>
      <MemoryRouter initialEntries={['/nope']}>
        <Routes>
          <Route path="/nope" element={<NotFoundPage />} />
          <Route path="*" element={<Where />} />
        </Routes>
      </MemoryRouter>
    </HelmetProvider>,
  );
}

describe('NotFoundPage', () => {
  it('shows at most 3 popular artist chips', async () => {
    artistAPI.getArtists.mockResolvedValue({
      data: [1, 2, 3, 4].map((i) => ({ id: i, slug: `a${i}`, name: `אמן ${i}` })),
    });
    renderPage();
    const chips = await screen.findAllByRole('link', { name: /^אמן \d$/ });
    expect(chips).toHaveLength(3);
    expect(chips[0]).toHaveAttribute('href', '/artist/a1');
  });

  it('renders no chips when the artists request fails', async () => {
    artistAPI.getArtists.mockRejectedValue(new Error('network'));
    renderPage();
    expect(await screen.findByRole('heading', { level: 1, name: 'העמוד לא נמצא' })).toBeInTheDocument();
    expect(screen.queryByLabelText('אמנים פופולריים')).toBeNull();
  });

  it('shows the Hebrew title and a home link', () => {
    renderPage();
    expect(screen.getByRole('heading', { level: 1, name: 'העמוד לא נמצא' })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'חזרה לעמוד הבית' })).toHaveAttribute('href', '/');
  });

  it('navigates to /?q= with the encoded query', async () => {
    renderPage();
    await userEvent.type(screen.getByRole('searchbox', { name: 'חיפוש אירועים' }), 'עומר אדם');
    await userEvent.click(screen.getByRole('button', { name: 'חפש' }));
    expect(screen.getByTestId('where')).toHaveTextContent('/?q=' + encodeURIComponent('עומר אדם'));
  });

  it('goes home without a query string when the search is empty', async () => {
    renderPage();
    await userEvent.click(screen.getByRole('button', { name: 'חפש' }));
    expect(screen.getByTestId('where')).toHaveTextContent(/^\/$/);
  });
});
