/* eslint-disable react/prop-types */
import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { toastError, toastSuccess } from '../utils/toast';
import { apiErrorMessageHe } from '../utils/apiErrors';
import { isValidRequiredEmail, isValidRequiredPhone, validateRequiredEmail, validateRequiredPhone } from '../utils/contactValidation';
import MarketingConsentCheckbox from './MarketingConsentCheckbox';
import PrivacyNoticeSnippet from './PrivacyNoticeSnippet';
import './MarketingConsentCheckbox.css';
import '../pages/Auth.css';

const MIN_PASSWORD_LENGTH = 8; // Django MinimumLengthValidator default (see AUTH_PASSWORD_VALIDATORS)

export default function RegisterForm({ onSuccess, onRequestLogin, idPrefix = 'register' } = {}) {
  const [formData, setFormData] = useState({
    first_name: '',
    last_name: '',
    email: '',
    phone_number: '',
    password: '',
    password2: '',
    agreed_to_marketing: false,
  });
  const [error, setError] = useState('');
  const [fieldErrors, setFieldErrors] = useState({});
  const [acceptedLegal, setAcceptedLegal] = useState(false);
  const [loading, setLoading] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const errorRef = useRef(null);
  const { register } = useAuth();
  const navigate = useNavigate();
  const fieldId = (name) => `${idPrefix}-${name}`;
  const errorId = (name) => `${fieldId(name)}-error`;
  const a11yProps = (name, extraDescribedBy) => {
    const describedBy = [fieldErrors[name] ? errorId(name) : null, extraDescribedBy].filter(Boolean).join(' ');
    return {
      'aria-invalid': fieldErrors[name] ? 'true' : undefined,
      'aria-describedby': describedBy || undefined,
    };
  };

  useEffect(() => {
    if (error && errorRef.current && typeof errorRef.current.scrollIntoView === 'function') {
      errorRef.current.scrollIntoView({ block: 'center', behavior: 'smooth' });
    }
  }, [error]);

  const missing = [];
  if (!isValidRequiredEmail(formData.email)) missing.push('אימייל תקין');
  if (!isValidRequiredPhone(formData.phone_number)) missing.push('מספר טלפון תקין');
  if (!formData.password) missing.push('סיסמה');
  if (!formData.password2) missing.push('אימות סיסמה');
  if (!acceptedLegal) missing.push('אישור התקנון ומדיניות הפרטיות');

  const handleChange = (e) => {
    const { name, type, checked, value } = e.target;
    if (error) setError('');
    if (fieldErrors[name]) {
      setFieldErrors((prev) => {
        const next = { ...prev };
        delete next[name];
        return next;
      });
    }
    setFormData({
      ...formData,
      [name]: type === 'checkbox' ? checked : value,
    });
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    setFieldErrors({});

    const nextFieldErrors = {};
    const emailErr = validateRequiredEmail(formData.email);
    if (emailErr) nextFieldErrors.email = emailErr;
    const phoneErr = validateRequiredPhone(formData.phone_number);
    if (phoneErr) nextFieldErrors.phone_number = phoneErr;
    if (formData.password && formData.password.length < MIN_PASSWORD_LENGTH) {
      nextFieldErrors.password = `הסיסמה חייבת להכיל לפחות ${MIN_PASSWORD_LENGTH} תווים`;
    }
    if (formData.password !== formData.password2) {
      nextFieldErrors.password2 = 'הסיסמאות אינן תואמות';
    }
    if (!acceptedLegal) {
      nextFieldErrors.accepted_legal = 'יש לאשר את התקנון ומדיניות הפרטיות כדי להמשיך';
    }
    if (Object.keys(nextFieldErrors).length) {
      setFieldErrors(nextFieldErrors);
      const firstMsg = nextFieldErrors.phone_number || nextFieldErrors.email || nextFieldErrors.password || nextFieldErrors.password2;
      if (firstMsg) setError(firstMsg);
      return;
    }

    setLoading(true);
    const registerData = {
      username: formData.email,
      email: formData.email,
      first_name: formData.first_name,
      last_name: formData.last_name,
      phone_number: formData.phone_number.trim(),
      password: formData.password,
      password2: formData.password2,
      role: 'buyer',
      agreed_to_marketing: Boolean(formData.agreed_to_marketing),
    };
    const result = await register(registerData);
    setLoading(false);

    if (result.success) {
      toastSuccess('נרשמת בהצלחה — ברוך הבא!', { duration: 12_000 });
      if (typeof onSuccess === 'function') {
        onSuccess();
        return;
      }
      navigate('/');
    } else {
      const msg = apiErrorMessageHe(result.error, 'ההרשמה נכשלה. אנא נסה שוב.');
      setError(msg);
      toastError(msg);
    }
  };

  const loginFooter = typeof onRequestLogin === 'function' ? (
    <p className="auth-footer">
      כבר יש לך חשבון?{' '}
      <button type="button" className="auth-text-link" onClick={onRequestLogin}>
        התחבר כאן
      </button>
    </p>
  ) : (
    <p className="auth-footer">
      כבר יש לך חשבון? <Link to="/login">התחבר כאן</Link>
    </p>
  );

  return (
    <>
      {error && (
        <div className="error-message" role="alert" ref={errorRef}>
          {error}
        </div>
      )}
      <form onSubmit={handleSubmit} noValidate>
        <div className="form-group">
          <label htmlFor={fieldId('first_name')}>שם פרטי <span className="form-optional">(אופציונלי)</span></label>
          <input
            type="text"
            id={fieldId('first_name')}
            name="first_name"
            {...a11yProps('first_name')}
            value={formData.first_name}
            onChange={handleChange}
            placeholder="הזן שם פרטי"
            dir="rtl"
            autoComplete="given-name"
          />
          {fieldErrors.first_name ? <span className="field-error-text" id={errorId('first_name')}>{fieldErrors.first_name}</span> : null}
        </div>
        <div className="form-group">
          <label htmlFor={fieldId('last_name')}>שם משפחה <span className="form-optional">(אופציונלי)</span></label>
          <input
            type="text"
            id={fieldId('last_name')}
            name="last_name"
            {...a11yProps('last_name')}
            value={formData.last_name}
            onChange={handleChange}
            placeholder="הזן שם משפחה"
            dir="rtl"
            autoComplete="family-name"
          />
          {fieldErrors.last_name ? <span className="field-error-text" id={errorId('last_name')}>{fieldErrors.last_name}</span> : null}
        </div>
        <div className="form-group">
          <label htmlFor={fieldId('email')}>אימייל *</label>
          <input
            type="email"
            id={fieldId('email')}
            name="email"
            {...a11yProps('email')}
            value={formData.email}
            onChange={handleChange}
            required
            placeholder="your.email@example.com"
            inputMode="email"
            autoComplete="email"
            autoCapitalize="none"
            autoCorrect="off"
            spellCheck="false"
          />
          {fieldErrors.email ? <span className="field-error-text" id={errorId('email')}>{fieldErrors.email}</span> : null}
        </div>
        <div className="form-group">
          <label htmlFor={fieldId('phone_number')}>מספר טלפון *</label>
          <input
            type="tel"
            id={fieldId('phone_number')}
            name="phone_number"
            {...a11yProps('phone_number')}
            value={formData.phone_number}
            onChange={handleChange}
            required
            placeholder="050-1234567"
            inputMode="tel"
            autoComplete="tel"
            dir="ltr"
          />
          {fieldErrors.phone_number ? <span className="field-error-text" id={errorId('phone_number')}>{fieldErrors.phone_number}</span> : null}
        </div>
        <div className="form-group">
          <label htmlFor={fieldId('password')}>סיסמה</label>
          <div className="password-field">
            <input
              type={showPassword ? 'text' : 'password'}
              id={fieldId('password')}
              name="password"
              {...a11yProps('password', `${fieldId('password')}-hint`)}
              value={formData.password}
              onChange={handleChange}
              required
              placeholder="הזן סיסמה"
              autoComplete="new-password"
              autoCapitalize="none"
            />
            <button
              type="button"
              className="password-field__toggle"
              onClick={() => setShowPassword((v) => !v)}
              aria-label={showPassword ? 'הסתר סיסמה' : 'הצג סיסמה'}
              aria-pressed={showPassword}
            >
              {showPassword ? 'הסתר' : 'הצג'}
            </button>
          </div>
          <span className="form-hint" id={`${fieldId('password')}-hint`}>לפחות {MIN_PASSWORD_LENGTH} תווים, לא רק ספרות</span>
          {fieldErrors.password ? <span className="field-error-text" id={errorId('password')}>{fieldErrors.password}</span> : null}
        </div>
        <div className="form-group">
          <label htmlFor={fieldId('password2')}>אימות סיסמה</label>
          <div className="password-field">
            <input
              type={showPassword ? 'text' : 'password'}
              id={fieldId('password2')}
              name="password2"
              {...a11yProps('password2')}
              value={formData.password2}
              onChange={handleChange}
              required
              placeholder="הזן סיסמה שוב"
              autoComplete="new-password"
              autoCapitalize="none"
            />
            <button
              type="button"
              className="password-field__toggle"
              onClick={() => setShowPassword((v) => !v)}
              aria-label={showPassword ? 'הסתר סיסמה' : 'הצג סיסמה'}
              aria-pressed={showPassword}
            >
              {showPassword ? 'הסתר' : 'הצג'}
            </button>
          </div>
          {fieldErrors.password2 ? <span className="field-error-text" id={errorId('password2')}>{fieldErrors.password2}</span> : null}
        </div>
        <div className="register-legal-consent" dir="rtl">
          <label className="register-legal-consent__label" htmlFor={fieldId('accepted_legal')}>
            <input
              id={fieldId('accepted_legal')}
              name="accepted_legal"
              {...a11yProps('accepted_legal')}
              type="checkbox"
              className="register-legal-consent__checkbox"
              checked={acceptedLegal}
              onChange={(e) => {
                setAcceptedLegal(e.target.checked);
                if (e.target.checked) {
                  setFieldErrors((prev) => {
                    if (!prev.accepted_legal) return prev;
                    const next = { ...prev };
                    delete next.accepted_legal;
                    return next;
                  });
                }
              }}
              required
            />
            <span>
              קראתי ואני מסכים/ה ל
              <a href="/terms" target="_blank" rel="noopener noreferrer">תקנון ותנאי השימוש</a>
              {' '}ול
              <a href="/privacy" target="_blank" rel="noopener noreferrer">מדיניות הפרטיות</a>.
            </span>
          </label>
          {fieldErrors.accepted_legal ? (
            <span className="field-error-text" id={errorId('accepted_legal')}>{fieldErrors.accepted_legal}</span>
          ) : null}
        </div>
        <MarketingConsentCheckbox
          id={fieldId('agreed_to_marketing')}
          checked={Boolean(formData.agreed_to_marketing)}
          onChange={(next) => setFormData((prev) => ({ ...prev, agreed_to_marketing: next }))}
        />
        <PrivacyNoticeSnippet />
        <button
          type="submit"
          disabled={
            loading ||
            !isValidRequiredEmail(formData.email) ||
            !isValidRequiredPhone(formData.phone_number) ||
            !formData.password ||
            !formData.password2 ||
            !acceptedLegal
          }
          className="auth-button"
          aria-describedby={missing.length > 0 ? fieldId('submit-hint') : undefined}
        >
          {loading ? 'נרשם...' : 'הרשמה'}
        </button>
        {!loading && missing.length > 0 ? (
          <p className="form-hint form-hint--submit" id={fieldId('submit-hint')}>
            כדי להמשיך חסר: {missing.join(', ')}.
          </p>
        ) : null}
      </form>
      {loginFooter}
    </>
  );
}
