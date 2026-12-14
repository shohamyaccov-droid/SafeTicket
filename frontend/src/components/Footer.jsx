import { useEffect, useState } from 'react';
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

const DESKTOP_QUERY = '(min-width: 769px)';

/** True on desktop (columns always open); on mobile the link columns are collapsed accordions. */
function useIsDesktopFooter() {
  const [isDesktop, setIsDesktop] = useState(() =>
    typeof window === 'undefined' || typeof window.matchMedia !== 'function'
      ? true
      : window.matchMedia(DESKTOP_QUERY).matches
  );
  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return undefined;
    const mq = window.matchMedia(DESKTOP_QUERY);
    const onChange = () => setIsDesktop(mq.matches);
    onChange();
    mq.addEventListener?.('change', onChange);
    return () => mq.removeEventListener?.('change', onChange);
  }, []);
  return isDesktop;
}

/* eslint-disable-next-line react/prop-types -- small local component */
const FooterColumn = ({ title, isDesktop, children }) => (
  <details className="footer-section footer-column" open={isDesktop}>
    <summary
      className="footer-column__summary"
      tabIndex={isDesktop ? -1 : undefined}
      onClick={isDesktop ? (e) => e.preventDefault() : undefined}
    >
      <h3>{title}</h3>
    </summary>
    {children}
  </details>
);

const Footer = () => {
  const isDesktop = useIsDesktopFooter();
  return (
    <footer className="footer">
      <div className="footer-container">
        <div className="footer-content">
          <div className="footer-section">
            <h3><bdi>{BUSINESS_NAME}</bdi></h3>
            <p>
              <bdi>{BUSINESS_NAME}</bdi> — זירת תיווך מאובטחת לכרטיסים יד שנייה בישראל (שוק משני בין אנשים פרטיים; האתר אינו הקופה הראשית ואינו מפיק האירועים). הכסף נשמר בנאמנות ומשתחרר למוכר {ESCROW_RELEASE_HOURS} שעות לאחר תום האירוע.
            </p>
            <p className="footer-entity">
              מפעיל האתר: <bdi>{BUSINESS_NAME}</bdi> ({BUSINESS_STATUS}, ע.פ. <bdi dir="ltr">{BUSINESS_ID}</bdi>) · {BUSINESS_LOCATION} · <bdi dir="ltr">{SUPPORT_EMAIL}</bdi> · וואטסאפ:{' '}
              <a href={SUPPORT_WHATSAPP_URL}><bdi dir="ltr">{SUPPORT_WHATSAPP_DISPLAY}</bdi></a> · אתר שומר שבת.
            </p>
          </div>

          <FooterColumn title="שירות לקוחות" isDesktop={isDesktop}>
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
                <Link to="/facebook-vs-tradetix">קבוצות פייסבוק מול <bdi>TradeTix</bdi></Link>
              </li>
              <li>
                <Link to="/contact">צור קשר</Link>
              </li>
              <li>
                <Link to="/buyer-guarantee">הגנת הקונה</Link>
              </li>
            </ul>
          </FooterColumn>

          <FooterColumn title="מידע משפטי" isDesktop={isDesktop}>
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
          </FooterColumn>

          <FooterColumn title="פעולות" isDesktop={isDesktop}>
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
          </FooterColumn>
        </div>

        <div className="footer-bottom">
          <p className="footer-secondary-disclaimer">{PAYMENT_SERVICES_EXEMPTION_NOTICE}</p>
          <p>&copy; {new Date().getFullYear()} <bdi>TradeTix</bdi>. כל הזכויות שמורות.</p>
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
