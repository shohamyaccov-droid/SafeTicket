import { useState } from 'react';
import { Link } from 'react-router-dom';
import { contactAPI } from '../services/api';
import { apiErrorMessageHe } from '../utils/apiErrors';
import PageSeo from '../components/PageSeo';
import PrivacyNoticeSnippet from '../components/PrivacyNoticeSnippet';
import { getStaticPageMeta, staticPageBreadcrumbs } from '../content/staticPageMeta';
import {
  DISPUTE_WINDOW_HOURS,
  ESCROW_RELEASE_HOURS,
  LAST_UPDATED_HE,
  SUPPORT_WHATSAPP_DISPLAY,
  SUPPORT_WHATSAPP_URL,
} from '../config/legalConfig';
import '../styles/page-lux.css';
import './Terms.css';
import './Contact.css';

const INITIAL = {
  fullName: '',
  email: '',
  phone: '',
  orderNumber: '',
  reason: '',
  details: '',
};

/**
 * מדיניות ביטולים + טופס ביטול עסקה (חוק הגנת הצרכן / תקנות ביטול עסקה).
 */
export default function CancelTransactionPage() {
  const meta = getStaticPageMeta('/cancel-transaction');
  const [form, setForm] = useState(INITIAL);
  const [busy, setBusy] = useState(false);
  const [success, setSuccess] = useState(false);
  const [error, setError] = useState('');

  const onChange = (e) => {
    setForm((prev) => ({ ...prev, [e.target.name]: e.target.value }));
    setError('');
  };

  const onSubmit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError('');
    setSuccess(false);
    try {
      const message = [
        'פניית תמיכה (טופס ביטול עסקה)',
        `טלפון: ${form.phone.trim()}`,
        `סיבה: ${form.reason.trim()}`,
        `פירוט: ${form.details.trim()}`,
      ].join('\n');
      await contactAPI.createContactMessage({
        name: form.fullName.trim(),
        email: form.email.trim(),
        order_number: form.orderNumber.trim().slice(0, 100),
        message,
      });
      setSuccess(true);
      setForm(INITIAL);
    } catch (err) {
      setError(apiErrorMessageHe(err, 'שליחת הבקשה נכשלה. נסו שוב או פנו דרך צור קשר.'));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="terms-container page-lux page-lux--narrow">
      <PageSeo
        title={meta?.title || 'ביטול עסקה | TradeTix'}
        description={meta?.description || 'מדיניות ביטולים והחזרים וטופס ביטול עסקה ב-TradeTix.'}
        path="/cancel-transaction"
        breadcrumbs={staticPageBreadcrumbs('/cancel-transaction')}
      />
      <article className="terms-card">
        <h1 className="terms-title">מדיניות ביטולים והחזרים / טופס ביטול עסקה</h1>
        <p style={{ textAlign: 'center', color: '#6b7280', marginBottom: '1.5rem' }}>
          עודכן לאחרונה: {LAST_UPDATED_HE}
        </p>

        <section className="terms-section">
          <h2>הודעה משפטית</h2>
          <p>
            בהתאם לחוק הגנת הצרכן, התשמ&quot;א–1981 ותקנות ביטול עסקה, כרטיסים למופעים ואירועי בידור
            שנקבעו להם מועד ודאי אינם ניתנים לביטול עקב שינוי דעת לאחר אספקתם הדיגיטלית, אלא במקרים
            של ביטול האירוע על ידי המארגן או בהתאם להוראות הדין. במקרה של זכאות להחזר לפי התקנון,
            הכספים יושבו בהתאם למדיניות מנגנון הנאמנות.
          </p>
          <p>
            לפירוט נוסף ראו גם את עמוד{' '}
            <Link to="/refunds">ביטולים, אחריות והחזרים</Link> ואת{' '}
            <Link to="/terms">תקנון ותנאי השימוש</Link>.
          </p>
        </section>

        <section className="terms-section">
          <h2>טופס ביטול עסקה מקוון</h2>
          <p className="contact-error" role="note">
            בעיה בכניסה לאירוע עכשיו? פנו מיד בוואטסאפ{' '}
            <a href={SUPPORT_WHATSAPP_URL}>{SUPPORT_WHATSAPP_DISPLAY}</a> כדי להקפיא את שחרור התשלום ({ESCROW_RELEASE_HOURS} שעות).
            שליחת הטופס פותחת פניית תמיכה, לא ביטול אוטומטי. נחזור בתוך יום עסקים אחד. יש לדווח על כרטיס שנדחה בשער עד {DISPUTE_WINDOW_HOURS} שעות מסיום האירוע.
          </p>

          {success ? (
            <div className="contact-success" role="status">
              בקשת הביטול נשלחה בהצלחה. צוות TradeTix יבדוק את הפרטים ויחזור אליכם בהקדם.
            </div>
          ) : null}
          {error ? (
            <div className="contact-error" role="alert">
              {error}
            </div>
          ) : null}

          <form className="contact-form" onSubmit={onSubmit} dir="rtl" style={{ marginTop: '1rem' }}>
            <div className="form-group">
              <label htmlFor="cancel-fullName">שם מלא *</label>
              <input
                id="cancel-fullName"
                name="fullName"
                type="text"
                required
                autoComplete="name"
                value={form.fullName}
                onChange={onChange}
                disabled={busy}
              />
            </div>
            <div className="form-group">
              <label htmlFor="cancel-email">אימייל *</label>
              <input id="cancel-email" name="email" type="email" required autoComplete="email" value={form.email} onChange={onChange} disabled={busy} />
            </div>
            <div className="form-group">
              <label htmlFor="cancel-phone">טלפון *</label>
              <input id="cancel-phone" name="phone" type="tel" required autoComplete="tel" value={form.phone} onChange={onChange} disabled={busy} />
            </div>
            <div className="form-group">
              <label htmlFor="cancel-order">מספר הזמנה *</label>
              <input id="cancel-order" name="orderNumber" type="text" required value={form.orderNumber} onChange={onChange} disabled={busy} />
            </div>
            <div className="form-group">
              <label htmlFor="cancel-reason">סיבת הפנייה *</label>
              <select id="cancel-reason" name="reason" required value={form.reason} onChange={onChange} disabled={busy}>
                <option value="">בחרו</option>
                <option value="ביטול או דחיית תאריך אירוע">ביטול או דחיית תאריך אירוע</option>
                <option value="בעיה בכניסה לאירוע – דחוף">בעיה בכניסה לאירוע – דחוף</option>
                <option value="בקשת ביטול עסקה">בקשת ביטול עסקה</option>
                <option value="אחר">אחר</option>
              </select>
            </div>
            <div className="form-group">
              <label htmlFor="cancel-details">פירוט *</label>
              <textarea id="cancel-details" name="details" required rows={4} value={form.details} onChange={onChange} disabled={busy} />
            </div>
            <button type="submit" className="contact-submit-btn" disabled={busy}>
              {busy ? 'שולח…' : 'שליחת פנייה'}
            </button>
          </form>
          <PrivacyNoticeSnippet />
        </section>
      </article>
    </div>
  );
}
