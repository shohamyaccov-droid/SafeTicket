import { Link } from 'react-router-dom';
import { prefetchSellPage } from '../../utils/routePrefetch';

export default function HomeClose() {
  return (
    <section className="hl-close" aria-labelledby="hl-close-title">
      <h2 id="hl-close-title">
        יש לכם כרטיס <em>שלא תשתמשו בו?</em>
      </h2>
      <p className="hl-close__lead">
        מעלים בכמה דקות וקובעים מחיר, עד המחיר ששילמתם. כבר יש אנשים שמחכים לכרטיסים.
      </p>
      <Link
        to="/sell/new"
        className="hl-btn hl-btn--dark hl-btn--lg"
        onMouseEnter={prefetchSellPage}
        onFocus={prefetchSellPage}
        onTouchStart={prefetchSellPage}
      >
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <path d="M12 5v14M5 12h14" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
        </svg>
        מכירת כרטיס
      </Link>
      <p className="hl-close__fine">
        TradeTix היא זירת סחר עצמאית לכרטיסים מיד שנייה ואינה הקופה הראשית של האירועים. אתר שומר שבת.
      </p>
    </section>
  );
}
