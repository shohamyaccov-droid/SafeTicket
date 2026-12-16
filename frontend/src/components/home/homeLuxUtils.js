import { formatExactAmountForCurrency } from '../../utils/priceFormat';
import { eventCategoryKey } from '../../utils/homeDiscover';

const MONTHS_SHORT = ['ינו׳', 'פבר׳', 'מרץ', 'אפר׳', 'מאי', 'יוני', 'יולי', 'אוג׳', 'ספט׳', 'אוק׳', 'נוב׳', 'דצמ׳'];
const WEEKDAYS_SHORT = ['א׳', 'ב׳', 'ג׳', 'ד׳', 'ה׳', 'ו׳', 'ש׳'];

/** Category chips / tabs. `all` has no keys; the rest match Event.category values. */
export const HOME_CATEGORIES = [
  { id: 'all', label: 'הכול', keys: [] },
  { id: 'concert', label: 'הופעות', keys: ['concert'] },
  { id: 'sport', label: 'ספורט', keys: ['sport', 'football', 'basketball'] },
  { id: 'standup', label: 'סטנדאפ', keys: ['standup'] },
  { id: 'theater', label: 'תיאטרון', keys: ['theater'] },
  { id: 'festival', label: 'פסטיבלים', keys: ['festival'] },
];

export function eventMatchesHomeCategory(ev, categoryId) {
  if (!categoryId || categoryId === 'all') return true;
  const cat = HOME_CATEGORIES.find((c) => c.id === categoryId);
  if (!cat) return eventCategoryKey(ev) === categoryId;
  return cat.keys.includes(eventCategoryKey(ev));
}

/** "N ממתינים לכרטיס"; empty string when nobody waits (never invents a number). */
export function waitlistBadgeLabel(count) {
  const n = Number(count);
  if (!Number.isFinite(n) || n <= 0) return '';
  return n === 1 ? 'אדם אחד ממתין לכרטיס' : `${n} ממתינים לכרטיס`;
}

/** Short form for the hero ticket. */
export function waitlistShortLabel(count) {
  const n = Number(count);
  if (!Number.isFinite(n) || n <= 0) return '';
  return n === 1 ? 'אדם אחד ממתין' : `${n} ממתינים`;
}

export function eventWaitlistCount(ev) {
  const n = Number(ev?.waitlist_count);
  return Number.isFinite(n) && n > 0 ? n : 0;
}

/**
 * Lowest known asking price, or null. The public events list does not carry a price today,
 * so this only returns a value when the API provides one. Never guess.
 */
export function eventStartingPrice(ev) {
  const usable = (v) => v != null && v !== '' && Number.isFinite(Number(v)) && Number(v) > 0;
  const feeRaw = ev?.min_price_with_fee;
  const withFee = usable(feeRaw);
  const raw = withFee ? feeRaw : ev?.min_price ?? ev?.starting_price ?? ev?.from_price;
  if (!usable(raw)) return null;
  const n = Number(raw);
  const symbol = String(ev?.currency_symbol || '₪').trim() || '₪';
  return {
    amount: Math.round(n),
    symbol,
    withFee,
    // fee-inclusive prices are shown exactly (never rounded down below what is charged)
    text: `${symbol}${withFee ? formatExactAmountForCurrency(n, 'ILS') : Math.round(n).toLocaleString('he-IL')}`,
  };
}

/** "החל מ-₪X, כולל עמלה" (fee suffix only when the price really includes the fee). Empty when no price. */
export function startingPriceLabel(ev) {
  const p = eventStartingPrice(ev);
  if (!p) return '';
  return `החל מ-${p.text}${p.withFee ? ', כולל עמלה' : ''}`;
}

/** Highest demand first (waitlist, then flagged high demand), then soonest. Stable, no mutation. */
export function sortByDemand(events) {
  return (events || [])
    .map((ev, i) => ({ ev, i }))
    .sort((a, b) => {
      const w = eventWaitlistCount(b.ev) - eventWaitlistCount(a.ev);
      if (w) return w;
      const h = Number(Boolean(b.ev?.high_demand || b.ev?.is_hot)) - Number(Boolean(a.ev?.high_demand || a.ev?.is_hot));
      if (h) return h;
      const d = new Date(a.ev?.date).getTime() - new Date(b.ev?.date).getTime();
      if (Number.isFinite(d) && d) return d;
      return a.i - b.i;
    })
    .map((x) => x.ev);
}

/** The event shown on the hero ticket: top of the demand order. Null when there is no event. */
export function pickFeaturedEvent(events) {
  const sorted = sortByDemand(events);
  return sorted.length ? sorted[0] : null;
}

export function eventDayMonth(iso) {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  return { day: String(d.getDate()).padStart(2, '0'), month: MONTHS_SHORT[d.getMonth()] };
}

/** "ה׳ · 24 בדצמ׳ · 21:00" */
export function eventTicketDateLine(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const hh = String(d.getHours()).padStart(2, '0');
  const mm = String(d.getMinutes()).padStart(2, '0');
  return `${WEEKDAYS_SHORT[d.getDay()]} · ${d.getDate()} ב${MONTHS_SHORT[d.getMonth()]} · ${hh}:${mm}`;
}

/** "venue · city" without empty parts or duplicates. */
export function eventPlaceLine(ev) {
  const venue = String(ev?.venue || '').trim();
  const city = String(ev?.city || '').trim();
  if (venue && city && venue !== city) return `${venue} · ${city}`;
  return venue || city || '';
}

function daysUntil(iso, now) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  const a = new Date(d.getFullYear(), d.getMonth(), d.getDate());
  const b = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  return Math.round((a - b) / 86400000);
}

/**
 * "Most wanted" cards: one card per performer (all their shows together), the way the
 * big marketplaces do it. A show within `lastMinuteDays` (דקה 90) keeps its own card so
 * people can jump straight to tonight's tickets. Order follows the input (already sorted
 * by demand); a performer's card takes the place of their highest-ranked show.
 * Pass lastMinuteDays: -1 to group every show.
 * Returns [{ type: 'event', event } | { type: 'group', key, events }].
 */
export function collapseByPerformer(events, keyOf, { limit = 8, lastMinuteDays = 7, now = new Date() } = {}) {
  const isLastMinute = (ev) => {
    const n = daysUntil(ev?.date, now);
    return n != null && n >= 0 && n <= lastMinuteDays;
  };
  const byKey = new Map();
  for (const ev of events || []) {
    if (isLastMinute(ev)) continue;
    const k = keyOf(ev);
    if (!byKey.has(k)) byKey.set(k, []);
    byKey.get(k).push(ev);
  }
  const out = [];
  const used = new Set();
  for (const ev of events || []) {
    if (out.length >= limit) break;
    if (isLastMinute(ev)) {
      out.push({ type: 'event', key: `ev-${ev.id}`, event: ev });
      continue;
    }
    const k = keyOf(ev);
    if (used.has(k)) continue;
    used.add(k);
    const list = byKey.get(k) || [ev];
    if (list.length > 1) {
      const sorted = [...list].sort((a, b) => new Date(a.date) - new Date(b.date));
      out.push({ type: 'group', key: `grp-${k}`, events: sorted });
    } else {
      out.push({ type: 'event', key: `ev-${ev.id}`, event: ev });
    }
  }
  return out;
}
