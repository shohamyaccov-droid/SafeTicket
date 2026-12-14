import { useState } from 'react';
import { Link } from 'react-router-dom';
import { authAPI } from '../services/api';
import PageSeo from '../components/PageSeo';
import './Auth.css';

const GENERIC_SUCCESS = 'אם קיים חשבון עם כתובת האימייל הזו, שלחנו אליה הוראות לאיפוס הסיסמה.';

const ForgotPassword = () => {
  const [email, setEmail] = useState('');
  const [loading, setLoading] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState('');

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    const value = email.trim();
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value)) {
      setError('נא להזין כתובת אימייל תקינה');
      return;
    }
    setLoading(true);
    try {
      await authAPI.requestPasswordReset(value);
      setDone(true);
    } catch (err) {
      if (err?.response?.status === 429) {
        setError('נשלחו יותר מדי בקשות. נסו שוב מאוחר יותר.');
      } else if (!err?.response) {
        setError('שגיאת תקשורת עם השרת. נסו שוב.');
      } else {
        setError('לא הצלחנו לשלוח את הבקשה. נסו שוב מאוחר יותר.');
      }
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="auth-container">
      <PageSeo
        title="שכחתי סיסמה | TradeTix"
        description="איפוס סיסמה לחשבון TradeTix."
        path="/forgot-password"
        robots="noindex, nofollow"
      />
      <section className="auth-card">
        <h1>שכחתי סיסמה</h1>
        <div aria-live="polite" role="status">
          {done ? <div className="auth-success-box">{GENERIC_SUCCESS}</div> : null}
          {error ? <div className="error-box">{error}</div> : null}
        </div>
        {done ? null : (
          <form onSubmit={handleSubmit} noValidate className="login-form-mobile">
            <p className="auth-intro">נשלח אליכם קישור לבחירת סיסמה חדשה.</p>
            <div className="form-group">
              <label htmlFor="forgot-email">אימייל</label>
              <input
                type="email"
                id="forgot-email"
                name="email"
                value={email}
                onChange={(e) => {
                  setEmail(e.target.value);
                  if (error) setError('');
                }}
                required
                autoComplete="email"
                inputMode="email"
                autoCapitalize="none"
                autoCorrect="off"
                spellCheck="false"
                dir="ltr"
                placeholder="you@example.com"
              />
            </div>
            <button type="submit" disabled={loading} className="auth-button">
              {loading ? 'שולח...' : 'שלחו לי קישור לאיפוס'}
            </button>
          </form>
        )}
        <p className="auth-footer">
          <Link to="/login" className="auth-text-link">חזרה להתחברות</Link>
        </p>
      </section>
    </div>
  );
};

export default ForgotPassword;
