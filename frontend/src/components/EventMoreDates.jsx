import { Link } from 'react-router-dom';
import { formatEventDatePill } from '../utils/eventLocalTime';
import { eventGroupHref, eventHref } from '../utils/eventSeo';
import { selectRelatedShowDates } from '../utils/eventSchedule';
import './EventMoreDates.css';

function isSameEvent(a, b) {
  if (!a || !b) return false;
  if (a.id != null && b.id != null && String(a.id) === String(b.id)) return true;
  const sa = (a.slug || '').trim();
  const sb = (b.slug || '').trim();
  return Boolean(sa && sb && sa === sb);
}

/**
 * Date switcher + event-group CTA under the event hero.
 */
export default function EventMoreDates({ event, relatedEvents }) {
  if (!event) return null;

  const dates = selectRelatedShowDates(relatedEvents, event);
  const groupName = String(event.name || '').trim();
  const sameShowName = dates.every(
    (d) => String(d?.name || '').trim().toLowerCase() === groupName.toLowerCase(),
  );
  if (dates.length < 2) return null;

  return (
    <section
      className="event-more-dates"
      dir="rtl"
      aria-labelledby="event-more-dates-heading"
    >
      <div className="event-more-dates__head">
        <h2
          id="event-more-dates-heading"
          className="event-more-dates__title"
        >
          תאריכים נוספים
        </h2>
        <span className="event-more-dates__count">{dates.length} מועדים</span>
      </div>

      <div className="event-date-row" aria-label="בחירת תאריך">
        {dates.map((ev) => {
          const label = formatEventDatePill(ev.date);
          if (!label) return null;
          const current = isSameEvent(ev, event);
          const hasTickets = (Number(ev.tickets_count) || 0) > 0;
          const key = ev.id ?? ev.slug ?? ev.date;
          const className = `event-date-pill${current ? ' is-current' : ''}`;
          const inner = (
            <>
              <span className="event-date-pill__date">{label}</span>
              {hasTickets ? <span className="event-date-pill__urgent">אחרונים</span> : null}
            </>
          );
          if (current) {
            return (
              <span key={key} className={className} aria-current="date">
                {inner}
              </span>
            );
          }
          return (
            <Link key={key} to={eventHref(ev)} className={className}>
              {inner}
            </Link>
          );
        })}
      </div>

      {groupName && sameShowName ? (
        <Link
          to={eventGroupHref(groupName)}
          className="event-more-dates__all"
        >
          {`צפה בכל התאריכים של ${groupName}`}
        </Link>
      ) : null}
    </section>
  );
}
