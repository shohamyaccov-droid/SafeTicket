/* eslint-disable react/prop-types */
import { Link } from 'react-router-dom';
import { eventHref } from '../../utils/eventSeo';
import heroMobile from '../../assets/hero/hero-seat-mobile.webp';
import hero960 from '../../assets/hero/hero-seat-960.webp';
import hero1920 from '../../assets/hero/hero-seat-1920.webp';
import {
  HOME_CATEGORIES,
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

export default function HomeHero({
  searchQuery,
  onSearchChange,
  onSearchSubmit,
  category,
  onCategory,
  featured,
}) {
  return (
    <section className="hl-hero-sec" aria-label="חיפוש כרטיסים">
      <div className="hl-hero">
        <picture className="hl-hero__pic">
          <source media="(max-width: 899px)" srcSet={heroMobile} type="image/webp" />
          <source srcSet={`${hero960} 960w, ${hero1920} 1920w`} sizes="100vw" type="image/webp" />
          <img
            className="hl-hero__img"
            src={hero1920}
            width="1920"
            height="1080"
            alt=""
            aria-hidden="true"
            fetchPriority="high"
            decoding="async"
          />
        </picture>
        <div className="hl-body">
          <div className="hl-copy">
            <p className="hl-eyebrow">כרטיסים מיד שנייה, בתשלום מוגן</p>
            <h1 className="hl-h1">
              הערב שחיכיתם לו <span>עוד לא אבוד.</span>
            </h1>
            <a
              className="hl-howpill"
              href="#how"
              onClick={(e) => {
                e.preventDefault();
                scrollToId('how');
              }}
            >
              איך זה עובד
            </a>
          </div>
          <HeroFeaturedTicket event={featured} />
          <div className="hl-search">
            <form
              className="hl-searchbar"
              role="search"
              onSubmit={(e) => {
                e.preventDefault();
                onSearchSubmit();
              }}
            >
              <svg className="hl-searchbar__icon" width="22" height="22" viewBox="0 0 24 24" fill="none" aria-hidden="true">
                <path
                  d="M21 21L15 15M17 10C17 13.866 13.866 17 10 17C6.13401 17 3 13.866 3 10C3 6.13401 6.13401 3 10 3C13.866 3 17 6.13401 17 10Z"
                  stroke="currentColor"
                  strokeWidth="1.8"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              </svg>
              <input
                type="search"
                className="hl-searchbar__input"
                placeholder="חפשו אמנים, אירועים או ערים"
                value={searchQuery}
                onChange={(e) => onSearchChange(e.target.value)}
                dir="rtl"
                enterKeyHint="search"
                aria-label="חיפוש אירועים"
              />
              <button type="submit" className="hl-btn hl-btn--dark">
                חיפוש
              </button>
            </form>
            <div className="hl-chips" role="group" aria-label="קטגוריות">
              {HOME_CATEGORIES.filter((c) => c.id !== 'all').map((c) => (
                <button
                  key={c.id}
                  type="button"
                  className={`hl-chip${category === c.id ? ' is-on' : ''}`}
                  aria-pressed={category === c.id}
                  onClick={() => onCategory(c.id)}
                >
                  {c.label}
                </button>
              ))}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
