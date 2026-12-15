import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { HelmetProvider } from 'react-helmet-async';
import { describe, expect, it } from 'vitest';
import HowItWorksPage from './HowItWorksPage';
import { getStaticPageSeo } from '../content/staticPagesSeo';

describe('HowItWorksPage', () => {
  it('renders semantic headings, numbered steps, and target keywords', () => {
    const { container } = render(
      <HelmetProvider>
        <MemoryRouter>
          <HowItWorksPage />
        </MemoryRouter>
      </HelmetProvider>,
    );
    expect(
      screen.getByRole('heading', {
        level: 1,
        name: 'איך זה עובד? המדריך המלא לקנייה ומכירת כרטיסים ב-TradeTix',
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('heading', {
        level: 2,
        name: 'נתקעתם עם כרטיס? איך למכור כרטיס להופעה ב-3 צעדים פשוטים',
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('heading', {
        level: 2,
        name: 'איך לקנות כרטיסים יד שניה בראש שקט?',
      }),
    ).toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 2, name: 'למה לבחור ב-TradeTix?' })).toBeInTheDocument();
    expect(container.querySelectorAll('ol').length).toBeGreaterThanOrEqual(2);
    expect(container.querySelectorAll('ul').length).toBeGreaterThanOrEqual(1);
    expect(container.textContent).toContain('איך למכור כרטיס');
    expect(container.textContent).toContain('כרטיסים יד שניה');
    expect(container.textContent).toContain('תשלום מאובטח');
    expect(container.textContent).toContain('מוחזק אצלנו');
    expect(container.textContent).toContain('36 שעות');
    expect(screen.getByRole('heading', { level: 2, name: 'עובדות מרכזיות' })).toBeInTheDocument();
    expect(container.querySelector('dl')).not.toBeNull();
    expect(container.textContent).toContain('חלון מחלוקת');
    expect(container.textContent).toContain('7%');
    expect(container.textContent).not.toContain('ישירות לאחר אישור העסקה');
  });

  it('puts the same facts in crawler HTML and FAQ schema', () => {
    const seo = getStaticPageSeo('/how-it-works', 'https://tradetix.co.il');
    expect(seo.crawler_html).toContain('<dl>');
    expect(seo.crawler_html).toContain('36 שעות');
    expect(seo.crawler_html).toContain('7%');
    const buyer = getStaticPageSeo('/buyer-guarantee', 'https://tradetix.co.il');
    expect(buyer.crawler_html).toContain('חלון מחלוקת');
    const faq = getStaticPageSeo('/faq', 'https://tradetix.co.il');
    const postponed = faq.json_ld.mainEntity.find((item) => item.name.includes('נדחה'));
    expect(postponed.acceptedAnswer.text).toContain('100%');
    expect(postponed.acceptedAnswer.text).not.toContain('אין החזר אוטומטי');
  });
});
