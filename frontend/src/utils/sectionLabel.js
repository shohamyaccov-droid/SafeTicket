/**
 * "גוש X" for a seat section, without doubling the word when the seller already typed it
 * (sections are stored as entered, e.g. "יא" or "גוש יא").
 */
export function withSectionPrefix(section) {
  const s = String(section ?? '').trim();
  if (!s) return '';
  return /^גוש(\s|$)/.test(s) ? s : `גוש ${s}`;
}
