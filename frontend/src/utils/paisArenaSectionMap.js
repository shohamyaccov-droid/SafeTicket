import { PAIS_ARENA_SECTIONS } from './paisArenaInteractiveGeometry';

const SECTION_BY_ID = Object.fromEntries(PAIS_ARENA_SECTIONS.map((s) => [s.id, s]));

function ticketSectionText(ticket) {
  if (!ticket) return '';
  return String(
    ticket.section_detail?.name
      || ticket.section
      || ticket.venue_section
      || ticket.block
      || '',
  ).trim();
}

/**
 * Map a Django ticket section string (גוש 2, אולם 2, 102, 2 עליון, VIP A)
 * onto a geometry id in paisArenaInteractiveGeometry.
 */
export function extractPaisArenaSectionId(ticket) {
  const s = ticketSectionText(ticket);
  if (!s) return null;
  const compact = s.replace(/\s+/g, ' ');

  if (/vip|ויפ/i.test(compact)) {
    if (SECTION_BY_ID.vip) return 'vip';
    const letter = compact.match(/vip\s*[-:]?\s*([a-g])/i)?.[1];
    if (letter) {
      const id = `vip-${letter.toUpperCase()}`;
      if (SECTION_BY_ID[id]) return id;
    }
  }

  const isUpper = /עליון|יציע|גלריה|upper/i.test(compact);
  const isLower = /תחתון|אולם|lower/i.test(compact);

  const m3 = compact.match(/\b([13]\d{2})\b/);
  if (m3) {
    const n = parseInt(m3[1], 10);
    if (n >= 301 && n <= 330) {
      const i = n - 300;
      if (SECTION_BY_ID[`upper-${i}`]) return `upper-${i}`;
    }
    if (n >= 101 && n <= 122) {
      const i = n - 100;
      if (SECTION_BY_ID[`lower-${i}`]) return `lower-${i}`;
      if (SECTION_BY_ID[`floor-${i}`]) return `floor-${i}`;
    }
  }

  const mNum = compact.match(/(\d{1,2})/);
  if (!mNum) return null;
  const n = parseInt(mNum[1], 10);
  if (!Number.isFinite(n) || n < 1) return null;

  if (isUpper && SECTION_BY_ID[`upper-${n}`]) return `upper-${n}`;
  if (isLower && SECTION_BY_ID[`lower-${n}`]) return `lower-${n}`;
  if (SECTION_BY_ID[`floor-${n}`]) return `floor-${n}`;
  if (SECTION_BY_ID[`lower-${n}`]) return `lower-${n}`;
  if (SECTION_BY_ID[`upper-${n}`]) return `upper-${n}`;
  return null;
}

export function enrichPaisArenaGroup(group) {
  const t = group?.tickets?.[0];
  return {
    sectionId: extractPaisArenaSectionId(t),
  };
}

export const PAIS_ARENA_LOWER_VALUES = Array.from({ length: 12 }, (_, i) => `${i + 1} תחתון`);
export const PAIS_ARENA_UPPER_VALUES = Array.from({ length: 12 }, (_, i) => `${i + 1} עליון`);
export const PAIS_ARENA_SECTION_VALUES = [...PAIS_ARENA_LOWER_VALUES, ...PAIS_ARENA_UPPER_VALUES];

export function paisArenaSectionOptions() {
  const lower = PAIS_ARENA_LOWER_VALUES.map((value) => ({
    value,
    label: `גוש ${value} (אולם)`,
    group: 'תחתון (אולם)',
    structured: false,
  }));
  const upper = PAIS_ARENA_UPPER_VALUES.map((value) => ({
    value,
    label: `גוש ${value} (יציע)`,
    group: 'עליון (יציע)',
    structured: false,
  }));
  return [...lower, ...upper];
}

export function paisArenaSectionLabel(sectionId) {
  const match = String(sectionId || '').match(/^(lower|upper)-(\d{1,2})$/);
  if (!match) return '';
  const tier = match[1] === 'lower' ? 'תחתון' : 'עליון';
  return `${match[2]} ${tier}`;
}

export function paisArenaSectionTooltip(sectionId) {
  const label = paisArenaSectionLabel(sectionId);
  if (!label) return '';
  return label.endsWith('תחתון') ? `גוש ${label} (אולם)` : `גוש ${label} (יציע)`;
}

/** Map ticket OCR / free text onto `N תחתון` or `N עליון`. Unmapped values stay unchanged. */
export function suggestPaisArenaSectionFromText(text) {
  const s = String(text || '').replace(/\s+/g, ' ');
  if (!s.trim()) return '';
  const ranged = (n, tier) => (n >= 1 && n <= 12 ? `${n} ${tier}` : '');
  const upper = s.match(/(?:אולם\s*עליון|יציע)\s*(\d{1,2})\b/) || s.match(/\b(\d{1,2})\s*עליון\b/);
  if (upper) return ranged(Number(upper[1]), 'עליון');
  const lower = s.match(/(?:אולם\s*תחתון|אולם)\s*(\d{1,2})\b/) || s.match(/\b(\d{1,2})\s*תחתון\b/);
  if (lower) return ranged(Number(lower[1]), 'תחתון');
  const code = s.match(/\b(30[1-9]|31[0-2]|10[1-9]|11[0-2])\b/);
  if (!code) return '';
  const n = Number(code[1]);
  if (n >= 301) return `${n - 300} עליון`;
  return `${n - 100} תחתון`;
}
