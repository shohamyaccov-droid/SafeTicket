import { eventHref } from '../../utils/eventSeo';
import { eventCardImageUrl, performerNavigateTarget } from '../../utils/homeDiscover';
import { getFullImageUrl } from '../../utils/formatters';
import {
  eventPlaceLine,
  eventStartingPrice,
  eventTicketDateLine,
  eventWaitlistCount,
  startingPriceLabel,
  waitlistShortLabel,
} from './homeLuxUtils';

const MONTHS = ['ינו׳', 'פבר׳', 'מרץ', 'אפר׳', 'מאי', 'יוני', 'יולי', 'אוג׳', 'ספט׳', 'אוק׳', 'נוב׳', 'דצמ׳'];

function dayStart(d) {
  return new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
}

/** "היום" / "מחר" / "השבוע" (next 2-6 days) by LOCAL calendar day; empty otherwise. */
export function lastMinuteBadge(iso, now = new Date()) {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const diff = Math.round((dayStart(d) - dayStart(now)) / 86400000);
  if (diff === 0) return 'היום';
  if (diff === 1) return 'מחר';
  if (diff >= 2 && diff <= 6) return 'השבוע';
  return '';
}

/** Event within [today, today + days] (local days). */
export function isWithinDays(iso, days, now = new Date()) {
  if (!iso) return false;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return false;
  const diff = Math.round((dayStart(d) - dayStart(now)) / 86400000);
  return diff >= 0 && diff <= days;
}

function shortDate(d) {
  return `${d.getDate()} ב${MONTHS[d.getMonth()]}`;
}

/** "24 בדצמ׳" or "24 בדצמ׳ - 3 בינו׳"; empty when there is no valid date. */
export function dateRangeText(isos) {
  const ds = (isos || [])
    .map((x) => (x ? new Date(x) : null))
    .filter((d) => d && !Number.isNaN(d.getTime()))
    .sort((a, b) => a - b);
  if (!ds.length) return '';
  const first = shortDate(ds[0]);
  const last = shortDate(ds[ds.length - 1]);
  return first === last ? first : `${first} - ${last}`;
}

export function eventRowItem(ev, { badgeMode = '' } = {}) {
  const name = String(ev?.name || '').trim() || 'אירוע';
  return {
    key: `ev-${ev?.id}`,
    name,
    href: eventHref(ev),
    imageUrl: getFullImageUrl(eventCardImageUrl(ev)) || '',
    dateText: eventTicketDateLine(ev?.date),
    metaText: eventPlaceLine(ev),
    priceLabel: startingPriceLabel(ev),
    waitLabel: waitlistShortLabel(eventWaitlistCount(ev)),
    dayBadge: badgeMode === 'lastMinute' ? lastMinuteBadge(ev?.date) : '',
  };
}

export function performerRowItem(group) {
  const events = group?.events || [];
  const target = performerNavigateTarget(group);
  const href = target.href || (events[0] ? eventHref(events[0]) : '');
  const single = events.length === 1 ? events[0] : null;
  let cheapest = null;
  for (const e of events) {
    const p = eventStartingPrice(e);
    if (p && (!cheapest || p.amount < cheapest.p.amount)) cheapest = { e, p };
  }
  const waits = Number(group?.waitlistCount) || events.reduce((s, e) => s + eventWaitlistCount(e), 0);
  const count = Number(group?.eventCount) || events.length;
  return {
    key: group?.key,
    name: String(group?.performerName || '').trim() || 'אירוע',
    href,
    imageUrl: getFullImageUrl(group?.imageUrl || (events[0] ? eventCardImageUrl(events[0]) : '')) || '',
    dateText: dateRangeText(events.map((e) => e?.date)),
    metaText: count > 1 ? `${count} אירועים` : single ? eventPlaceLine(single) : '',
    priceLabel: cheapest ? startingPriceLabel(cheapest.e) : '',
    waitLabel: waitlistShortLabel(waits),
    dayBadge: '',
  };
}
