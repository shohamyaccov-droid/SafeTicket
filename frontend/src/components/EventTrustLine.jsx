import './EventTrustLine.css';

/* eslint-disable react/prop-types -- project does not use PropTypes consistently */

export const EVENT_TRUST_COPY = 'הכסף נשמר אצלנו עד אחרי האירוע';

/**
 * One quiet escrow line next to a buy CTA: copper seal dot ("T") + short copy.
 * Purely presentational.
 */
export default function EventTrustLine({ className = '', onDark = false }) {
  return (
    <p
      className={`event-trust-line${onDark ? ' event-trust-line--dark' : ''}${className ? ` ${className}` : ''}`}
      dir="rtl"
      data-testid="event-trust-line"
    >
      <span className="event-trust-line__seal" aria-hidden="true">T</span>
      <span className="event-trust-line__text">{EVENT_TRUST_COPY}</span>
    </p>
  );
}

/**
 * The single compact "how is it protected" disclosure for the event page.
 * Links to the home #how section.
 */
export function EventProtectionDisclosure() {
  return (
    <details className="event-protect" dir="rtl" data-testid="event-protect">
      <summary className="event-protect__summary">
        <span className="event-trust-line__seal" aria-hidden="true">T</span>
        <span>איך זה מוגן</span>
      </summary>
      <div className="event-protect__body">
        <p>
          הכסף נשמר בנאמנות ומשתחרר למוכר 36 שעות לאחר תום האירוע, בכפוף לתקינות הכרטיס.
        </p>
        <a className="event-protect__link" href="/#how">לפרטים: איך זה עובד</a>
      </div>
    </details>
  );
}
