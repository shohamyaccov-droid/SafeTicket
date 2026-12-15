/* eslint-disable react/prop-types */
import { Link } from 'react-router-dom';
import { eventHref } from '../../utils/eventSeo';
import envelope1000 from '../../assets/hero/envelope-1000.webp';
import envelope1920 from '../../assets/hero/envelope-1920.webp';
import {
  eventPlaceLine,
  eventStartingPrice,
  eventTicketDateLine,
  eventWaitlistCount,
  waitlistShortLabel,
} from './homeLuxUtils';

export function scrollToId(id, behavior = 'smooth') {
  const el = typeof document !== 'undefined' ? document.getElementById(id) : null;
  if (!el) return;
  const reduce = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
  el.scrollIntoView({ behavior: reduce ? 'auto' : behavior, block: 'start' });
}

/** The real top event as a floating ticket. Renders nothing without an event. */
export function HeroFeaturedTicket({ event }) {
  if (!event) return null;
  const title = String(event.name || '').trim();
  if (!title) return null;
  const dateLine = eventTicketDateLine(event.date);
  const place = eventPlaceLine(event);
  const price = eventStartingPrice(event);
  const waits = waitlistShortLabel(eventWaitlistCount(event));
  const aria = [title, dateLine, price ? `החל מ-${price.text}` : '', waits].filter(Boolean).join(', ');

  return (
    <Link to={eventHref(event)} className="hl-ticket" aria-label={aria} data-testid="hero-featured-ticket">
      <span className="hl-tk">
        <span className="hl-tk__top">
          {dateLine ? <small>{dateLine}</small> : null}
          <b>{title}</b>
          {place ? <span className="hl-tk__place">{place}</span> : null}
        </span>
        <span className="hl-tk__perf" aria-hidden="true" />
        <span className="hl-tk__bot">
          {price ? <b>{price.text}</b> : <b className="hl-tk__cta">לצפייה באירוע</b>}
          {waits ? <span>{waits}</span> : null}
        </span>
      </span>
    </Link>
  );
}

/**
 * Pinned scroll scene. `data-scroll="pin"` lets useScrollProgress write `--p` (0..1); CSS derives the
 * photo zoom, the glint and the headline swap (`--a`) from it. No React state changes while scrolling.
 */
export default function HomeHero({
  searchQuery,
  onSearchChange,
  onSearchSubmit,
  featured,
  compact = false,
}) {
  return (
    <section className={`hl-sh${compact ? ' hl-sh--q' : ''}`} data-scroll="pin" aria-label="חיפוש כרטיסים">
      <div className="hl-sh__stage" data-stage>
        <div className="hl-sh__photo">
          <img
            className="hl-sh__img"
            src={envelope1920}
            srcSet={`${envelope1000} 1000w, ${envelope1920} 1920w`}
            sizes="(max-width: 899px) 150vh, 100vw"
            width="1920"
            height="1080"
            alt=""
            aria-hidden="true"
            {...{ fetchpriority: 'high' }}
            decoding="async"
          />
        </div>
        <div className="hl-sh__glint" aria-hidden="true" />
        <div className="hl-sh__shade" aria-hidden="true" />
        <div className="hl-sh__copy">
          <div className="hl-sh__in">
            <div className="hl-sh__box">
              <p className="hl-sh__faith">
                <span className="hl-sh__shabbat">אתר שומר שבת</span>
                <span className="hl-sh__bless">הכל בחסדי השם יתברך</span>
              </p>
              <p className="hl-eb">כרטיסים מיד שנייה, בתשלום מוגן</p>
              <h1 className="hl-sh__h1">
                <span className="hl-sh__l hl-sh__l1">
                  הערב שחיכיתם לו <em>עוד לא אבוד.</em>
                </span>
                <span className="hl-sh__l hl-sh__l2">
                  הכסף נשמר אצלנו <em>עד אחרי האירוע.</em>
                </span>
              </h1>
              <p className="hl-sh__sub">המוכר מקבל את התשלום רק אחרי שהאירוע עבר. ככה כולם רגועים.</p>
              <form
                className="hl-sh__search"
                role="search"
                onSubmit={(e) => {
                  e.preventDefault();
                  onSearchSubmit();
                }}
              >
                <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true">
                  <circle cx="11" cy="11" r="7" />
                  <path d="m20 20-3.5-3.5" />
                </svg>
                <input
                  type="search"
                  className="hl-sh__input"
                  placeholder="חפשו אמנים, אירועים או ערים"
                  value={searchQuery}
                  onChange={(e) => onSearchChange(e.target.value)}
                  dir="rtl"
                  enterKeyHint="search"
                  aria-label="חיפוש אירועים"
                />
                <button type="submit" className="hl-sh__go">
                  חיפוש
                </button>
              </form>
              <a
                className="hl-sh__how"
                href="#how"
                onClick={(e) => {
                  e.preventDefault();
                  scrollToId('how');
                }}
              >
                <span className="hl-seal-dot" aria-hidden="true">
                  T
                </span>
                איך זה עובד
              </a>
              <HeroFeaturedTicket event={featured} />
            </div>
          </div>
        </div>
        <div className="hl-sh__cue" aria-hidden="true">
          גללו<i />
        </div>
      </div>
    </section>
  );
}
