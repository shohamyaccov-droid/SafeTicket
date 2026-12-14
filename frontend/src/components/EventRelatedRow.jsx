import { Link } from 'react-router-dom';
import { getFullImageUrl } from '../utils/formatters';
import { eventHref } from '../utils/eventSeo';
import { isEventDatePassed } from '../utils/eventSchedule';
import { formatEventLocation } from '../utils/eventLocalTime';
import './EventRelatedRow.css';

/* eslint-disable react/prop-types -- project does not use PropTypes consistently */

const MAX_CARDS = 10;

function sameEvent(a, b) {
  if (!a || !b) return false;
  if (a.id != null && b.id != null && String(a.id) === String(b.id)) return true;
  const sa = String(a.slug || '').trim();
  const sb = String(b.slug || '').trim();
  return Boolean(sa && sb && sa === sb);
}

function shortDate(value) {
  if (!value) return '';
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return '';
  return new Intl.DateTimeFormat('he-IL', { day: 'numeric', month: 'short' }).format(d);
}

export function pickRelatedEvents(relatedEvents, current) {
  return (Array.isArray(relatedEvents) ? relatedEvents : [])
    .filter((ev) => ev && ev.name && !sameEvent(ev, current) && !isEventDatePassed(ev.date))
    .slice(0, MAX_CARDS);
}

/**
 * "More from this artist": image-first cards in a horizontal scroller.
 * One link per card (no nested anchors). Renders nothing without data.
 */
export default function EventRelatedRow({ event, relatedEvents }) {
  const items = pickRelatedEvents(relatedEvents, event);
  if (items.length === 0) return null;
  return (
    <section className="event-related" dir="rtl" aria-labelledby="event-related-heading" data-testid="event-related">
      <h2 id="event-related-heading" className="event-related__title">עוד אירועים של האמן</h2>
      <ul className="event-related__scroller">
        {items.map((ev) => {
          const img = ev.image_url || ev.image;
          const where = formatEventLocation(ev);
          return (
            <li key={ev.id ?? ev.slug ?? ev.name} className="event-related__item">
              <Link to={eventHref(ev)} className="event-related__card">
                <span className="event-related__media">
                  {img ? (
                    <img src={getFullImageUrl(img)} alt="" loading="lazy" decoding="async" width={240} height={150} />
                  ) : (
                    <span className="event-related__ph" aria-hidden="true">{String(ev.name).slice(0, 1)}</span>
                  )}
                </span>
                <span className="event-related__name">{ev.name}</span>
                <span className="event-related__meta">
                  {[shortDate(ev.date), where].filter(Boolean).join(' · ')}
                </span>
              </Link>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
