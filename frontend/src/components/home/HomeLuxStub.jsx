/* eslint-disable react/prop-types */
import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { eventHref } from '../../utils/eventSeo';
import { eventCardImageUrl } from '../../utils/homeDiscover';
import { getFullImageUrl } from '../../utils/formatters';
import {
  eventDayMonth,
  eventPlaceLine,
  eventStartingPrice,
  eventWaitlistCount,
  waitlistBadgeLabel,
} from './homeLuxUtils';

/** "Ticket stub" card for the most-wanted row. Real data only. */
export default function HomeLuxStub({ event, index = 0 }) {
  const title = String(event?.name || '').trim() || 'אירוע';
  const dm = eventDayMonth(event?.date);
  const place = eventPlaceLine(event);
  const price = eventStartingPrice(event);
  const waits = waitlistBadgeLabel(eventWaitlistCount(event));
  const src = getFullImageUrl(eventCardImageUrl(event)) || '';
  const [failed, setFailed] = useState('');
  useEffect(() => setFailed(''), [src]);
  const showImg = Boolean(src) && failed !== src;
  const initial = Array.from(title)[0] || '';

  return (
    <Link to={eventHref(event)} className="hl-stub" data-testid="hl-stub" style={{ '--i': index }}>
      <div className={`hl-stub__img${showImg ? '' : ' hl-stub__img--fallback'}`}>
        {showImg ? (
          <img src={src} alt="" loading="lazy" decoding="async" onError={() => setFailed(src)} />
        ) : (
          <span className="hl-stub__initial" aria-hidden="true">
            {initial}
          </span>
        )}
        {waits ? (
          <span className="hl-stub__wait" data-testid="waitlist-badge">
            {waits}
          </span>
        ) : null}
      </div>
      <div className="hl-stub__body">
        {dm ? (
          <div className="hl-stub__date">
            <b>{dm.day}</b>
            <small>{dm.month}</small>
          </div>
        ) : null}
        <div className="hl-stub__txt">
          <h3>{title}</h3>
          {place ? <p className="hl-stub__place">{place}</p> : null}
        </div>
      </div>
      <div className="hl-stub__perf" aria-hidden="true" />
      <div className="hl-stub__foot">
        {price ? (
          <>
            <span>החל מ-</span>
            <b>{price.text}</b>
            {price.withFee ? <span>, כולל עמלה</span> : null}
          </>
        ) : (
          <span className="hl-stub__cta">לרכישת כרטיסים</span>
        )}
        <i aria-hidden="true">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none">
            <path d="M15 5l-7 7 7 7" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </i>
      </div>
    </Link>
  );
}
