import { Link } from 'react-router-dom';
import useBuyerServiceFeePercent from '../hooks/useBuyerServiceFeePercent';
import { formatBuyerFeePercent } from '../services/pricingSettings';
import PageSeo from '../components/PageSeo';
import Bidi from '../components/Bidi';
import { getStaticPageMeta, staticPageBreadcrumbs } from '../content/staticPageMeta';
import {
  BUSINESS_ID,
  BUSINESS_LOCATION,
  BUSINESS_NAME,
  BUSINESS_STATUS,
  BUYER_FEE_LABEL,
  DISPUTE_WINDOW_HOURS,
  ESCROW_RELEASE_HOURS,
  LAST_UPDATED_HE,
  PAYMENT_SERVICES_EXEMPTION_NOTICE,
  SELLER_FEE_PERCENT,
  SUPPORT_EMAIL,
  SUPPORT_WHATSAPP_DISPLAY,
} from '../config/legalConfig';
import '../styles/page-lux.css';
import './Terms.css';

const TermsPage = () => {
  const buyerFeePercent = useBuyerServiceFeePercent();
  const feeLabel = formatBuyerFeePercent(buyerFeePercent);
  const meta = getStaticPageMeta('/terms');

  return (
    <div className="terms-container page-lux page-lux--narrow">
      <PageSeo
        title={meta.title}
        description={meta.description}
        path="/terms"
        breadcrumbs={staticPageBreadcrumbs('/terms')}
      />
      <article className="terms-card">
        <span className="page-lux-kicker">מסמכים משפטיים</span>
        <h1 className="terms-title">תקנון ותנאי שימוש — <bdi>{BUSINESS_NAME}</bdi></h1>
        <p className="terms-updated">
          עודכן לאחרונה: {LAST_UPDATED_HE}
        </p>

        <section className="terms-section">
          <h2>1. כללי וזהות המפעיל</h2>
          <p>
            השימוש באתר מותר לבני 18 ומעלה. המפעיל הוא <bdi>{BUSINESS_NAME}</bdi> ({BUSINESS_STATUS}, ע.פ. {BUSINESS_ID}), {BUSINESS_LOCATION}.
            יצירת קשר: <a href={`mailto:${SUPPORT_EMAIL}`}><bdi>{SUPPORT_EMAIL}</bdi></a>, וואטסאפ <bdi>{SUPPORT_WHATSAPP_DISPLAY}</bdi>.
            גלישה, העלאת כרטיס או רכישה מהווים הסכמה לתקנון זה. במקרה של סתירה עם הוראת דין קוגנטית — תגבר הוראת הדין.
          </p>
        </section>

        <section className="terms-section">
          <h2>2. מהות השירות ומעמד התיווך</h2>
          <p>
            <bdi>{BUSINESS_NAME}</bdi> היא זירת תיווך טכנולוגית בין מוכרים פרטיים לקונים פרטיים בשוק המשני.
            הסכם המכר של הכרטיס הוא בין המוכר לקונה. <bdi>{BUSINESS_NAME}</bdi> אינה הקופה הראשית, אינה מפיקת האירוע ואינה מנפיקת הכרטיס.
          </p>
        </section>

        <section className="terms-section">
          <h2>3. העלאת כרטיסים והצהרות המוכר</h2>
          <p>
            המוכר מצהיר שהכרטיס בבעלותו החוקית, מקורי, לא נמכר ולא יוצע במקביל במקום אחר, ושהמחיר המבוקש אינו עולה על המחיר הנקוב של הכרטיס, בהתאם לסעיף 194א לחוק העונשין (איסור ספסרות). לקונה מתווספת עמלת שירות של הפלטפורמה בלבד.
            דיווח המס, ככל שחל, הוא באחריות המוכר בלבד. בדיקת המודעה לפני פרסום (עד 24 שעות) היא בדיקה טכנית בסיסית ואינה מעבירה את אחריות המוכר אל <bdi>{BUSINESS_NAME}</bdi>.
          </p>
        </section>

        <section className="terms-section">
          <h2>4. רכישה ישירה והצעות נגדיות</h2>
          <p>
            ברכישה ישירה הכרטיס נשמר לזמן קצר במסך התשלום. אחרי שהצעת נגד אושרה, לקונה יש עד 24 שעות להשלים תשלום, או עד תחילת האירוע — המוקדם מביניהם.
            אישור מודעה עשוי לארוך עד 24 שעות. התמורה למוכר משתחררת {ESCROW_RELEASE_HOURS} שעות לאחר תום האירוע.
            הכרטיס לא ננעל סופית עד לאישור התשלום בפועל.
          </p>
        </section>

        <section className="terms-section">
          <h2>5. תמחור ו{BUYER_FEE_LABEL}</h2>
          <p>
            עמלת המוכר היא {SELLER_FEE_PERCENT}%. בנפרד ממחיר הכרטיס, הקונה משלם {BUYER_FEE_LABEL} בשיעור {feeLabel}% ממחיר הבסיס (או השיעור המוצג בקופה לפני האישור).
            {BUYER_FEE_LABEL} הם תמורה נפרדת של <bdi>{BUSINESS_NAME}</bdi> בעד הפעלת הזירה, הניהול והאבטחה, ואינם ניתנים להחזר.
          </p>
        </section>

        <section className="terms-section">
          <h2>6. מנגנון הנאמנות, שחרור כספים ורגולציית תשלומים</h2>
          <p>
            כספי הכרטיס נשמרים בנאמנות עבור המוכר ומועברים בהעברה בנקאית או בביט {ESCROW_RELEASE_HOURS} שעות לאחר תום האירוע, אם לא נפתחה מחלוקת מבוססת.
            <Bidi>{PAYMENT_SERVICES_EXEMPTION_NOTICE}</Bidi> עם השחרור הכסף מועבר ישירות לפי פרטי התשלום שהמוכר מסר, בלי לצבור יתרות ארנק פתוחות מעבר למגבלות הדין.
            דיוק פרטי התשלום הוא באחריות המוכר.
          </p>
        </section>

        <section className="terms-section">
          <h2>7. אספקה דיגיטלית, ביטולים, דחיית אירוע ומחלוקות</h2>
          <p>
            הכרטיס הדיגיטלי נמסר עם אישור התשלום. עסקת כרטיס דיגיטלי בין אנשים פרטיים סופית לאחר המסירה, ואינה ניתנת לביטול בשל שינוי דעת או אי-הגעה, מבלי לגרוע מזכויות ביטול קוגנטיות לפי חוק הגנת הצרכן, התשמ&quot;א–1981, ככל שחלות. אפשר תמיד לפרסם את הכרטיס מחדש ב-<bdi>{BUSINESS_NAME}</bdi> בעמלת מוכר {SELLER_FEE_PERCENT}%.
          </p>
          <p>
            בביטול אירוע או בדחיית תאריך (לא כולל שינוי שעה או פתיחת דלתות באותו יום) העסקה מבוטלת והקונה מקבל החזר של 100% ממחיר הכרטיס בתוך עד 10 ימי עסקים. {BUYER_FEE_LABEL} נגבים בנפרד ואינם מוחזרים.
            לאחר ביטול או החזר אסור להשתמש בברקוד במועד שנקבע מחדש; שימוש כזה הוא הונאה. הבעלות בכרטיס חוזרת למוכר לצורך פנייה לקופה הראשית.
          </p>
          <p>
            אם נמנעה כניסה בשער, יש לדווח בהקדם ולא יאוחר מ-{DISPUTE_WINDOW_HOURS} שעות מסיום האירוע, עם ראיה סבירה מהאולם או מהקופה (סרטון קצר, צילום שגיאת סריקה, או אישור בכתב או בהקלטה מצוות המקום). אין חובה בלעדית לסרטון.
            לאחר אימות יוחזר 100% ממחיר הכרטיס. {BUYER_FEE_LABEL} אינם מוחזרים, והמוכר לא יקבל תמורה.
          </p>
        </section>

        <section className="terms-section">
          <h2>8. הונאה, כרטיס כפול והכחשת עסקה</h2>
          <p>
            אסור למכור או להשתמש בברקוד כפול, ואסור להכחיש עסקה בחוסר תום לב. <bdi>{BUSINESS_NAME}</bdi> רשאית להקפיא תשלום, להשעות חשבון, לדרוש שיפוי, ולהעביר לגופי סליקה ולרשויות יומני טכניים (כתובת IP וחותמות מסירה או הורדה).
          </p>
        </section>

        <section className="terms-section">
          <h2>9. הגבלת אחריות</h2>
          <p>
            אחריות <bdi>{BUSINESS_NAME}</bdi> בעסקה מוגבלת לסכום מחיר הכרטיס ששולם באותה הזמנה, בלי לגרוע מההחזרים בסעיף 7. אין אחריות לנזק עקיף, לרבות נסיעות, חניה ולינה.
          </p>
        </section>

        <section className="terms-section">
          <h2>10. קניין רוחני ודיוור</h2>
          <p>
            זכויות הקניין הרוחני באתר שייכות ל-<bdi>{BUSINESS_NAME}</bdi>. דיוור שיווקי נשלח רק אחרי הסכמה מפורשת, וניתן להסיר אותו מיד.
          </p>
        </section>

        <section className="terms-section">
          <h2>11. שינויים, דין וסמכות שיפוט</h2>
          <p>
            על התקנון חל דין מדינת ישראל בלבד. סמכות השיפוט הבלעדית נתונה לבתי המשפט המוסמכים במחוז תל אביב-יפו.
            שאלות: <Link to="/contact">צור קשר</Link>.
          </p>
        </section>
      </article>
    </div>
  );
};

export default TermsPage;
