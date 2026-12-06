import { Link } from 'react-router-dom';
import PageSeo from '../components/PageSeo';
import { getStaticPageMeta, staticPageBreadcrumbs } from '../content/staticPageMeta';
import {
  BUYER_FEE_LABEL,
  DISPUTE_WINDOW_HOURS,
  ESCROW_RELEASE_HOURS,
  LAST_UPDATED_HE,
  SELLER_FEE_PERCENT,
  SUPPORT_EMAIL,
  SUPPORT_WHATSAPP_DISPLAY,
  SUPPORT_WHATSAPP_URL,
} from '../config/legalConfig';
import './Terms.css';

const BuyerGuaranteePage = () => {
  const meta = getStaticPageMeta('/buyer-guarantee');
  return (
    <div className="terms-container">
      <PageSeo title={meta.title} description={meta.description} path="/buyer-guarantee" breadcrumbs={staticPageBreadcrumbs('/buyer-guarantee')} />
      <article className="terms-card">
        <h1 className="terms-title">הגנת הקונה</h1>
        <p style={{ textAlign: 'center', color: '#6b7280' }}>עודכן לאחרונה: {LAST_UPDATED_HE}</p>
        <section className="terms-section">
          <p>
            כספי הכרטיס נשמרים בנאמנות ומשתחררים למוכר {ESCROW_RELEASE_HOURS} שעות אחרי תום האירוע, אם הכרטיס תקין ולא נפתחה מחלוקת.
            בביטול אירוע, בדחיית תאריך או בכרטיס שנדחה בשער — יוחזר 100% ממחיר הכרטיס. {BUYER_FEE_LABEL} נגבים בנפרד ואינם מוחזרים.
            אין ביטול חרטה אחרי מסירה דיגיטלית, מבלי לגרוע מזכויות קוגנטיות לפי חוק הגנת הצרכן. אפשר למכור מחדש בעמלת מוכר {SELLER_FEE_PERCENT}%.
          </p>
        </section>
        <section className="terms-section">
          <h2>איך פותחים מחלוקת בשער האירוע?</h2>
          <ol>
            <li>דווחו בהקדם, ולא יאוחר מ-{DISPUTE_WINDOW_HOURS} שעות מסיום האירוע.</li>
            <li>צרפו ראיה סבירה מהמקום: סרטון, צילום שגיאה, או אישור בכתב או בהקלטה.</li>
            <li>
              וואטסאפ <a href={SUPPORT_WHATSAPP_URL}>{SUPPORT_WHATSAPP_DISPLAY}</a> או{' '}
              <a href={`mailto:${SUPPORT_EMAIL}`}>{SUPPORT_EMAIL}</a>.
            </li>
          </ol>
          <p>
            הפירוט המלא ב<Link to="/terms">תקנון</Link> וב<Link to="/refunds">מדיניות ההחזרים</Link>.
          </p>
        </section>
      </article>
    </div>
  );
};

export default BuyerGuaranteePage;
