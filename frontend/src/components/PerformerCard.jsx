/* eslint-disable react/prop-types */
import { Link } from 'react-router-dom';
import { formatTicketStubDate } from '../utils/eventLocalTime';
import HomeTicketStub from './HomeTicketStub';

export default function PerformerCard({
  performerName,
  eventCount = 0,
  totalTickets = 0,
  onNavigate,
  href = '',
  singleEvent = null,
  waitlistOnly = false,
  onNotify,
  city = '',
  gradientIndex = 0,
  imageUrl = '',
  waitlistCount = 0,
}) {
  void totalTickets;

  const isMulti = eventCount > 1;
  const count = eventCount > 1 ? eventCount : null;
  const when = !isMulti && eventCount === 1 ? formatTicketStubDate(singleEvent?.date) : null;

  const ctaLabel = waitlistOnly
    ? 'הצטרף לרשימת ההמתנה'
    : isMulti
      ? 'לכל המועדים ←'
      : 'לרכישת כרטיסים ←';

  let action = null;
  if (waitlistOnly) {
    action = (
      <button
        type="button"
        className="btn"
        onClick={(e) => {
          e.stopPropagation();
          onNotify?.();
        }}
      >
        {ctaLabel}
      </button>
    );
  } else if (href) {
    action = (
      <Link to={href} className="btn" tabIndex={-1} onClick={(e) => e.stopPropagation()}>
        {ctaLabel}
      </Link>
    );
  } else {
    action = (
      <button
        type="button"
        className="btn"
        onClick={(e) => {
          e.stopPropagation();
          onNavigate?.();
        }}
      >
        {ctaLabel}
      </button>
    );
  }

  return (
    <HomeTicketStub
      title={performerName}
      city={city}
      count={count}
      dateLabel={when?.primary || ''}
      dateSub={when?.sub || ''}
      gradientIndex={gradientIndex}
      imageUrl={imageUrl}
      waitlistCount={waitlistCount}
      href={href || undefined}
      onActivate={href ? undefined : onNavigate}
    >
      {href ? <span className="btn">{ctaLabel}</span> : action}
    </HomeTicketStub>
  );
}
