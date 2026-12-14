import { afterEach, describe, expect, it } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { HelmetProvider } from 'react-helmet-async';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import NotFoundPage from './NotFoundPage';

afterEach(() => cleanup());

function Where() {
  const loc = useLocation();
  return <div data-testid="where">{loc.pathname + loc.search}</div>;
}

function renderPage() {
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
