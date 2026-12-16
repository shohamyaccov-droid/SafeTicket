import { describe, it, expect } from 'vitest';
import {
  GENERIC_VENUES,
  findGenericVenue,
  genericZoneIdForSection,
  genericVenueSellSectionOptions,
  genericZoneIdFromTicket,
} from './genericVenueMaps';
import { generatedSectionOptionsForVenue } from './sellVenueSections';

const byKey = (k) => GENERIC_VENUES.find((v) => v.key === k);

describe('findGenericVenue', () => {
  it.each([
    ['היכל התרבות תל אביב, אולם לאוי', 'heichal-hatarbut-tlv'],
    ['בנייני האומה', 'binyanei-haooma'],
    ['אקספו תל אביב, ביתן 2', 'expo-tlv-pavilion-2'],
    ['אודיטוריום חיפה', 'haifa-auditorium'],
    ['האנגר 11', 'hangar-11'],
  ])('%s -> %s', (name, key) => {
    expect(findGenericVenue({ venue_detail: { name } })?.key).toBe(key);
  });

  it('ignores venues that have their own map or none', () => {
    for (const name of ['היכל מנורה מבטחים', 'פיס ארנה ירושלים', 'זאפה הרצליה', 'היכל התרבות מודיעין', 'אקספו תל אביב, ביתן 10']) {
      expect(findGenericVenue({ venue_detail: { name } })).toBeNull();
    }
    expect(findGenericVenue(null)).toBeNull();
    expect(findGenericVenue({})).toBeNull();
  });
});

describe('zone matching', () => {
  it('matches labels with dash/geresh variants', () => {
    const ht = byKey('heichal-hatarbut-tlv');
    expect(genericZoneIdForSection(ht, 'אולם- גוש א')).toBe(genericZoneIdForSection(ht, 'אולם - גוש א'));
    expect(genericZoneIdForSection(ht, 'אולם- גוש א')).not.toBeNull();
    expect(genericZoneIdForSection(ht, 'ב׳ עליון')).toBe(genericZoneIdForSection(ht, "ב' עליון"));
  });

  it('matches Expo bare letters and Binyanei HaUma spelling variants', () => {
    const ex = byKey('expo-tlv-pavilion-2');
    expect(genericZoneIdForSection(ex, 'א')).toBe(genericZoneIdForSection(ex, 'גוש א'));
    const bh = byKey('binyanei-haooma');
    expect(genericZoneIdForSection(bh, 'גזוזטרה ימין')).toBe(genericZoneIdForSection(bh, 'גזוזטרא ימין'));
  });

  it('returns null for unknown or empty sections', () => {
    const ha = byKey('haifa-auditorium');
    expect(genericZoneIdForSection(ha, 'גוש 99')).toBeNull();
    expect(genericZoneIdForSection(ha, '')).toBeNull();
    expect(genericZoneIdFromTicket(ha, { section: 'גוש מרכזי' })).toBe('ha-2');
    expect(genericZoneIdFromTicket(ha, null)).toBeNull();
  });
});

describe('config sanity', () => {
  it('zones have unique ids/labels and stay inside the viewBox', () => {
    for (const v of GENERIC_VENUES) {
      const [, , w, h] = v.viewBox.split(' ').map(Number);
      const ids = new Set(v.zones.map((z) => z.id));
      const labels = new Set(v.zones.map((z) => z.label));
      expect(ids.size).toBe(v.zones.length);
      expect(labels.size).toBe(v.zones.length);
      for (const z of v.zones) {
        expect(z.x).toBeGreaterThanOrEqual(0);
        expect(z.y).toBeGreaterThanOrEqual(36);
        expect(z.x + z.w).toBeLessThanOrEqual(w);
        expect(z.y + z.h).toBeLessThanOrEqual(h);
      }
    }
  });

  it('sell wizard offers the same sections as the map', () => {
    const opts = generatedSectionOptionsForVenue('האנגר 11');
    expect(opts.map((o) => o.value)).toEqual(['אולם', 'גלריה']);
    expect(genericVenueSellSectionOptions(byKey('heichal-hatarbut-tlv'))).toHaveLength(22);
  });
});
