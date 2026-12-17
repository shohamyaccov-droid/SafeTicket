/* eslint-disable react/prop-types */
import { useCallback, useEffect, useId, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { titleHue } from './HomeLuxStub';
import './HomeRows.css';

function RowImage({ src, name, w, h }) {
  const [failed, setFailed] = useState('');
  useEffect(() => setFailed(''), [src]);
  if (src && failed !== src) {
    return (
      <img
        className="hr-card__img"
        src={src}
        alt=""
        width={w}
        height={h}
        loading="lazy"
        decoding="async"
        onError={() => setFailed(src)}
      />
    );
  }
  const letter = Array.from(String(name || '').trim())[0] || '';
  return (
    <span className="hr-card__ph" aria-hidden="true" style={{ '--hue': titleHue(name) }}>
      <span className="hr-card__ph-l">{letter}</span>
    </span>
  );
}

function RowCard({ item, variant }) {
  const feature = variant === 'feature';
  const badges = (
    <>
      {item.dayBadge ? <span className="hr-badge hr-badge--day">{item.dayBadge}</span> : null}
      {item.waitLabel ? <span className="hr-badge" data-testid="row-waitlist-badge">{item.waitLabel}</span> : null}
    </>
  );
  return (
    <Link
      to={item.href || '/'}
      className={`hr-card hr-card--${variant}`}
      data-testid="home-row-card"
    >
      <span className="hr-card__media">
        <RowImage src={item.imageUrl} name={item.name} w={feature ? 300 : 400} h={feature ? 400 : 300} />
        {item.dayBadge || item.waitLabel ? <span className="hr-badges">{badges}</span> : null}
        {feature ? (
          <span className="hr-card__over">
            <span className="hr-card__name">{item.name}</span>
            {item.dateText ? <span className="hr-card__date">{item.dateText}</span> : null}
          </span>
        ) : null}
      </span>
      {feature ? null : (
        <span className="hr-card__body">
          <span className="hr-card__name">{item.name}</span>
          {item.dateText ? <span className="hr-card__date">{item.dateText}</span> : null}
          {item.metaText ? <span className="hr-card__meta">{item.metaText}</span> : null}
          {item.priceLabel ? <span className="hr-card__price" data-testid="row-price">{item.priceLabel}</span> : null}
        </span>
      )}
    </Link>
  );
}


const ICON_PATHS = {
  // microphone
  concert: (
    <>
      <rect x="9" y="3" width="6" height="11" rx="3" />
      <path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21M8.5 21h7" />
    </>
  ),
  // football
  football: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 8l3.5 2.5-1.3 4.1H9.8L8.5 10.5 12 8zM12 8V3.2M15.5 10.5l4.6-1.4M14.2 14.6l2.9 3.8M9.8 14.6l-2.9 3.8M8.5 10.5L3.9 9.1" />
    </>
  ),
  // basketball
  basketball: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M3 12h18M12 3v18M5.6 5.6c3 3 3 10.8 0 12.8M18.4 5.6c-3 3-3 10.8 0 12.8" />
    </>
  ),
  // speech bubble
  standup: (
    <>
      <path d="M4 5.5A1.5 1.5 0 0 1 5.5 4h13A1.5 1.5 0 0 1 20 5.5v9a1.5 1.5 0 0 1-1.5 1.5H11l-4.5 4v-4H5.5A1.5 1.5 0 0 1 4 14.5v-9z" />
      <path d="M8.5 9h7M8.5 12h4" />
    </>
  ),
  // theatre masks
  theater: (
    <>
      <path d="M4 4h10v7a5 5 0 0 1-10 0V4z" />
      <path d="M6.8 8.2h.01M11.2 8.2h.01M6.7 12.2c1.2 1 3.2 1 4.6 0" />
      <path d="M14 8h6v6.5a4.5 4.5 0 0 1-7 3.7" />
    </>
  ),
  // spark / festival star
  festival: (
    <>
      <path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8L12 3z" />
      <path d="M19 16v4M17 18h4M5 17v3M3.5 18.5h3" />
    </>
  ),
};

function TileIcon({ id }) {
  const paths = ICON_PATHS[id];
  if (!paths) return null;
  return (
    <svg
      className="hr-tile__ic"
      width="28"
      height="28"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      {paths}
    </svg>
  );
}

function RowTile({ item }) {
  return (
    <Link to={item.href} className="hr-tile" data-testid="home-row-tile" onClick={item.onClick}>
      <TileIcon id={item.icon} />
      <span className="hr-tile__l">{item.label}</span>
    </Link>
  );
}

/**
 * Horizontal category row. Renders nothing when there are no items.
 * variant: 'feature' | 'standard' | 'tiles'
 */
export default function HomeRow({ id, title, variant = 'standard', items = [], moreHref, moreLabel, onMoreClick }) {
  const uid = useId();
  const titleId = `hr-${id || uid}`;
  const ref = useRef(null);
  const [edge, setEdge] = useState({ start: true, end: true });

  const measure = useCallback(() => {
    const el = ref.current;
    if (!el) return;
    const max = el.scrollWidth - el.clientWidth;
    const pos = Math.abs(el.scrollLeft);
    setEdge((prev) => {
      const next = { start: pos <= 2, end: pos >= max - 2 };
      return prev.start === next.start && prev.end === next.end ? prev : next;
    });
  }, []);

  useEffect(() => {
    measure();
    const el = ref.current;
    if (!el) return undefined;
    window.addEventListener('resize', measure);
    let ro;
    if (typeof ResizeObserver !== 'undefined') {
      ro = new ResizeObserver(measure);
      ro.observe(el);
    }
    return () => {
      window.removeEventListener('resize', measure);
      ro?.disconnect();
    };
  }, [measure, items.length]);

  // dir=+1 -> toward the end of the row (left in RTL). RTL scrollLeft is negative, so the sign flips.
  const go = useCallback((dir) => {
    const el = ref.current;
    if (!el) return;
    const rtl = getComputedStyle(el).direction === 'rtl';
    el.scrollBy({ left: (rtl ? -1 : 1) * dir * el.clientWidth * 0.85, behavior: 'smooth' });
  }, []);

  const onKeyDown = (e) => {
    if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
    if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
    const rtl = getComputedStyle(ref.current).direction === 'rtl';
    const forward = (e.key === 'ArrowLeft') === rtl;
    e.preventDefault();
    go(forward ? 1 : -1);
  };

  if (!items.length) return null;

  return (
    <section className={`hr hr--${variant}`} aria-labelledby={titleId} data-home-row={id}>
      <div className="hr__head">
        <h2 id={titleId} className="hr__title">{title}</h2>
        {moreHref ? (
          <Link to={moreHref} className="hr__more" onClick={onMoreClick}>
            {moreLabel}
          </Link>
        ) : null}
        <div className="hr__arrows">
          <button type="button" className="hr__arw" aria-label="גלילה אחורה ברשימה" disabled={edge.start} onClick={() => go(-1)}>
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <path d="M9 5l7 7-7 7" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </button>
          <button type="button" className="hr__arw" aria-label="גלילה קדימה ברשימה" disabled={edge.end} onClick={() => go(1)}>
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <path d="M15 5l-7 7 7 7" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </button>
        </div>
      </div>
      <ul className="hr__scroller" ref={ref} onScroll={measure} onKeyDown={onKeyDown}>
        {items.map((item) => (
          <li className="hr__item" key={item.key}>
            {variant === 'tiles' ? <RowTile item={item} /> : <RowCard item={item} variant={variant} />}
          </li>
        ))}
      </ul>
    </section>
  );
}
