import { Link } from 'react-router-dom';
import PageSeo from '../components/PageSeo';
import { getStaticPageMeta, staticPageBreadcrumbs } from '../content/staticPageMeta';
import {
  BUYER_FEE_LABEL,
  DISPUTE_WINDOW_LABEL,
  ESCROW_RELEASE_HOURS,
  LAST_UPDATED_HE,
  SELLER_FEE_PERCENT,
  SUPPORT_EMAIL,
  SUPPORT_WHATSAPP_DISPLAY,
  SUPPORT_WHATSAPP_URL,
} from '../config/legalConfig';
import '../styles/page-lux.css';
import './Terms.css';

export default function RefundsPage() {
  const meta = getStaticPageMeta('/refunds');
  return (
    <div className="terms-container page-lux page-lux--narrow">
      <PageSeo title={meta.title} description={meta.description} path="/refunds" breadcrumbs={staticPageBreadcrumbs('/refunds')} />
      <article className="terms-card">
        <h1 className="terms-title">ביטולים והחזרים</h1>
        <p style={{ textAlign: 'center', color: '#6b7280' }}>עודכן לאחרונה: {LAST_UPDATED_HE}</p>
        <section className="terms-section">
          <h2>1. החזקת הכסף — {ESCROW_RELEASE_HOURS} שעות</h2>
          <p>
            כספי הכרטיס מוחזקים אצלנו עד לשחרורם, ומשתחררים למוכר {ESCROW_RELEASE_HOURS} שעות לאחר תום האירוע, אם לא נפתחה מחלוקת מבוססת.{' '}
            {BUYER_FEE_LABEL} נגבים בנפרד בעד תפעול האתר ואינם חלק ממחיר הכרטיס.
          </p>
        </section>
        <section className="terms-section">
          <h2>2. מתי מוחזר 100% מהסכום ששולם</h2>
          <p>
            בביטול אירוע או בדחיית תאריך (לא כולל שינוי שעה באותו יום) יוחזר 100% מהסכום ששולם, כולל {BUYER_FEE_LABEL}, בתוך עד 10 ימי עסקים.
            אם נמנעה כניסה והדיווח הגיע עד {DISPUTE_WINDOW_LABEL} מסיום האירוע עם ראיה סבירה מהמקום, יוחזר 100% מהסכום ששולם, כולל {BUYER_FEE_LABEL}, והמוכר לא יקבל תמורה.
          </p>
          <p>
            אחרי מסירה דיגיטלית אין ביטול בשל חרטה, שינוי תוכניות או אי-הגעה. זכות הביטול בחוק הגנת הצרכן חלה על עסקה עם &quot;עוסק&quot;, והמוכרים כאן הם ככלל אנשים פרטיים; בנוסף, בכרטיס לאירוע היא אינה חלה בתוך 7 ימים (שאינם ימי מנוחה) לפני האירוע. זכות שהדין מקנה ואי אפשר לוותר עליה תכובד. אפשר לפרסם את הכרטיס מחדש בעמלת מוכר {SELLER_FEE_PERCENT}%.
          </p>
        </section>
        <section className="terms-section">
          <h2>3. איך פותחים מחלוקת בשער האירוע?</h2>
          <ol>
            <li>פנו מיד, ולא יאוחר מ{DISPUTE_WINDOW_LABEL} אחרי סיום האירוע.</li>
            <li>צרפו ראיה סבירה: סרטון קצר, צילום שגיאה, או אישור מצוות הקופה. אין חובה שזו יהיה סרטון בלבד.</li>
            <li>
              וואטסאפ <a href={SUPPORT_WHATSAPP_URL}>{SUPPORT_WHATSAPP_DISPLAY}</a> או{' '}
              <a href={`mailto:${SUPPORT_EMAIL}`}>{SUPPORT_EMAIL}</a>. אפשר גם <Link to="/cancel-transaction">טופס פנייה</Link>.
            </li>
          </ol>
        </section>
      </article>
    </div>
  );
}
