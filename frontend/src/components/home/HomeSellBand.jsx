import { Link } from 'react-router-dom';
import { prefetchSellPage } from '../../utils/routePrefetch';
import marble1000 from '../../assets/hero/marble-ticket-1000.webp';
import marble1920 from '../../assets/hero/marble-ticket-1920.webp';

/** Closing sell band. `data-scroll="flow"` gives CSS `--p` for a gentle parallax on the photo. */
export default function HomeSellBand() {
  return (
    <section id="sell" className="hl-sell" data-scroll="flow" aria-labelledby="hl-sell-title">
      <div className="hl-sell__bg" aria-hidden="true">
        <img
          className="hl-sell__img"
          src={marble1920}
          srcSet={`${marble1000} 1000w, ${marble1920} 1920w`}
          sizes="100vw"
          width="1920"
          height="1080"
          alt=""
          loading="lazy"
          decoding="async"
        />
      </div>
      <div className="hl-sell__shade" aria-hidden="true" />
      <div className="hl-sell__in">
        <div>
          <h2 className="hl-sell__h" id="hl-sell-title">
            יש לכם כרטיס <em>שלא תשתמשו בו?</em>
          </h2>
          <p className="hl-sell__p">
            מעלים בכמה דקות וקובעים מחיר, עד המחיר ששילמתם. הכסף מגיע אליכם אחרי האירוע.
          </p>
          <Link
            to="/sell/new"
            className="hl-sell__cta"
            onMouseEnter={prefetchSellPage}
            onFocus={prefetchSellPage}
            onTouchStart={prefetchSellPage}
          >
            מכירת כרטיס
            <span aria-hidden="true">←</span>
          </Link>
        </div>
      </div>
    </section>
  );
}
