import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import PageSeo from '../components/PageSeo';
import './NotFoundPage.css';

const NotFoundPage = () => {
  const navigate = useNavigate();
  const [query, setQuery] = useState('');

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
        <Link to="/" className="not-found-home-link">
          חזרה לעמוד הבית
        </Link>
      </section>
    </div>
  );
};

export default NotFoundPage;
