import { Link } from 'react-router-dom';
import { openCookieSettings } from '../utils/cookieConsent';
import {
  BUSINESS_ID,
  BUSINESS_LOCATION,
  BUSINESS_NAME,
  BUSINESS_STATUS,
  ESCROW_RELEASE_HOURS,
  PAYMENT_SERVICES_EXEMPTION_NOTICE,
  SUPPORT_EMAIL,
  SUPPORT_WHATSAPP_DISPLAY,
  SUPPORT_WHATSAPP_URL,
} from '../config/legalConfig';
import './Footer.css';

const Footer = () => {
  return (
    <footer className="footer">
      <div className="footer-container">
        <div className="footer-content">
          <div className="footer-section">
            <h3>{BUSINESS_NAME}</h3>
            <p>
              {BUSINESS_NAME} — זירת תיווך מאובטחת לכרטיסים יד שנייה בישראל (שוק משני בין אנשים פרטיים; האתר אינו הקופה הראשית ואינו מפיק האירועים). הכסף נשמר בנאמנות ומשתחרר למוכר {ESCROW_RELEASE_HOURS} שעות לאחר תום האירוע.
            </p>
            <p className="footer-entity">
              מפעיל האתר: {BUSINESS_NAME} ({BUSINESS_STATUS}, ע.פ. {BUSINESS_ID}) · {BUSINESS_LOCATION} · {SUPPORT_EMAIL} · וואטסאפ:{' '}
              <a href={SUPPORT_WHATSAPP_URL}>{SUPPORT_WHATSAPP_DISPLAY}</a> · אתר שומר שבת.
            </p>
          </div>

          <div className="footer-section">
            <h3>שירות לקוחות</h3>
            <ul>
              <li>
                <Link to="/how-it-works">איך זה עובד</Link>
              </li>
              <li>
                <Link to="/how-to-sell">איך למכור כרטיס להופעה</Link>
              </li>
              <li>
                <Link to="/faq">שאלות ותשובות</Link>
              </li>
              <li>
                <Link to="/safe-ticket-buying-guide">מדריך לקנייה בטוחה</Link>
              </li>
              <li>
                <Link to="/facebook-vs-tradetix">קבוצות פייסבוק מול TradeTix</Link>
              </li>
              <li>
                <Link to="/contact">צור קשר</Link>
              </li>
              <li>
                <Link to="/buyer-guarantee">הגנת הקונה</Link>
              </li>
            </ul>
          </div>

          <div className="footer-section">
            <h3>מידע משפטי</h3>
            <ul>
              <li>
                <Link to="/terms">תקנון ותנאי שימוש</Link>
              </li>
              <li>
                <Link to="/privacy">מדיניות פרטיות</Link>
              </li>
              <li>
                <Link to="/cancel-transaction">ביטול עסקה</Link>
              </li>
              <li>
                <Link to="/refunds">החזרים</Link>
              </li>
              <li>
                <Link to="/buyer-guarantee">הגנת הקונה</Link>
              </li>
              <li>
                <Link to="/about">אודות</Link>
              </li>
              <li>
                <Link to="/accessibility">הצהרת נגישות</Link>
              </li>
              <li>
                <Link to="/contact">צור קשר</Link>
              </li>
            </ul>
          </div>

          <div className="footer-section">
            <h3>פעולות</h3>
            <ul>
              <li>
                <Link to="/sell/new">מכור כרטיסים</Link>
              </li>
              <li>
                <Link to="/">אירועים</Link>
              </li>
              <li>
                <Link to="/today">הופעות היום</Link>
              </li>
              <li>
                <Link to="/last-minute">הדקה ה-90</Link>
              </li>
              <li>
                <Link to="/venues">אולמות והיכלים</Link>
              </li>
            </ul>
          </div>
        </div>

        <div className="footer-bottom">
          <p className="footer-secondary-disclaimer">{PAYMENT_SERVICES_EXEMPTION_NOTICE}</p>
          <p>&copy; {new Date().getFullYear()} TradeTix. כל הזכויות שמורות.</p>
          <p>
            <button type="button" className="footer-cookie-settings" onClick={openCookieSettings}>
              הגדרות עוגיות
            </button>
          </p>
          <p className="footer-legal-links">
            <Link to="/terms">תקנון ותנאי שימוש</Link>
            {' · '}
            <Link to="/privacy">מדיניות פרטיות</Link>
            {' · '}
            <Link to="/cancel-transaction">ביטול עסקה</Link>
            {' · '}
            <Link to="/refunds">החזרים</Link>
            {' · '}
            <Link to="/buyer-guarantee">הגנת הקונה</Link>
            {' · '}
            <Link to="/about">אודות</Link>
            {' · '}
            <Link to="/accessibility">הצהרת נגישות</Link>
            {' · '}
            <Link to="/contact">צור קשר</Link>
          </p>
        </div>
      </div>
    </footer>
  );
};

export default Footer;
