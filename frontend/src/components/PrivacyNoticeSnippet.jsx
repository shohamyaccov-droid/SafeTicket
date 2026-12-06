import { SUPPORT_EMAIL } from '../config/legalConfig';

export default function PrivacyNoticeSnippet() {
  return (
    <p className="privacy-notice-snippet" dir="rtl">
      מסירת הפרטים נעשית מרצונך (לא חלה חובה חוקית), אך בלעדיה לא נוכל להשלים את הפעולה/העברת התשלום.
      בעל השליטה במאגר הוא TradeTix ({SUPPORT_EMAIL}). המידע משמש לתפעול העסקה, תמיכה ואבטחה ומועבר
      לספקי תשתית וסליקה כמפורט ב<a href="/privacy">מדיניות הפרטיות</a>, שם מפורטות זכויותיך לעיון,
      תיקון ומחיקה.
    </p>
  );
}
