import './BuyerTrustLine.css';

/* eslint-disable react/prop-types */

export default function BuyerTrustLine({ compact = false }) {
  return (
    <p className={`buyer-trust-line${compact ? ' buyer-trust-line--compact' : ''}`} dir="rtl">
      <span className="buyer-trust-line__badge" aria-hidden>
        בנאמנות
      </span>
      <span>
        הכסף נשמר בנאמנות ומשתחרר למוכר 36 שעות לאחר תום האירוע, בכפוף לתקינות הכרטיס ולהיעדר תלונה מבוססת.
      </span>
    </p>
  );
}
