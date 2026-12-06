import { describe, expect, it } from 'vitest';
import { render, waitFor } from '@testing-library/react';
import { HelmetProvider } from 'react-helmet-async';
import PageSeo from './PageSeo';
import { buildOrganizationJsonLd, buildWebSiteJsonLd } from '../config/geoConfig';

function jsonLdTypes() {
  return [...document.querySelectorAll('script[type="application/ld+json"]')].map((el) => {
    return JSON.parse(el.textContent)['@type'];
  });
}

describe('homepage JSON-LD after mount', () => {
  it('keeps WebSite and Organization after a head cleanup', async () => {
    const stale = document.createElement('script');
    stale.type = 'application/ld+json';
    stale.id = 'tradetix-jsonld';
    stale.text = JSON.stringify({ '@type': 'BreadcrumbList' });
    document.head.appendChild(stale);

    render(
      <HelmetProvider>
        <PageSeo
          title="TradeTix"
          description="זירה"
          path="/"
          jsonLd={buildWebSiteJsonLd('https://tradetix.co.il', 'זירה')}
          extraJsonLd={[buildOrganizationJsonLd('https://tradetix.co.il')]}
          breadcrumbs={[{ name: 'דף הבית', path: '/' }]}
        />
      </HelmetProvider>,
    );

    await waitFor(() => {
      expect(jsonLdTypes()).toEqual(expect.arrayContaining(['WebSite', 'Organization', 'BreadcrumbList']));
    });

    document.getElementById('tradetix-jsonld')?.remove();
    document.getElementById('tradetix-extra-jsonld-0')?.remove();

    await waitFor(() => {
      expect(jsonLdTypes()).toEqual(expect.arrayContaining(['WebSite', 'Organization', 'BreadcrumbList']));
    });
  });
});
