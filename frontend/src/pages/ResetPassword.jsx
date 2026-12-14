import { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { authAPI } from '../services/api';
import PageSeo from '../components/PageSeo';
import './Auth.css';

const asList = (v) => (Array.isArray(v) ? v : typeof v === 'string' ? [v] : []);

const ResetPassword = () => {
  const { uid, token } = useParams();
  const [password, setPassword] = useState('');
  const [password2, setPassword2] = useState('');
  const [loading, setLoading] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState('');
  const [fieldErrors, setFieldErrors] = useState({});

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    setFieldErrors({});
    if (password !== password2) {
      setFieldErrors({ new_password2: ['הסיסמאות אינן תואמות.'] });
      return;
    }
    setLoading(true);
    try {
      await authAPI.confirmPasswordReset({
        uid,
        token,
        new_password: password,
        new_password2: password2,
      });
      setDone(true);
    } catch (err) {
      const data = err?.response?.data;
      if (!err?.response) {
        setError('שגיאת תקשורת עם השרת. נסו שוב.');
      } else if (err.response.status === 429) {
        setError('יותר מדי ניסיונות. נסו שוב מאוחר יותר.');
      } else {
        setFieldErrors({
          new_password: asList(data?.new_password),
          new_password2: asList(data?.new_password2),
        });
        const general = typeof data?.error === 'string' ? data.error : '';
        if (general) setError(general);
        else if (!asList(data?.new_password).length && !asList(data?.new_password2).length) {
          setError('לא ניתן היה לעדכן את הסיסמה. נסו שוב.');
        }
      }
    } finally {
      setLoading(false);
    }
  };

  const pwErrors = asList(fieldErrors.new_password);
  const pw2Errors = asList(fieldErrors.new_password2);

  return (
    <div className="auth-container">
      <PageSeo
        title="איפוס סיסמה | TradeTix"
        description="בחירת סיסמה חדשה לחשבון TradeTix."
        path="/reset-password"
        robots="noindex, nofollow"
      />
      <section className="auth-card">
        <h1>סיסמה חדשה</h1>
        <div aria-live="polite" role="status">
          {done ? (
            <div className="auth-success-box">הסיסמה עודכנה בהצלחה. אפשר להתחבר עם הסיסמה החדשה.</div>
          ) : null}
          {error ? <div className="error-box">{error}</div> : null}
        </div>
        {done ? (
          <div className="auth-card-actions">
            <Link to="/login" className="auth-button" style={{ textAlign: 'center', textDecoration: 'none', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
              להתחברות
            </Link>
          </div>
        ) : (
          <form onSubmit={handleSubmit} noValidate className="login-form-mobile">
            <div className="form-group">
              <label htmlFor="reset-password">סיסמה חדשה</label>
              <input
                type="password"
                id="reset-password"
                name="new_password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
                autoComplete="new-password"
                autoCapitalize="none"
                autoCorrect="off"
                spellCheck="false"
                aria-invalid={pwErrors.length > 0}
                aria-describedby={pwErrors.length ? 'reset-password-error' : undefined}
              />
              {pwErrors.length ? (
                <div id="reset-password-error" className="auth-field-error">
                  {pwErrors.map((m) => <p key={m} style={{ margin: 0 }}>{m}</p>)}
                </div>
              ) : null}
            </div>
            <div className="form-group">
              <label htmlFor="reset-password2">אימות סיסמה</label>
              <input
                type="password"
                id="reset-password2"
                name="new_password2"
                value={password2}
                onChange={(e) => setPassword2(e.target.value)}
                required
                autoComplete="new-password"
                autoCapitalize="none"
                autoCorrect="off"
                spellCheck="false"
                aria-invalid={pw2Errors.length > 0}
                aria-describedby={pw2Errors.length ? 'reset-password2-error' : undefined}
              />
              {pw2Errors.length ? (
                <div id="reset-password2-error" className="auth-field-error">
                  {pw2Errors.map((m) => <p key={m} style={{ margin: 0 }}>{m}</p>)}
                </div>
              ) : null}
            </div>
            <button type="submit" disabled={loading} className="auth-button">
              {loading ? 'שומר...' : 'שמירת סיסמה חדשה'}
            </button>
            <p className="auth-footer">
              <Link to="/forgot-password" className="auth-text-link">בקשת קישור חדש</Link>
            </p>
          </form>
        )}
      </section>
    </div>
  );
};

export default ResetPassword;
