import { GEO_VENUES } from '../data/venuesGeo';

const JERUSALEM = 'Asia/Jerusalem';
const BLOCKED_STATUS = new Set(['בוטל', 'נדחה']);

export function jerusalemDateKey(value) {
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) return '';
  return new Intl.DateTimeFormat('en-CA', {
    timeZone: JERUSALEM,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).format(date);
}

export function isLiveListing(event) {
  const status = String(event?.status || '').trim();
  return !BLOCKED_STATUS.has(status);
}

export function filterTodayEvents(list, now = new Date()) {
  const today = jerusalemDateKey(now);
  return [...(list || [])]
    .filter((event) => isLiveListing(event) && event?.date && jerusalemDateKey(event.date) === today)
    .sort((a, b) => new Date(a.date) - new Date(b.date));
}

/** Upcoming shows whose start falls within the next 72 hours. */
export function filterLastMinuteEvents(list, now = new Date()) {
  const start = now.getTime();
  const end = start + 72 * 60 * 60 * 1000;
  return [...(list || [])]
    .filter((event) => {
      if (!isLiveListing(event) || !event?.date) return false;
      const time = new Date(event.date).getTime();
      return time >= start && time <= end;
    })
    .sort((a, b) => new Date(a.date) - new Date(b.date));
}

export function eventVenueBlob(event) {
  return [
    event?.venue,
    event?.venue_name,
    event?.venue_place?.name,
    event?.venue_detail?.name,
    event?.city,
    event?.name,
  ]
    .filter(Boolean)
    .join(' ')
    .toLowerCase();
}

export function eventMatchesVenue(event, venue) {
  if (!event || !venue) return false;
  const blob = eventVenueBlob(event);
  return (venue.aliases || []).some((alias) => blob.includes(String(alias).toLowerCase()));
}

export function filterVenueEvents(list, venue) {
  return [...(list || [])]
    .filter((event) => isLiveListing(event) && event?.date && eventMatchesVenue(event, venue))
    .filter((event) => new Date(event.date).getTime() >= Date.now() - 6 * 60 * 60 * 1000)
    .sort((a, b) => new Date(a.date) - new Date(b.date));
}

export function venueForEvent(event) {
  return GEO_VENUES.find((venue) => eventMatchesVenue(event, venue)) || null;
}
