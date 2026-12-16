import { describe, it, expect } from 'vitest';
import { collapseByPerformer } from './homeLuxUtils';

const now = new Date(2026, 11, 16, 12, 0);
const day = (d) => new Date(2026, 11, 16 + d, 21, 0).toISOString();
const ev = (id, artist, d) => ({ id, artist, date: day(d) });
const keyOf = (e) => e.artist;

describe('collapseByPerformer', () => {
  it('merges a performer\'s shows into one card at their best-ranked position', () => {
    const out = collapseByPerformer(
      [ev(1, 'osher', 20), ev(2, 'ishay', 30), ev(3, 'osher', 21), ev(4, 'osher', 22)],
      keyOf,
      { now }
    );
    expect(out.map((x) => x.type)).toEqual(['group', 'event']);
    expect(out[0].events.map((e) => e.id)).toEqual([1, 3, 4]);
    expect(out[1].event.id).toBe(2);
  });

  it('keeps last-minute shows (within 7 days) as their own cards', () => {
    const out = collapseByPerformer([ev(1, 'osher', 2), ev(2, 'osher', 20), ev(3, 'osher', 25)], keyOf, { now });
    expect(out).toHaveLength(2);
    expect(out[0]).toMatchObject({ type: 'event', event: { id: 1 } });
    expect(out[1].type).toBe('group');
    expect(out[1].events.map((e) => e.id)).toEqual([2, 3]);
  });

  it('a performer with one future show stays a plain event card', () => {
    const out = collapseByPerformer([ev(1, 'osher', 2), ev(2, 'osher', 20)], keyOf, { now });
    expect(out.map((x) => x.type)).toEqual(['event', 'event']);
  });

  it('respects the limit and handles empty input', () => {
    const many = Array.from({ length: 20 }, (_, i) => ev(i, `a${i}`, 30));
    expect(collapseByPerformer(many, keyOf, { now, limit: 8 })).toHaveLength(8);
    expect(collapseByPerformer([], keyOf, { now })).toEqual([]);
    expect(collapseByPerformer(null, keyOf, { now })).toEqual([]);
  });
});

describe('collapseByPerformer with lastMinuteDays -1', () => {
  it('groups every show, even ones in the next few days', () => {
    const out = collapseByPerformer([ev(1, 'osher', 6), ev(2, 'osher', 7), ev(3, 'osher', 8)], keyOf, {
      now,
      lastMinuteDays: -1,
    });
    expect(out).toHaveLength(1);
    expect(out[0].events.map((e) => e.id)).toEqual([1, 2, 3]);
  });
});
