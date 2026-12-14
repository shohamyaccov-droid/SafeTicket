/* eslint-disable react/prop-types -- internal shared map chrome */
import { MAP_TIER_FILLS, MAP_FILL_NO_TICKETS } from '../utils/mapSectionStatus';
import './VenueInteractiveMaps.css';

/**
 * Hatch pattern for "no tickets" sections (so the state is not conveyed by color only).
 * Place inside the map <svg>; reference with fill={`url(#${id})`}.
 */
export function MapHatchDefs({ id, size = 6 }) {
  return (
    <defs>
      <pattern
        id={id}
        patternUnits="userSpaceOnUse"
        width={size}
        height={size}
        patternTransform="rotate(45)"
      >
        <rect width={size} height={size} fill={MAP_FILL_NO_TICKETS} />
        <line x1="0" y1="0" x2="0" y2={size} stroke="#9ca3af" strokeWidth={size / 4} />
      </pattern>
    </defs>
  );
}

/** Compact horizontal toolbar (+ / - / reset). Lives OUTSIDE the map drawing; never overlaps the SVG. */
export function MapZoomControls({ onZoomIn, onZoomOut, onReset, className = '' }) {
  return (
    <div className={`venue-map-zoom ${className}`.trim()} role="group" aria-label="בקרת תצוגת המפה">
      <button type="button" className="venue-map-zoom__btn" onClick={onZoomIn} aria-label="התקרבות">
        +
      </button>
      <button type="button" className="venue-map-zoom__btn" onClick={onZoomOut} aria-label="התרחקות">
        −
      </button>
      <button type="button" className="venue-map-zoom__btn" onClick={onReset} aria-label="איפוס תצוגה">
        ↺
      </button>
    </div>
  );
}

/** Compact legend: cheap -> expensive tiers + no-tickets (hatched). Never aria-hidden. */
export function MapLegend({ className = '' }) {
  return (
    <div className={`venue-map-legend ${className}`.trim()} role="group" aria-label="מקרא המפה">
      <span className="venue-map-legend__item">
        <span className="venue-map-legend__label">זול</span>
        <span className="venue-map-legend__swatch" style={{ background: MAP_TIER_FILLS[1] }} />
        <span className="venue-map-legend__swatch" style={{ background: MAP_TIER_FILLS[2] }} />
        <span className="venue-map-legend__swatch" style={{ background: MAP_TIER_FILLS[3] }} />
        <span className="venue-map-legend__label">יקר</span>
      </span>
      <span className="venue-map-legend__item">
        <span className="venue-map-legend__swatch venue-map-legend__swatch--none" />
        <span className="venue-map-legend__label">אין כרטיסים</span>
      </span>
    </div>
  );
}

/** Polite live region announcing the current selection to screen readers. */
export function MapLiveRegion({ message }) {
  return (
    <div className="venue-map-sr-only" role="status" aria-live="polite" aria-atomic="true">
      {message || ''}
    </div>
  );
}

/** Footer row under the map: zoom toolbar (start side) + legend. Zoom is optional. */
export function MapFooter({ onZoomIn, onZoomOut, onReset }) {
  return (
    <div className="venue-map-footer">
      {onZoomIn ? <MapZoomControls onZoomIn={onZoomIn} onZoomOut={onZoomOut} onReset={onReset} /> : null}
      <MapLegend />
    </div>
  );
}
