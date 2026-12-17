import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import PageSeo from '../components/PageSeo';
import { artistAPI } from '../services/api';
import './NotFoundPage.css';

const NotFoundPage = () => {
  const navigate = useNavigate();
  const [query, setQuery] = useState('');
  const [popularArtists, setPopularArtists] = useState([]);

  useEffect(() => {
    const controller = new AbortController();
    let cancelled = false;
    (async () => {
      try {
        const res = await artistAPI.getArtists({ signal: controller.signal, params: { recommended: '1' } });
        const payload = res?.data;
        const list = Array.isArray(payload) ? payload : Array.isArray(payload?.results) ? payload.results : [];
        const chips = list
          .filter((a) => a && a.name && (a.slug || a.id))
          .slice(0, 3);
        if (!cancelled) setPopularArtists(chips);
      } catch {
        if (!cancelled) setPopularArtists([]);
      }
    })();
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, []);

  const submit = (e) => {
    e.preventDefault();
    const q = query.trim();
    navigate(q ? `/?q=${encodeURIComponent(q)}` : '/');
  };

  return (
    <div className="not-found-page">
      <PageSeo
        title="העמוד לא נמצא | TradeTix"
        description="העמוד שחיפשתם אינו קיים. חזרו לדף הבית של TradeTix לחיפוש כרטיסים."
        path="/"
        robots="noindex, follow"
      />
      <section className="not-found-inner">
        <p className="not-found-code" aria-hidden="true">404</p>
        <h1 className="not-found-title">העמוד לא נמצא</h1>
        <p className="not-found-text">
          נראה שהקישור שביקשת אינו קיים או שהעמוד הועבר. אפשר לחפש הופעה או אמן, או לחזור לדף הבית.
        </p>
        <form className="not-found-search" onSubmit={submit} role="search">
          <input
            type="search"
            className="not-found-search-input"
            placeholder="חיפוש אמן, אירוע, עיר..."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            dir="rtl"
            autoComplete="off"
            aria-label="חיפוש אירועים"
          />
          <button type="submit" className="not-found-search-submit">
            חפש
          </button>
        </form>
        {popularArtists.length > 0 ? (
          <nav className="not-found-chips" aria-label="אמנים פופולריים">
            <span className="not-found-chips__label">אמנים פופולריים:</span>
            {popularArtists.map((a) => (
              <Link key={a.id ?? a.slug} to={`/artist/${encodeURIComponent(a.slug || a.id)}`} className="not-found-chip">
                {a.name}
              </Link>
            ))}
          </nav>
        ) : null}
        <Link to="/" className="not-found-home-link">
          חזרה לעמוד הבית
        </Link>
      </section>
    </div>
  );
};

export default NotFoundPage;
