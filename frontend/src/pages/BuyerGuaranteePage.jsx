import { Link } from 'react-router-dom';
import PageSeo from '../components/PageSeo';
import TrustTransparency from '../components/TrustTransparency';
import QuotableFacts from '../components/QuotableFacts';
import { getStaticPageMeta, staticPageBreadcrumbs } from '../content/staticPageMeta';
import {
  DISPUTE_WINDOW_HOURS,
  LAST_UPDATED_HE,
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
      <TrustTransparency />
      <article className="terms-card">
        <h1 className="terms-title">הגנת הקונה</h1>
        <p style={{ textAlign: 'center', color: '#6b7280' }}>עודכן לאחרונה: {LAST_UPDATED_HE}</p>
        <QuotableFacts heading="תנאי ההגנה בקצרה" />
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
