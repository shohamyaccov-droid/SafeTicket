/* eslint-disable react/prop-types */
import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { eventHref } from '../../utils/eventSeo';
import { eventCardImageUrl, groupEventsByPerformer, performerNavigateTarget } from '../../utils/homeDiscover';
import { dateRangeText } from './homeRowUtils';
import { getFullImageUrl } from '../../utils/formatters';
import {
  eventTicketDateLine,
  eventPlaceLine,
  eventStartingPrice,
  eventWaitlistCount,
  waitlistBadgeLabel,
} from './homeLuxUtils';

/** "Ticket stub" card for the most-wanted row. Real data only. */
export default function HomeLuxStub({ event, index = 0 }) {
  const title = String(event?.name || '').trim() || 'אירוע';
  return (
    <StubCard
      href={eventHref(event)}
      index={index}
      title={title}
      src={getFullImageUrl(eventCardImageUrl(event)) || ''}
      waits={waitlistBadgeLabel(eventWaitlistCount(event))}
      when={eventTicketDateLine(event?.date)}
      meta={eventPlaceLine(event)}
      price={eventStartingPrice(event)}
    />
  );
}

/** One card for all of a performer's upcoming shows: count, date range, cheapest price. */
export function HomeLuxGroupStub({ events, index = 0 }) {
  const group = groupEventsByPerformer(events)[0];
  const list = group?.events || events || [];
  const first = list[0];
  const href = performerNavigateTarget(group).href || (first ? eventHref(first) : '/');
  const title = String(group?.performerName || first?.name || '').trim() || 'אירוע';
  let price = null;
  for (const e of list) {
    const p = eventStartingPrice(e);
    if (p && (!price || p.amount < price.amount)) price = p;
  }
  const waits = list.reduce((s, e) => s + eventWaitlistCount(e), 0);
  const places = new Set(list.map((e) => eventPlaceLine(e)).filter(Boolean));
  const count = list.length === 1 ? 'הופעה אחת' : `${list.length} הופעות`;
  const meta = places.size === 1 ? `${count} · ${[...places][0]}` : count;
  return (
    <StubCard
      href={href}
      index={index}
      title={title}
      src={getFullImageUrl(group?.imageUrl || (first ? eventCardImageUrl(first) : '')) || ''}
      waits={waitlistBadgeLabel(waits)}
      when={dateRangeText(list.map((e) => e?.date))}
      meta={meta}
      price={price}
      grouped
    />
  );
}

function StubCard({ href, index, title, src, waits, when, meta, price, grouped = false }) {
  const [failed, setFailed] = useState('');
  useEffect(() => setFailed(''), [src]);
  const showImg = Boolean(src) && failed !== src;
  const initial = Array.from(title)[0] || '';
  const style = { '--i': index };
  if (!showImg) style['--hue'] = titleHue(title);

  return (
    <Link
      to={href}
      className={`hl-stub${grouped ? ' hl-stub--group' : ''}`}
      data-testid={grouped ? 'hl-stub-group' : 'hl-stub'}
      style={style}
    >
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
        <div className="hl-stub__over">
          <h3>{title}</h3>
          {when ? <p className="hl-stub__when">{when}</p> : null}
        </div>
      </div>
      {meta ? (
        <p className="hl-stub__place" title={meta}>
          {meta}
        </p>
      ) : null}
      <div className="hl-stub__perf" aria-hidden="true" />
      <div className="hl-stub__foot">
        {price ? (
          <>
            <span>החל מ-</span>
            <b>{price.text}</b>
            {price.withFee ? <span className="hl-stub__fee">, כולל עמלה</span> : null}
          </>
        ) : (
          <span className="hl-stub__cta">{grouped ? 'לכל ההופעות' : 'לרכישת כרטיסים'}</span>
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

/** Stable per-artist hue so cards without a photo do not all look the same. */
export function titleHue(title) {
  let h = 0;
  for (const ch of String(title || '')) h = (h * 31 + ch.codePointAt(0)) >>> 0;
  // Stay in the brand's cool-to-warm band (blue, violet, teal, copper), skip greens.
  const bands = [218, 232, 248, 266, 284, 196, 18, 338];
  return bands[h % bands.length];
}
