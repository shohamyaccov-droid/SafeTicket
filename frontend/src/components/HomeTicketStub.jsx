/* eslint-disable react/prop-types */
import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { getFullImageUrl } from '../utils/formatters';
import './HomeTicketStub.css';

const STUB_GRADIENTS = [
  'linear-gradient(150deg, #1E3A8A 0%, #3B82F6 100%)',
  'linear-gradient(150deg, #1D4ED8 0%, #6366F1 100%)',
  'linear-gradient(150deg, #0369A1 0%, #38BDF8 100%)',
  'linear-gradient(150deg, #312E81 0%, #2563EB 100%)',
  'linear-gradient(150deg, #1E40AF 0%, #0EA5E9 100%)',
  'linear-gradient(150deg, #6D28D9 0%, #3B82F6 100%)',
];

function ticketGradient(index = 0) {
  const n = STUB_GRADIENTS.length;
  const i = ((Number(index) || 0) % n + n) % n;
  return STUB_GRADIENTS[i];
}

function ticketInitial(name) {
  const chars = Array.from(String(name || '').trim());
  return chars[0] || '';
}

/** Display-only. Does not change the title passed in for links, aria, or data. */
function titleWithoutRepeatedCity(title, city) {
  const name = String(title || '').trim();
  const place = String(city || '').trim();
  if (!name || !place || !name.includes(place)) return name;

  const escaped = place.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const next = name
    .replace(new RegExp(`(?:\\s*[-–—|,]\\s*)?${escaped}`, 'g'), ' ')
    .replace(/\s*[-–—|,]\s*$/g, '')
    .replace(/^\s*[-–—|,]\s*/g, '')
    .replace(/\s{2,}/g, ' ')
    .trim();
  return next || name;
}

/** Compact single-line waitlist pill copy. Real numbers only; empty string when nobody waits. */
function waitlistPillLabel(count) {
  const n = Number(count);
  if (!Number.isFinite(n) || n <= 0) return '';
  return n === 1 ? 'אדם אחד ממתין' : `${n} ממתינים לכרטיס`;
}

/**
 * Shared homepage ticket-stub. Callers own the CTA children, labels, and navigation.
 */
export default function HomeTicketStub({
  title,
  city = '',
  count = null,
  dateLabel = '',
  dateSub = '',
  gradientIndex = 0,
  imageUrl = '',
  waitlistCount = 0,
  href = '',
  stretchHref = '',
  priceLabel = '',
  onActivate,
  children,
}) {
  const letter = ticketInitial(title);
  const when = String(dateLabel || '').trim();
  const hasCount = !when && typeof count === 'number' && Number.isFinite(count) && count > 1;
  const cityLabel = String(city || '').trim();
  const displayTitle = titleWithoutRepeatedCity(title, cityLabel);
  const photoSrc = imageUrl ? getFullImageUrl(imageUrl) || '' : '';
  const [failedSrc, setFailedSrc] = useState('');
  useEffect(() => {
    setFailedSrc('');
  }, [photoSrc]);
  const showPhoto = Boolean(photoSrc) && failedSrc !== photoSrc;
  const waitlistLabel = waitlistPillLabel(waitlistCount);

  const onPointerMove = (event) => {
    const rect = event.currentTarget.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const x = ((event.clientX - rect.left) / rect.width) * 100;
    const y = ((event.clientY - rect.top) / rect.height) * 100;
    event.currentTarget.style.setProperty('--mx', `${x}%`);
    event.currentTarget.style.setProperty('--my', `${y}%`);
  };

  const inner = (
    <>
      <div
        className={`ta${showPhoto ? ' ta--photo' : ''}`}
        style={{ background: ticketGradient(gradientIndex) }}
      >
        {showPhoto ? (
          <img
            className="ta-img"
            src={photoSrc}
            alt=""
            loading="lazy"
            decoding="async"
            onError={() => setFailedSrc(photoSrc)}
          />
        ) : null}
        {letter && !showPhoto ? (
          <span className="lt" aria-hidden="true">
            {letter}
          </span>
        ) : null}
        <span className="l">מועדים קרובים</span>
        {when ? (
          <span className="n n--when">
            <span className="n-num">{when}</span>
            {dateSub ? <span className="n-unit">{dateSub}</span> : null}
          </span>
        ) : hasCount ? (
          <span className="n n--dates">
            <span className="n-num">{count}</span>
            <span className="n-unit">תאריכים</span>
          </span>
        ) : (
          <span className="n n--soon">בקרוב</span>
        )}
      </div>
      <div className="td" aria-hidden="true" />
      <div className="tb">
        <div>
          <div className="nm">
            {stretchHref ? (
              <Link to={stretchHref} className="tk-stretch">
                {displayTitle}
              </Link>
            ) : (
              displayTitle
            )}
          </div>
          {cityLabel ? <div className="ct">{cityLabel}</div> : null}
          {priceLabel ? <div className="tk-price">{priceLabel}</div> : null}
          {waitlistLabel ? (
            <div className="wl-note">
              <span aria-hidden="true">🔥</span> {waitlistLabel}
            </div>
          ) : null}
        </div>
        <div className="bt">{children}</div>
      </div>
    </>
  );

  if (href) {
    return (
      <article className="tk" role="listitem" onPointerMove={onPointerMove}>
        <Link to={href} className="tk-hit" aria-label={title}>
          {inner}
        </Link>
      </article>
    );
  }

  return (
    <article
      className="tk"
      role={stretchHref ? undefined : 'link'}
      tabIndex={stretchHref ? undefined : 0}
      aria-label={stretchHref ? undefined : title}
      onPointerMove={onPointerMove}
      onClick={(e) => {
        if (e.target.closest('a, button')) return;
        onActivate?.();
      }}
      onKeyDown={(e) => {
        if (stretchHref || e.target.closest('a, button')) return;
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          onActivate?.();
        }
      }}
    >
      {inner}
    </article>
  );
}
