import { describe, expect, it } from 'vitest';
import { GEO_VENUES, venueBySlug } from '../data/venuesGeo';
import { buildOrganizationJsonLd, buildWebSiteJsonLd, SOCIAL_SAME_AS } from '../config/geoConfig';
import { geoLandingSeo } from '../content/geoLandingSeo';
import { filterLastMinuteEvents, filterTodayEvents, filterVenueEvents } from './geoEvents';

describe('geo event filters', () => {
  const now = new Date('2026-12-06T18:00:00+02:00');

  it('keeps events whose Jerusalem calendar date is today', () => {
    const events = [
      { id: 1, name: 'היום', date: '2026-12-06T21:00:00+02:00', status: 'פעיל' },
      { id: 2, name: 'מחר', date: '2026-12-07T21:00:00+02:00', status: 'פעיל' },
      { id: 3, name: 'בוטל', date: '2026-12-06T22:00:00+02:00', status: 'בוטל' },
    ];
    expect(filterTodayEvents(events, now).map((event) => event.id)).toEqual([1]);
  });

  it('keeps only the next 72 hours, in chronological order', () => {
    const events = [
      { id: 2, name: 'מאוחר', date: '2026-12-08T12:00:00+02:00', status: 'פעיל' },
      { id: 1, name: 'קרוב', date: '2026-12-07T10:00:00+02:00', status: 'פעיל' },
      { id: 3, name: 'רחוק', date: '2026-12-20T10:00:00+02:00', status: 'פעיל' },
    ];
    expect(filterLastMinuteEvents(events, now).map((event) => event.id)).toEqual([1, 2]);
  });

  it('matches Pais Arena listings by alias', () => {
    const venue = venueBySlug('pais-arena-jerusalem');
    const events = [
      { id: 1, name: 'הופעה', date: '2099-06-01T20:00:00+03:00', venue: 'פיס ארנה ירושלים', status: 'פעיל' },
      { id: 2, name: 'אחר', date: '2099-06-01T20:00:00+03:00', venue: 'היכל מנורה מבטחים', status: 'פעיל' },
    ];
    expect(filterVenueEvents(events, venue).map((event) => event.id)).toEqual([1]);
    expect(GEO_VENUES).toHaveLength(6);
  });
});

describe('organization sameAs', () => {
  it('includes the Trustpilot profile', () => {
    const data = buildOrganizationJsonLd('https://tradetix.co.il');
    expect(data['@type']).toBe('Organization');
    expect(data.sameAs).toEqual(SOCIAL_SAME_AS);
    expect(data.sameAs.some((url) => url.includes('trustpilot.com/review/tradetix.co.il'))).toBe(true);
    expect(data.areaServed).toBe('IL');
    expect(data.taxID).toBe('213116213');
    expect(data.aggregateRating).toBeUndefined();
    expect(data.contactPoint.some((point) => point.email === 'tradetix.support@gmail.com')).toBe(true);
    expect(data.contactPoint.some((point) => point.url === 'https://wa.me/972557214170')).toBe(true);
    const website = buildWebSiteJsonLd('https://tradetix.co.il', 'זירה');
    expect(website.potentialAction['@type']).toBe('SearchAction');
    expect(website.potentialAction.target.urlTemplate).toContain('?q={search_term_string}');
    const landing = geoLandingSeo('/today', 'https://tradetix.co.il');
    expect(landing.canonical_url).toBe('https://tradetix.co.il/today');
    expect(landing.json_ld['@type']).toBe('FAQPage');
  });
});
