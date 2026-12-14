/**
 * Shared venue-map section availability for social-proof coloring + bubbles.
 * Available listings win over taken when both exist in the same section.
 */

import { isListingGroupTaken } from './ticketAvailability';

/** Tailwind gray-300 — taken / disabled sections */
export const MAP_FILL_TAKEN = '#d1d5db';
/** Bright green — sections with buyable inventory */
export const MAP_FILL_AVAILABLE = '#4ade80';
/** Soft empty / no listing */
export const MAP_FILL_EMPTY = '#f3f4f6';
/** Hebrew label shown inside taken price bubbles (keeps map populated). */
export const MAP_TAKEN_BUBBLE_LABEL = 'נתפס';

export function isListingGroupBuyable(group) {
  if (!group) return false;
  if (isListingGroupTaken(group)) return false;
  return Number(group.available_count) > 0;
}

/**
 * @param {object} group
 * @param {(ticket: object, group: object) => string|null|undefined} getSectionId
 * @returns {Record<string, { status: 'available'|'taken', minPrice: number|null }>}
 */
export function buildSectionMapStatus(ticketGroups, getSectionId) {
  /** @type {Record<string, { status: 'available'|'taken', minPrice: number|null }>} */
  const out = {};
  for (const group of ticketGroups || []) {
    const first = group?.tickets?.[0];
    if (!first || typeof getSectionId !== 'function') continue;
    const sectionId = getSectionId(first, group);
    if (sectionId == null || sectionId === '') continue;
    const key = String(sectionId);
    const price = parseFloat(group.price);
    const minPrice = Number.isFinite(price) ? price : null;
    const buyable = isListingGroupBuyable(group);
    const taken = isListingGroupTaken(group);
    if (!buyable && !taken) continue;

    const prev = out[key];
    if (buyable) {
      if (!prev || prev.status !== 'available') {
        out[key] = { status: 'available', minPrice };
      } else if (
        minPrice != null &&
        (prev.minPrice == null || minPrice < prev.minPrice)
      ) {
        out[key] = { status: 'available', minPrice };
      }
    } else if (taken && (!prev || prev.status !== 'available')) {
      out[key] = {
        status: 'taken',
        minPrice:
          prev?.minPrice != null
            ? prev.minPrice
            : minPrice,
      };
    }
  }
  return out;
}

/** True when a Bloomfield/Jerusalem map row is permanently taken. */
export function mapRowIsTaken(row) {
  return isListingGroupTaken(row?.group);
}

/** True when a map row still has buyable seats. */
export function mapRowIsBuyable(row) {
  return isListingGroupBuyable(row?.group);
}

/**
 * Classify a block that has one or more listing rows.
 * @returns {'available'|'taken'|'empty'}
 */
export function classifyMapBlockRows(rows) {
  const list = Array.isArray(rows) ? rows : [];
  if (list.length === 0) return 'empty';
  if (list.some(mapRowIsBuyable)) return 'available';
  if (list.some(mapRowIsTaken)) return 'taken';
  return 'empty';
}

/* ------------------------------------------------------------------ */
/* Shared section visual states (price tiers, labels, a11y helpers)    */
/* ------------------------------------------------------------------ */

/** Lux palette: cheap = light, expensive = deep accent. Text on tier 3 must be light. */
export const MAP_TIER_FILLS = Object.freeze({
  1: '#c7d5f7',
  2: '#8aa3e6',
  3: '#1f3fa8',
});
export const MAP_TIER_LABEL_COLORS = Object.freeze({
  1: '#0b1a4a',
  2: '#0b1a4a',
  3: '#ffffff',
});
/** No-tickets: light grey base + diagonal hatch (pattern id is per-map via MapHatchDefs). */
export const MAP_FILL_NO_TICKETS = '#e5e7eb';
export const MAP_COLOR_NIGHT = '#040b1f';
export const MAP_COLOR_ACCENT = '#1f3fa8';
export const MAP_COLOR_COPPER = '#c9773a';

function finitePrices(prices) {
  return (Array.isArray(prices) ? prices : [])
    .map((p) => (typeof p === 'string' ? parseFloat(p) : p))
    .filter((p) => typeof p === 'number' && Number.isFinite(p) && p >= 0)
    .sort((a, b) => a - b);
}

/**
 * Terciles of this event's per-section minimum prices.
 * Returns the upper bounds of tier 1 and tier 2 (inclusive); everything above is tier 3.
 * @param {Array<number|string|null|undefined>} sectionMinPrices
 * @returns {{ t1: number, t2: number } | null} null when there are no prices
 */
export function computePriceTiers(sectionMinPrices) {
  const sorted = finitePrices(sectionMinPrices);
  const n = sorted.length;
  if (n === 0) return null;
  const at = (frac) => sorted[Math.min(n - 1, Math.max(0, Math.ceil(n * frac) - 1))];
  return { t1: at(1 / 3), t2: at(2 / 3) };
}

/** @returns {1|2|3} tier for a price (1 = cheapest). Missing tiers/price -> 1. */
export function getPriceTier(price, tiers) {
  const p = typeof price === 'string' ? parseFloat(price) : price;
  if (!tiers || typeof p !== 'number' || !Number.isFinite(p)) return 1;
  if (p <= tiers.t1) return 1;
  if (p <= tiers.t2) return 2;
  return 3;
}

/**
 * Single state for a section.
 * @returns {'selected'|'has-tickets'|'no-tickets'}
 */
export function getSectionVisualState({ hasTickets, isSelected }) {
  if (!hasTickets) return 'no-tickets';
  return isSelected ? 'selected' : 'has-tickets';
}

/** Index of the cheapest price among entries; ties all count as cheapest (returns the min value). */
export function cheapestPrice(sectionMinPrices) {
  const sorted = finitePrices(sectionMinPrices);
  return sorted.length ? sorted[0] : null;
}

/**
 * Hebrew accessible name for a map section.
 * "גוש 12, החל מ-240 ₪, 6 כרטיסים" / "גוש 12, אין כרטיסים"
 * @param {{ name: string, minPrice?: number|null, count?: number|null, currencySymbol?: string, prefix?: string }} p
 */
export function formatSectionAriaLabel({
  name,
  minPrice = null,
  count = null,
  currencySymbol = '₪',
  prefix = 'גוש',
}) {
  const base = `${prefix ? `${prefix} ` : ''}${String(name ?? '').trim()}`.trim();
  const n = Number(count);
  const hasCount = Number.isFinite(n) && n > 0;
  const price = typeof minPrice === 'string' ? parseFloat(minPrice) : minPrice;
  const hasPrice = typeof price === 'number' && Number.isFinite(price);
  if (!hasCount && !hasPrice) return `${base}, אין כרטיסים`;
  const parts = [base];
  if (hasPrice) {
    const shown = Number.isInteger(price) ? String(price) : price.toFixed(2);
    parts.push(`החל מ-${shown} ${currencySymbol}`);
  }
  if (hasCount) parts.push(n === 1 ? 'כרטיס אחד' : `${n} כרטיסים`);
  return parts.join(', ');
}

/** Text for the polite aria-live region. */
export function formatSelectionAnnouncement(label) {
  return label ? `נבחר ${label}` : '';
}

/** Enter / Space activation for role="button" SVG elements. */
export function activateOnKey(handler) {
  return (e) => {
    if (e.key === 'Enter' || e.key === ' ' || e.key === 'Spacebar') {
      e.preventDefault();
      handler(e);
    }
  };
}
