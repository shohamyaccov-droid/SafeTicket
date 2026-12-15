import { Link } from 'react-router-dom';
import PageSeo from '../components/PageSeo';
import { getStaticPageMeta, staticPageBreadcrumbs } from '../content/staticPageMeta';
import { LAST_UPDATED_HE, SUPPORT_EMAIL, SUPPORT_WHATSAPP_DISPLAY, SUPPORT_WHATSAPP_URL } from '../config/legalConfig';
import '../styles/page-lux.css';
import './Terms.css';

/**
 * הצהרת נגישות — ת״י 5568 / WCAG 2.0 AA.
 */
const AccessibilityPage = () => {
  const meta = getStaticPageMeta('/accessibility');
  return (
    <div className="terms-container page-lux page-lux--narrow">
      <PageSeo
        title={meta.title}
        description={meta.description}
        path="/accessibility"
        breadcrumbs={staticPageBreadcrumbs('/accessibility')}
      />
      <article className="terms-card">
        <h1 className="terms-title">הצהרת נגישות</h1>
        <p style={{ textAlign: 'center', color: '#6b7280', marginBottom: '2rem' }}>
          עודכן לאחרונה: {LAST_UPDATED_HE}
        </p>

        <section className="terms-section">
          <p>
            אנו בפלטפורמת TradeTix רואים חשיבות עליונה בהנגשת השירות שלנו לאנשים עם מוגבלות, על מנת
            לאפשר לכלל הציבור לגלוש ולסחור בנוחות ובשוויון.
          </p>
        </section>

        <section className="terms-section">
          <h2>התאמות נגישות באתר</h2>
          <p>
            השירות מקוון בלבד, בלי קבלת קהל פיזית. האתר פועל מימין לשמאל, עם ניווט מקלדת, ותפריט נגישות שנשמר במפתח tradetix_a11y_prefs_v1. היעד הוא ת&quot;י 5568 ורמת WCAG 2.0 AA.
          </p>
          <p>
            בנוסף, בכל עמודי האתר זמין תפריט נגישות (הגדלת טקסט, ניגודיות גבוהה, הדגשת קישורים ועוד)
            וקישור &quot;דלג לתוכן הראשי&quot; למשתמשי מקלדת.
          </p>
        </section>

        <section className="terms-section">
          <h2>מגבלות ידועות</h2>
          <p>
            מפות המקומות האינטראקטיביות באירועים עשויות להיות פחות נגישות למשתמשי מקלדת וקורא מסך.
            כחלופה ניתן להשתמש בתצוגת רשימת הכרטיסים, או לפנות אלינו בוואטסאפ או בדוא״ל לקבלת עזרה ברכישה.
          </p>
        </section>

        <section className="terms-section">
          <h2>תאריך עדכון ההצהרה</h2>
          <p>תאריך עדכון ההצהרה: דצמבר 2026.</p>
        </section>

        <section className="terms-section">
          <h2>יצירת קשר בנושאי נגישות</h2>
          <p>
            אם נתקלתם בקושי כלשהו או בבעיית נגישות באתר, נשמח שתעדכנו אותנו כדי שנפעל לתקן זאת בהקדם.
            רכז הנגישות: שוהם יעקב. ניתן לפנות דרך עמוד <Link to="/contact">צור קשר</Link> באתר, או בדוא״ל{' '}
            <a href={`mailto:${SUPPORT_EMAIL}`}>{SUPPORT_EMAIL}</a>
            {' '}או בוואטסאפ <a href={SUPPORT_WHATSAPP_URL}>{SUPPORT_WHATSAPP_DISPLAY}</a>
            {' '}(נא לציין בנושא: &quot;נגישות&quot;).
          </p>
        </section>
      </article>
    </div>
  );
};

export default AccessibilityPage;
