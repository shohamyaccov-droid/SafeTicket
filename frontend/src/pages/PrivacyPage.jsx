import PageSeo from '../components/PageSeo';
import { getStaticPageMeta, staticPageBreadcrumbs } from '../content/staticPageMeta';
import { openCookieSettings } from '../utils/cookieConsent';
import {
  BUSINESS_ID,
  BUSINESS_LOCATION,
  BUSINESS_NAME,
  BUSINESS_STATUS,
  LAST_UPDATED_HE,
  SUPPORT_EMAIL,
  SUPPORT_WHATSAPP_DISPLAY,
} from '../config/legalConfig';
import './Terms.css';

const PrivacyPage = () => {
  const meta = getStaticPageMeta('/privacy');
  return (
    <div className="terms-container">
      <PageSeo title={meta.title} description={meta.description} path="/privacy" breadcrumbs={staticPageBreadcrumbs('/privacy')} />
      <article className="terms-card">
        <h1 className="terms-title">מדיניות פרטיות</h1>
        <p style={{ textAlign: 'center', color: '#6b7280' }}>עודכן לאחרונה: {LAST_UPDATED_HE}</p>

        <section className="terms-section">
          <h2>1. בעל השליטה במאגר</h2>
          <p>
            {BUSINESS_NAME} ({BUSINESS_STATUS}, ע.פ. {BUSINESS_ID}, {BUSINESS_LOCATION}).
            פניות: <a href={`mailto:${SUPPORT_EMAIL}`}>{SUPPORT_EMAIL}</a> · וואטסאפ {SUPPORT_WHATSAPP_DISPLAY}.
          </p>
        </section>

        <section className="terms-section">
          <h2>2. איזה מידע נאסף</h2>
          <p>
            פרטי חשבון וקופה כאורח (שם, אימייל, טלפון); פרטי תשלום למוכר (שם בעל החשבון, בנק, סניף, מספר חשבון או טלפון ביט);
            קובצי PDF של כרטיסים וקבלות; יומן הסכמה לדיוור (חותמת זמן וכתובת IP); הודעות רשימת המתנה ופניות תמיכה; מזהים מקוונים לניתוח שימוש.
            מספר זהות נאסף רק ממוכרים, בעת ההצטרפות כמוכר, לצורך אימות זהות, מניעת הונאה ותיעוד התשלום והנהלת החשבונות. הוא אינו נאסף מקונים, בקופה או בטופס פנייה. מספרי כרטיס אשראי אינם נשמרים בשרתי {BUSINESS_NAME}.
          </p>
        </section>

        <section className="terms-section">
          <h2>3. גורמים מעבדים ואחסון מחוץ לישראל</h2>
          <p>
            PayMe (סליקה), Cloudinary (אחסון קבצי כרטיס וקבלה), Render (אחסון ה-API ומסד הנתונים),
            Google (GA4 עם אנונימיזציית IP, Google Tag Manager, Google Ads, Google Fonts),
            Meta (Meta Pixel), PostHog (ניתוח מוצר כשהאסימון מוגדר), ו-WhatsApp (תמיכה).
            חלק מהשירותים שומרים מידע בענן בארה&quot;ב או באיחוד האירופי.
          </p>
        </section>

        <section className="terms-section">
          <h2>4. משכי שמירה</h2>
          <p>
            רשומות עסקה, הנהלת חשבונות ותשלום למוכר: 7 שנים (חובת מס). הוכחת הסכמה לדיוור: עד להסרה ועוד 7 שנים.
            קובצי כרטיס וקבלה: עד 90 יום אחרי האירוע, אלא אם פתוחה מחלוקת או הכחשת עסקה.
            נתוני חשבון: עד בקשת מחיקה, בכפוף לחובות שמירה לפי דין.
          </p>
        </section>

        <section className="terms-section">
          <h2>5. זכויות</h2>
          <p>
            לפי סעיפים 13–14 לחוק הגנת הפרטיות אפשר לבקש עיון בעברית, באנגלית או בערבית, תיקון ומחיקה, וגם הסרה מיידית מדיוור.
            פנו אל {SUPPORT_EMAIL}. נשיב בתוך 30 יום.
          </p>
        </section>

        <section className="terms-section" id="cookies">
          <h2>6. עוגיות</h2>
          <table className="terms-table">
            <thead>
              <tr>
                <th>קטגוריה</th>
                <th>מה נשמר</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>חיוניות</td>
                <td>localStorage: אסימוני כניסה, העדפות נגישות, באנר הודעה, בחירת עוגיות. sessionStorage: סל, קופה וטיוטה. עוגיית csrftoken.</td>
              </tr>
              <tr>
                <td>מדידה</td>
                <td>GA4, PostHog, ומזהה פנימי _tt_sid.</td>
              </tr>
              <tr>
                <td>שיווק</td>
                <td>Google Ads ו-Meta Pixel.</td>
              </tr>
            </tbody>
          </table>
          <p>
            <button type="button" className="contact-submit-btn" onClick={openCookieSettings}>
              עדכון הגדרות עוגיות
            </button>
          </p>
        </section>
      </article>
    </div>
  );
};

export default PrivacyPage;
