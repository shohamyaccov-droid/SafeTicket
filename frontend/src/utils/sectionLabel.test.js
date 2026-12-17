import { describe, expect, it } from 'vitest';
import { withSectionPrefix } from './sectionLabel';

describe('withSectionPrefix', () => {
  it('adds the prefix to a bare section', () => {
    expect(withSectionPrefix('יא')).toBe('גוש יא');
    expect(withSectionPrefix('12')).toBe('גוש 12');
  });
  it('does not double an existing prefix', () => {
    expect(withSectionPrefix('גוש יא')).toBe('גוש יא');
    expect(withSectionPrefix('  גוש 3 עליון ')).toBe('גוש 3 עליון');
  });
  it('keeps words that only start with the same letters', () => {
    expect(withSectionPrefix('גושן')).toBe('גוש גושן');
  });
  it('returns empty for empty input', () => {
    expect(withSectionPrefix('')).toBe('');
    expect(withSectionPrefix(null)).toBe('');
  });
});
