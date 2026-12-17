import PropTypes from 'prop-types';
import { Link } from 'react-router-dom';
import './CheckoutBuyerProtection.css';

export function CheckoutEscrowNote() {
  return (
    <p className="checkout-escrow-note">
      הכסף מוחזק אצלנו ומשוחרר למוכר 36 שעות לאחר תום האירוע, בכפוף לתקינות הכרטיס ולהיעדר תלונה מבוססת.
    </p>
  );
}

export default function CheckoutBuyerProtection() {
  return (
    <details className="checkout-buyer-protection">
      <summary>הגנת הקונה של TradeTix — קונים בראש שקט</summary>
      <ul>
        <li>
          <strong>הכסף שלכם מוחזק אצלנו:</strong> אנחנו מגנים עליכם מעקיצות. הכסף מוחזק
          אצלנו ומשוחרר למוכר 36 שעות לאחר תום האירוע, בכפוף לתקינות הכרטיס ולהיעדר תלונה מבוססת.
        </li>
        <li>
          <strong>סריקה ואימות כרטיסים:</strong> כל כרטיס שמועלה לפלטפורמה עובר בדיקת מערכת
          אוטומטית למניעת כפילויות. ברגע שכרטיס נמכר, הברקוד ננעל ולא ניתן למכור אותו שוב באתר.
        </li>
        <li>
          <strong>רכישה מאובטחת:</strong> הסליקה מתבצעת בתקן האבטחה המחמיר ביותר (PCI-DSS) על ידי
          חברת אשראי חיצונית. פרטי האשראי שלכם לעולם אינם נשמרים בשרתי האתר.
        </li>
        <li>
          <strong>החזר בביטול אירוע:</strong> בביטול אירוע, בדחיית תאריך או בכרטיס לא תקף מוחזר 100%
          מהסכום ששולם, כולל דמי ניהול ותפעול האתר.
        </li>
      </ul>
      <p className="checkout-buyer-protection__more">
        <Link to="/buyer-guarantee">לתנאי הגנת הקונה המלאים</Link>
      </p>
    </details>
  );
}

/** Compact strip shown right above the action buttons: total, escrow reassurance, hold timer, and why the CTA is disabled. */
export function CheckoutDecisionStrip({ total, timerText, hint, hintId }) {
  return (
    <div className="checkout-decision-strip">
      <p className="checkout-decision-strip__line">
        סה״כ <strong>{total}</strong> כולל דמי שירות · הכסף נשמר אצלנו עד אחרי האירוע
      </p>
      <p className="checkout-decision-strip__timer" role="status" aria-live="polite">
        {timerText}
      </p>
      {hint ? (
        <p className="checkout-decision-strip__hint" id={hintId}>
          {hint}
        </p>
      ) : null}
    </div>
  );
}

CheckoutDecisionStrip.propTypes = {
  total: PropTypes.string.isRequired,
  timerText: PropTypes.string,
  hint: PropTypes.string,
  hintId: PropTypes.string,
};
