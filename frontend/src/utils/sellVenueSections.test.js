import { describe, expect, it } from 'vitest';
import { generatedSectionOptionsForVenue } from './sellVenueSections';

describe('sellVenueSections labels', () => {
  it('never doubles the גוש prefix', () => {
    const options = generatedSectionOptionsForVenue('היכל מנורה מבטחים');
    expect(options.length).toBeGreaterThan(0);
    options.forEach((o) => expect(o.label).not.toMatch(/גוש\s+גוש/));
  });
});
