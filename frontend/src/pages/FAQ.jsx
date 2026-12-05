import { useState } from 'react';
import { Link } from 'react-router-dom';
import useBuyerServiceFeePercent from '../hooks/useBuyerServiceFeePercent';
import { formatBuyerFeePercent } from '../services/pricingSettings';
import PageSeo from '../components/PageSeo';
import { DEFAULT_SITE_TITLE } from '../utils/siteSeo';
import { staticPageBreadcrumbs } from '../content/staticPageMeta';
import './FAQ.css';
import geoAnswers from '../content/geo-answers.json';

const FAQ = () => {
  const [openIndex, setOpenIndex] = useState(null);
  const buyerFeePercent = useBuyerServiceFeePercent();
  const feeLabel = formatBuyerFeePercent(buyerFeePercent);

  const faqs = [
    {
      question: 'האם הרכישה בטוחה? מהי הגנת הקונה?',
      plainAnswer:
        'כן. כספי הרכישה מוחזקים בנאמנות ואינם מועברים למוכר מיד. שחרור למוכר מתבצע רק 36 שעות לאחר סיום האירוע, בכפוף לתקינות העסקה.',
      answer: (
        <>
          כן. כספי הרכישה מוחזקים בנאמנות ואינם מועברים למוכר מיד. שחרור למוכר מתבצע רק{' '}
          <strong>36 שעות לאחר סיום האירוע</strong>, בכפוף לתקינות העסקה. פירוט מלא בעמוד{' '}
          <Link to="/buyer-guarantee">הגנת הקונה</Link> וב־
          <Link to="/refunds">ביטולים והחזרים</Link>.
        </>
      ),
    },
    {
      question: 'מה קורה אם המופע מבוטל?',
      plainAnswer:
        'אם המארגן מבטל את האירוע סופית — מגיע החזר מלא של הסכום ששולם ל-TradeTix, בהתאם לתקנון ולעמוד ההחזרים.',
      answer: (
        <>
          אם המארגן מבטל את האירוע <strong>סופית</strong> (ללא מועד חדש מחייב) — אתם זכאים להחזר מלא
          של הסכום ששולם ל-TradeTix (מחיר הכרטיס + דמי שירות), בהתאם לתקנון ולעמוד ההחזרים. יעד טיפול:
          עד 10 ימי עסקים מאישור הביטול בפלטפורמה. ראו{' '}
          <Link to="/refunds">מטריצת החזרים</Link>.
        </>
      ),
    },
    {
      question: 'מה קורה אם המופע נדחה למועד חדש?',
      plainAnswer:
        'הכרטיס נשאר בתוקף למועד החדש. אין החזר אוטומטי רק בשל דחייה. אם יוכרז ביטול סופי — תחול מדיניות הביטול.',
      answer: (
        <>
          הכרטיס <strong>נשאר בתוקף</strong> למועד החדש. <strong>אין החזר אוטומטי</strong> רק בשל
          דחייה. אם אינכם יכולים להגיע — ניתן לנסות למכור מחדש באתר. אם בהמשך יוכרז ביטול סופי — תחול
          מדיניות הביטול (החזר מלא).
        </>
      ),
    },
    {
      question: 'מדיניות כרטיס מזויף / לא תקף (Fake Ticket Policy)',
      plainAnswer:
        'אם הכרטיס נדחה בכניסה פנו לתמיכה מהמקום עם תיעוד. במקרה מאומת מגיע החזר מלא והמוכר לא יקבל תמלוג.',
      answer: (
        <>
          אם הכרטיס נדחה בכניסה: (1) פנו לתמיכה <strong>מיד מהמקום</strong> או לכל המאוחר תוך שעה
          מסיום האירוע; (2) צרפו תיעוד (סרטון/צילום של הסריקה והודעת השגיאה); (3) במקרה מאומת — החזר
          מלא של מה ששולם ל-TradeTix, והמוכר לא יקבל תמלוג ועשוי להיחסם. פרטים:{' '}
          <Link to="/refunds">החזרים</Link> · <Link to="/buyer-guarantee">הגנת הקונה</Link> ·{' '}
          <Link to="/terms">תקנון</Link>.
        </>
      ),
    },
    {
      question: 'מתי אקבל את הכרטיסים?',
      answer:
        'כרטיסים דיגיטליים נמסרים בדרך כלל מיד או זמן קצר לאחר השלמת הרכישה (קובץ PDF / ברקוד במייל או באזור האישי). ודאו שפרטי האימייל נכונים ושמרו גיבוי לטלפון לפני ההגעה לאירוע.',
    },
    {
      question: 'מהן העמלות? (דמי שירות)',
      plainAnswer: `לקונים: דמי שירות ותפעול של ${feeLabel}% ממחיר הבסיס. למוכרים: עמלת מכירה 0% בעת זו. המחיר הסופי מוצג במסך התשלום.`,
      answer: (
        <>
          לקונים: דמי שירות ותפעול של <strong>{feeLabel}%</strong> ממחיר הבסיס של הכרטיס (או שיעור מופחת אם
          מוצג קופון בקופה). למוכרים: עמלת מכירה <strong>0%</strong> בעת זו. המחיר הסופי כולל עמלות
          מוצג במסך התשלום לפני אישור העסקה — בהתאם לתקנון סעיף שקיפות עמלות.
        </>
      ),
    },
    {
      question: 'מתי המוכר מקבל את הכסף?',
      plainAnswer:
        'הכסף נשמר בנאמנות ומשתחרר למוכר רק לאחר 36 שעות מסיום האירוע, בכפוף לתקינות הכרטיס ולסטטוס תקין של העסקה.',
      answer: (
        <>
          הכסף אינו מועבר מיד עם המכירה. הוא נשמר בנאמנות ומשתחרר למוכר רק לאחר{' '}
          <strong>36 שעות מסיום האירוע</strong>, בכפוף לכך שלא הוגשה תלונה מבוססת על תקינות הכרטיס
          ולסטטוס תקין של העסקה. פירוט ב־
          <Link to="/terms">תקנון</Link> ובדשבורד המוכר.
        </>
      ),
    },
    {
      question: 'האם אפשר לבטל את העסקה אם התחרטתי / לא יכולתי להגיע?',
      plainAnswer:
        'על פי חוק הגנת הצרכן (תקנות ביטול עסקה), כרטיסים לאירועי תרבות ובידור אינם ניתנים לביטול עקב \'שינוי דעת\' לאחר אספקתם הדיגיטלית. עם זאת, תמיד תוכלו להעלות את הכרטיס למכירה מחדש בפלטפורמה ב-0% עמלת מוכר.',
      answer:
        'על פי חוק הגנת הצרכן (תקנות ביטול עסקה), כרטיסים לאירועי תרבות ובידור אינם ניתנים לביטול עקב \'שינוי דעת\' לאחר אספקתם הדיגיטלית. עם זאת, תמיד תוכלו להעלות את הכרטיס למכירה מחדש בפלטפורמה ב-0% עמלת מוכר.',
    },
    {
      question: 'האם TradeTix היא המפיקה של האירוע?',
      plainAnswer:
        'לא. TradeTix היא זירת מסחר משנית המחברת בין מוכרים מאומתים לקונים, ואינה המפיקה של האירוע.',
      answer: (
        <>
          לא. TradeTix היא <strong>זירת מסחר משנית</strong> (marketplace) המחברת בין מוכרים מאומתים
          לקונים, וגובה תשלום כבית העסק הרשום. המפיק/בעל האירוע אינו TradeTix. ראו{' '}
          <Link to="/about">אודות</Link> ו־<Link to="/terms">תקנון — מעמד הפלטפורמה</Link>.
        </>
      ),
    },
    {
      question: 'איך פונים לתמיכה?',
      plainAnswer:
        'דרך עמוד צור קשר, כפתור ה-WhatsApp באתר, או פרטי הקשר בעמוד אודות. במחלוקת בכניסה לאירוע פנו בזמן אמת מהמקום.',
      answer: (
        <>
          דרך עמוד <Link to="/contact">צור קשר</Link>, כפתור ה-WhatsApp באתר, או פרטי הקשר בעמוד{' '}
          <Link to="/about">אודות</Link>. במחלוקת בכניסה לאירוע — פנו בזמן אמת מהמקום.
        </>
      ),
    },
  ];

  const toggleFAQ = (index) => {
    setOpenIndex((prev) => (prev === index ? null : index));
  };

  return (
    <div className="faq-container">
      <PageSeo
        title={`שאלות ותשובות | ${DEFAULT_SITE_TITLE}`}
        description="תשובות על רכישת כרטיסים, הגנת הקונה, עמלות, ביטול אירוע ומסירת PDF ב-TradeTix."
        path="/faq"
        breadcrumbs={staticPageBreadcrumbs('/faq')}
        jsonLd={{
          '@context': 'https://schema.org',
          '@type': 'FAQPage',
          mainEntity: [...geoAnswers.items.map((item) => ({
            '@type': 'Question',
            name: item.question,
            acceptedAnswer: { '@type': 'Answer', text: item.answer },
          })), ...faqs.map((faq) => ({
            '@type': 'Question',
            name: faq.question,
            acceptedAnswer: {
              '@type': 'Answer',
              text: faq.plainAnswer || (typeof faq.answer === 'string' ? faq.answer : faq.question),
            },
          }))],
        }}
      />
      <header className="faq-header">
        <h1>שאלות ותשובות</h1>
        <p>תשובות ברורות — מיושרות עם התקנון ומדיניות ההחזרים</p>
      </header>

      <div className="faq-list">
        {geoAnswers.items.map((item) => (
          <section key={item.question} className="faq-item open">
            <h2 className="faq-question-heading" style={{ padding: '1.25rem 1.5rem 0.4rem' }}>{item.question}</h2>
            <div className="faq-answer" style={{ maxHeight: 'none', padding: '0 1.5rem 1.25rem' }}>
              <p>{item.answer}</p>
            </div>
          </section>
        ))}
        {faqs.map((faq, index) => (
          <div key={faq.question} className={`faq-item ${openIndex === index ? 'open' : ''}`}>
            <h2 className="faq-question-heading">
              <button
                className="faq-question"
                onClick={() => toggleFAQ(index)}
                aria-expanded={openIndex === index}
                type="button"
              >
                <span>{faq.question}</span>
                <svg
                className="faq-icon"
                width="20"
                height="20"
                viewBox="0 0 20 20"
                fill="none"
                xmlns="http://www.w3.org/2000/svg"
                aria-hidden
              >
                <path
                  d="M5 7.5L10 12.5L15 7.5"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
                </svg>
              </button>
            </h2>
            <div className="faq-answer">
              <p>{faq.answer}</p>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
};

export default FAQ;
