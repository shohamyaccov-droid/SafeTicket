import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { openCookieSettings, readCookieConsent, writeCookieConsent } from '../utils/cookieConsent';
import './CookieBanner.css';

export default function CookieBanner() {
  const [open, setOpen] = useState(() => !readCookieConsent());
  const bannerRef = useRef(null);

  useEffect(() => {
    const root = document.documentElement;
    if (!open) {
      root.style.removeProperty('--tt-cookie-offset');
      return undefined;
    }
    const el = bannerRef.current;
    if (!el) return undefined;
    const apply = () => {
      root.style.setProperty('--tt-cookie-offset', `${el.offsetHeight + 24}px`);
    };
    apply();
    const observer = new ResizeObserver(apply);
    observer.observe(el);
    return () => {
      observer.disconnect();
      root.style.removeProperty('--tt-cookie-offset');
    };
  }, [open]);

  useEffect(() => {
    const onOpen = () => setOpen(true);
    window.addEventListener('tradetix-open-cookie-settings', onOpen);
    return () => window.removeEventListener('tradetix-open-cookie-settings', onOpen);
  }, []);

  if (!open) return null;

  const choose = (value) => {
    writeCookieConsent(value);
    setOpen(false);
  };

  return (
    <div ref={bannerRef} className="cookie-banner" dir="rtl" role="dialog" aria-label="הגדרות עוגיות">
      <p>
        אנו משתמשים בעוגיות חיוניות להפעלת האתר ובעוגיות מדידה ושיווק (Google, Meta, PostHog) לשיפור
        השירות והתאמת מודעות. המשך הגלישה מהווה הסכמה, וניתן להשבית עוגיות לא-חיוניות בכל עת.{' '}
        <Link to="/privacy#cookies">מדיניות העוגיות</Link>
      </p>
      <div className="cookie-banner__actions">
        <button type="button" className="cookie-banner__primary" onClick={() => choose('accepted')}>
          הבנתי / אישור
        </button>
        <button type="button" className="cookie-banner__secondary" onClick={() => choose('essential_only')}>
          חיוניות בלבד
        </button>
      </div>
    </div>
  );
}

export { openCookieSettings };
