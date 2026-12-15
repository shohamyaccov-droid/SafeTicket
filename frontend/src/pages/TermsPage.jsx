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
  DISPUTE_WINDOW_LABEL,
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
            המוכר מצהיר שהכרטיס בבעלותו החוקית (או שיש לו זכות מלאה למכור אותו), שהוא מקורי ותקף, שלא נמכר ולא יוצע במקביל במקום אחר, ושהמחיר המבוקש אינו עולה על המחיר הנקוב של הכרטיס. האחריות לחוקיות המכירה, לרבות לפי האיסורים על ספסרות בכרטיסים, חלה על המוכר. לקונה מתווספת עמלת שירות של הפלטפורמה בלבד.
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
            עמלת המוכר היא {SELLER_FEE_PERCENT}%. בנפרד ממחיר הכרטיס, הקונה משלם {BUYER_FEE_LABEL} בשיעור {feeLabel}% ממחיר הבסיס (או השיעור המוצג בקופה לפני האישור).{' '}
            {BUYER_FEE_LABEL} הם תמורה של <bdi>{BUSINESS_NAME}</bdi> בעד הפעלת הזירה, הניהול והאבטחה. הם מוחזרים במלואם במקרים המפורטים בסעיף 7, ובכל מקרה אחר — בכפוף לדין.
          </p>
        </section>

        <section className="terms-section">
          <h2>6. החזקת כספים, שחרור, קיזוז והקפאה</h2>
          <p>
            כספי הכרטיס מוחזקים על ידי <bdi>{BUSINESS_NAME}</bdi> עד לשחרורם, ומועברים למוכר בהעברה בנקאית או בביט {ESCROW_RELEASE_HOURS} שעות לאחר תום האירוע, אם לא נפתחה מחלוקת מבוססת.{' '}
            <Bidi>{PAYMENT_SERVICES_EXEMPTION_NOTICE}</Bidi> עם השחרור הכסף מועבר ישירות לפי פרטי התשלום שהמוכר מסר, בלי לצבור יתרות ארנק פתוחות מעבר למגבלות הדין.
            דיוק פרטי התשלום הוא באחריות המוכר.
          </p>
          <p>
            <bdi>{BUSINESS_NAME}</bdi> רשאית לקזז מכל סכום שמגיע למוכר סכומים שהוא חב לה, לרבות החזרים לקונים, ביטולי עסקה מצד חברת האשראי (chargeback) ועלויות טיפול בעסקה כושלת.
            בחשד סביר להונאה או להפרת התקנון, <bdi>{BUSINESS_NAME}</bdi> רשאית להקפיא כספים עד לסיום הבירור.
          </p>
        </section>

        <section className="terms-section">
          <h2>7. אספקה דיגיטלית, ביטולים, דחיית אירוע ומחלוקות</h2>
          <p>
            הכרטיס הדיגיטלי נמסר עם אישור התשלום. לאחר המסירה העסקה סופית, ואי אפשר לבטל אותה בשל חרטה, לרבות שינוי תוכניות, אי-הגעה או ירידת מחירים. אפשר תמיד לפרסם את הכרטיס מחדש ב-<bdi>{BUSINESS_NAME}</bdi> בעמלת מוכר {SELLER_FEE_PERCENT}%.
          </p>
          <p>
            הסבר לגבי ביטול מחרטה: זכות הביטול בעסקת מכר מרחוק לפי חוק הגנת הצרכן, התשמ&quot;א–1981, חלה על עסקה בין &quot;עוסק&quot; לצרכן. המוכרים באתר הם ככלל אנשים פרטיים, ולכן ככלל זכות זו אינה חלה על העסקה. בנוסף, כרטיס לאירוע הוא שירות שניתן במועד מסוים, ולפי החוק זכות הביטול אינה חלה כשהביטול נעשה בתוך 7 ימים (שאינם ימי מנוחה) לפני האירוע.
            אם במקרה מסוים הדין מקנה זכות ביטול שאי אפשר לוותר עליה, היא תכובד בהתאם לדין.
          </p>
          <p>
            בביטול אירוע או בדחיית תאריך (לא כולל שינוי שעה או פתיחת דלתות באותו יום) העסקה מבוטלת והקונה מקבל החזר של 100% מהסכום ששולם, כולל {BUYER_FEE_LABEL}, בתוך עד 10 ימי עסקים. במקרה כזה המוכר אינו מקבל תמורה.
            לאחר ביטול או החזר אסור להשתמש בברקוד במועד שנקבע מחדש; שימוש כזה הוא הונאה. הבעלות בכרטיס חוזרת למוכר לצורך פנייה לקופה הראשית.
          </p>
          <p>
            אם נמנעה כניסה בשער, יש לדווח בהקדם ולא יאוחר מ{DISPUTE_WINDOW_LABEL} אחרי סיום האירוע, עם ראיה סבירה מהאולם או מהקופה (סרטון קצר, צילום שגיאת סריקה, או אישור בכתב או בהקלטה מצוות המקום). אין חובה בלעדית לסרטון.
            לאחר אימות יוחזר לקונה 100% מהסכום ששולם, כולל {BUYER_FEE_LABEL}, והמוכר לא יקבל תמורה.
          </p>
        </section>

        <section className="terms-section">
          <h2>8. הונאה, כרטיס כפול והכחשת עסקה</h2>
          <p>
            אסור למכור או להשתמש בברקוד כפול, ואסור להכחיש עסקה בחוסר תום לב. <bdi>{BUSINESS_NAME}</bdi> רשאית להקפיא תשלום, להשעות חשבון, לדרוש שיפוי, ולהעביר לגופי סליקה ולרשויות יומני טכניים (כתובת IP וחותמות מסירה או הורדה).
          </p>
        </section>

        <section className="terms-section">
          <h2>9. שימוש אסור</h2>
          <p>
            אסור להציע כרטיס מזויף, גנוב, כפול או כזה שאין לך זכות למכור; להשלים עסקה שהתחילה באתר מחוץ לאתר כדי להימנע מעמלות; להתחזות לאדם אחר או להשתמש בפרטים של אחר; לפתוח כמה חשבונות כדי לעקוף הגבלה; להפעיל בוטים, סקרייפינג או כל אמצעי אוטומטי; ולעשות באתר כל שימוש שאינו חוקי.
          </p>
        </section>

        <section className="terms-section">
          <h2>10. השעיה וחסימה</h2>
          <p>
            בחשד סביר להפרת התקנון, להונאה או לסיכון למשתמשים אחרים, <bdi>{BUSINESS_NAME}</bdi> רשאית להשעות או לחסום חשבון, להסיר מודעות, לסרב לבצע עסקה ולדרוש אימות נוסף. חסימה אינה מבטלת חובות שנוצרו לפניה.
          </p>
        </section>

        <section className="terms-section">
          <h2>11. הגבלת אחריות</h2>
          <p>
            אחריות <bdi>{BUSINESS_NAME}</bdi> בעסקה מוגבלת לסכום ששולם באותה הזמנה, בלי לגרוע מההחזרים בסעיף 7. אין אחריות לנזק עקיף, לרבות נסיעות, חניה ולינה. <bdi>{BUSINESS_NAME}</bdi> אינה אחראית לאירוע עצמו, לתוכנו או לבטיחות במקום, שהם באחריות המארגן ובעל המקום. ההגבלות בסעיף זה לא יחולו ככל שהדין אינו מתיר אותן.
          </p>
        </section>

        <section className="terms-section">
          <h2>12. שיפוי</h2>
          <p>
            המשתמש ישפה את <bdi>{BUSINESS_NAME}</bdi> בגין נזק, תביעה או הוצאה סבירה (לרבות שכר טרחת עורך דין) שנגרמו בשל הפרת התקנון על ידו, בשל תוכן שהעלה או בשל עסקה שביצע באתר.
          </p>
        </section>

        <section className="terms-section">
          <h2>13. תוכן שמשתמשים מעלים</h2>
          <p>
            מי שמעלה לאתר קובץ כרטיס, תמונה או תיאור מודעה מצהיר שיש לו זכות לעשות זאת, אחראי לתוכן לבדו, ומעניק ל-<bdi>{BUSINESS_NAME}</bdi> רשות להשתמש בתוכן ולהציגו ככל הנדרש למתן השירות. <bdi>{BUSINESS_NAME}</bdi> רשאית להסיר תוכן שמפר את התקנון או את הדין.
          </p>
        </section>

        <section className="terms-section">
          <h2>14. קניין רוחני ודיוור</h2>
          <p>
            זכויות הקניין הרוחני באתר שייכות ל-<bdi>{BUSINESS_NAME}</bdi>. שמות וסמלים של אמנים, קבוצות ואולמות שייכים לבעליהם ומוצגים רק כדי לזהות את האירוע. דיוור שיווקי נשלח רק אחרי הסכמה מפורשת, וניתן להסיר אותו מיד.
          </p>
        </section>

        <section className="terms-section">
          <h2>15. הפסקת פעילות</h2>
          <p>
            אם <bdi>{BUSINESS_NAME}</bdi> תחליט להפסיק את פעילות האתר, תינתן הודעה מראש בזמן סביר. עסקאות פתוחות יושלמו, או יבוטלו בהחזר מלא לקונה, וכל הכספים שמגיעים למוכרים ישולמו להם.
          </p>
        </section>

        <section className="terms-section">
          <h2>16. כוח עליון, שינויים בתקנון, דין וסמכות שיפוט</h2>
          <p>
            <bdi>{BUSINESS_NAME}</bdi> לא תיחשב כמי שהפרה את התקנון בשל עיכוב שנגרם מנסיבות שאינן בשליטתה, כגון מלחמה, מגפה, או תקלה אצל ספק הסליקה או הבנקים.
            התקנון עשוי להתעדכן מעת לעת. שינוי מהותי יפורסם באתר לפני שייכנס לתוקף, ועסקה שכבר בוצעה תמשיך להיות כפופה לתקנון שהיה בתוקף בעת ביצועה.
            אם סעיף מסוים בתקנון ייקבע כבטל, יתר הסעיפים ימשיכו לחול.
            על התקנון חל דין מדינת ישראל בלבד. סמכות השיפוט הבלעדית נתונה לבתי המשפט המוסמכים במחוז תל אביב-יפו.
            שאלות: <Link to="/contact">צור קשר</Link>.
          </p>
        </section>
      </article>
    </div>
  );
};

export default TermsPage;
