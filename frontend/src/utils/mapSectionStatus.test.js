import { describe, expect, it, vi } from 'vitest';
import {
  buildSectionMapStatus,
  classifyMapBlockRows,
  isListingGroupBuyable,
  MAP_TAKEN_BUBBLE_LABEL,
  computePriceTiers,
  getPriceTier,
  getSectionVisualState,
  cheapestPrice,
  formatSectionAriaLabel,
  formatSelectionAnnouncement,
  activateOnKey,
} from './mapSectionStatus';

describe('mapSectionStatus', () => {
  const getSectionId = (t) => t.section;

  it('marks buyable sections available and prefers their min price', () => {
    const status = buildSectionMapStatus(
      [
        {
          price: 200,
          available_count: 2,
          tickets: [{ section: 'A', status: 'active' }],
        },
        {
          price: 150,
          available_count: 1,
          tickets: [{ section: 'A', status: 'active' }],
        },
      ],
      getSectionId
    );
    expect(status.A).toEqual({ status: 'available', minPrice: 150 });
    expect(isListingGroupBuyable({ available_count: 2, tickets: [{ status: 'active' }] })).toBe(
      true
    );
  });

  it('marks taken-only sections as taken', () => {
    const status = buildSectionMapStatus(
      [
        {
          price: 90,
          available_count: 0,
          is_taken: true,
          tickets: [{ section: 'B', status: 'taken' }],
        },
      ],
      getSectionId
    );
    expect(status.B.status).toBe('taken');
    expect(MAP_TAKEN_BUBBLE_LABEL).toBe('נתפס');
  });

  it('lets available win over taken in the same section', () => {
    const status = buildSectionMapStatus(
      [
        {
          price: 80,
          available_count: 0,
          tickets: [{ section: 'C', status: 'taken' }],
        },
        {
          price: 120,
          available_count: 1,
          tickets: [{ section: 'C', status: 'active' }],
        },
      ],
      getSectionId
    );
    expect(status.C).toEqual({ status: 'available', minPrice: 120 });
  });

  it('classifies block rows with available beating taken', () => {
    expect(
      classifyMapBlockRows([
        { group: { available_count: 0, tickets: [{ status: 'taken' }] } },
        { group: { available_count: 2, tickets: [{ status: 'active' }] } },
      ])
    ).toBe('available');
    expect(
      classifyMapBlockRows([
        { group: { available_count: 0, is_taken: true, tickets: [{ status: 'taken' }] } },
      ])
    ).toBe('taken');
    expect(classifyMapBlockRows([])).toBe('empty');
  });

  describe('price tiers', () => {
    it('splits section min prices into terciles', () => {
      const tiers = computePriceTiers([100, 120, 150, 200, 240, 400]);
      expect(tiers).toEqual({ t1: 120, t2: 200 });
      expect([100, 120, 150, 200, 240, 400].map((p) => getPriceTier(p, tiers))).toEqual([
        1, 1, 2, 2, 3, 3,
      ]);
    });

    it('handles empty, single, equal and bad inputs', () => {
      expect(computePriceTiers([])).toBeNull();
      expect(computePriceTiers(null)).toBeNull();
      expect(computePriceTiers([null, undefined, NaN, 'x'])).toBeNull();
      expect(getPriceTier(100, null)).toBe(1);
      const single = computePriceTiers([250]);
      expect(getPriceTier(250, single)).toBe(1);
      const same = computePriceTiers([90, 90, 90]);
      expect(getPriceTier(90, same)).toBe(1);
      expect(getPriceTier('abc', single)).toBe(1);
    });

    it('accepts numeric strings and finds the cheapest price', () => {
      expect(computePriceTiers(['10', '20', '30'])).toEqual({ t1: 10, t2: 20 });
      expect(cheapestPrice([300, '120', null, 500])).toBe(120);
      expect(cheapestPrice([])).toBeNull();
    });
  });

  describe('labels and states', () => {
    it('formats Hebrew aria labels', () => {
      expect(formatSectionAriaLabel({ name: '12', minPrice: 240, count: 6 })).toBe(
        'גוש 12, החל מ-240 ₪, 6 כרטיסים'
      );
      expect(formatSectionAriaLabel({ name: '12', minPrice: 240, count: 1 })).toBe(
        'גוש 12, החל מ-240 ₪, כרטיס אחד'
      );
      expect(formatSectionAriaLabel({ name: '12' })).toBe('גוש 12, אין כרטיסים');
      expect(formatSectionAriaLabel({ name: '12', minPrice: null, count: 0 })).toBe(
        'גוש 12, אין כרטיסים'
      );
      expect(formatSectionAriaLabel({ name: 'VIP', prefix: '', minPrice: 99.5, count: 2 })).toBe(
        'VIP, החל מ-99.50 ₪, 2 כרטיסים'
      );
      expect(formatSectionAriaLabel({ name: 'אורקסטרה', minPrice: 10, currencySymbol: '$' })).toBe(
        'גוש אורקסטרה, החל מ-10 $'
      );
    });

    it('announces selection and derives visual state', () => {
      expect(formatSelectionAnnouncement('גוש 12, אין כרטיסים')).toBe('נבחר גוש 12, אין כרטיסים');
      expect(formatSelectionAnnouncement('')).toBe('');
      expect(getSectionVisualState({ hasTickets: false, isSelected: true })).toBe('no-tickets');
      expect(getSectionVisualState({ hasTickets: true, isSelected: true })).toBe('selected');
      expect(getSectionVisualState({ hasTickets: true, isSelected: false })).toBe('has-tickets');
    });

    it('activates on Enter and Space only', () => {
      const fn = vi.fn();
      const handler = activateOnKey(fn);
      const mk = (key) => ({ key, preventDefault: vi.fn() });
      handler(mk('Enter'));
      handler(mk(' '));
      handler(mk('a'));
      expect(fn).toHaveBeenCalledTimes(2);
    });
  });
});
