import { describe, it, expect } from 'vitest';
import { menoraZoneFromLabel } from './venueMaps';

describe('menoraZoneFromLabel', () => {
  it('reads Israeli ticket-site names: אולם = lower bowl, יציע = upper', () => {
    expect(menoraZoneFromLabel('אולם 5')).toBe('5 Lower');
    expect(menoraZoneFromLabel('יציע 5')).toBe('5 Upper');
    expect(menoraZoneFromLabel('גוש יציע 12')).toBe('12 Upper');
    expect(menoraZoneFromLabel('אולם12')).toBe('12 Lower');
  });
  it('reads seat-map numbers and VIP', () => {
    expect(menoraZoneFromLabel('105')).toBe('5 Lower');
    expect(menoraZoneFromLabel('312')).toBe('12 Upper');
    expect(menoraZoneFromLabel('VIP B')).toBe('VIP');
    expect(menoraZoneFromLabel('vip')).toBe('VIP');
  });
  it('returns null for anything else so the old normalizer still handles it', () => {
    expect(menoraZoneFromLabel('')).toBeNull();
    expect(menoraZoneFromLabel(null)).toBeNull();
    expect(menoraZoneFromLabel('5 עליון')).toBeNull();
    expect(menoraZoneFromLabel('יציע 13')).toBeNull();
    expect(menoraZoneFromLabel('200')).toBeNull();
  });
});
