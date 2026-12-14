/* eslint-disable react/prop-types */
import { useCallback, useEffect, useId, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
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
    <span className="hr-card__ph" aria-hidden="true">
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

function RowTile({ item }) {
  return (
    <Link to={item.href} className="hr-tile" data-testid="home-row-tile" onClick={item.onClick}>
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
