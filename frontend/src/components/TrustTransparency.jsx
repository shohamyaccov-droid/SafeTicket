import { useEffect, useState } from 'react';
import { siteAPI } from '../services/api';
import { buildTrustCards } from '../utils/trustTransparencyCards';
import './TrustTransparency.css';

/** @param {{ metricsOnly?: boolean }} props metricsOnly: show only real measured numbers (no static commitment cards) and hide when there are none. */
// eslint-disable-next-line react/prop-types
export default function TrustTransparency({ metricsOnly = false }) {
  const [stats, setStats] = useState(null);

  useEffect(() => {
    let active = true;
    siteAPI
      .getTrustStats()
      .then((res) => {
        if (active) setStats(res?.data || null);
      })
      .catch(() => {
        if (active) setStats(null);
      });
    return () => {
      active = false;
    };
  }, []);

  const allCards = buildTrustCards(stats);
  const cards = metricsOnly ? allCards.filter((card) => card.kind === 'metric') : allCards;
  if (metricsOnly && cards.length === 0) return null;

  return (
    <section
      className="trust-transparency"
      dir="rtl"
      aria-labelledby="trust-transparency-heading"
      data-testid="trust-transparency"
    >
      <h2 id="trust-transparency-heading" className="trust-transparency__title">
        שקיפות ונתוני אמת
      </h2>
      <p className="trust-transparency__lead">
        {metricsOnly
          ? 'נתונים אמיתיים מהמערכת בלבד, בלי הערכות ובלי מספרים מומצאים.'
          : 'מוצגים רק נתונים מהמערכת. בלי מדגם מספיק נשארות ההתחייבויות — בלי אפסים ובלי מספרים מומצאים.'}
      </p>
      <ul className="trust-transparency__grid">
        {cards.map((card) => (
          <li key={card.id} data-kind={card.kind} data-metric={card.id}>
            {card.href ? (
              <a className="trust-transparency__card" href={card.href}>
                <p className="trust-transparency__value">{card.value}</p>
                <p className="trust-transparency__label">{card.label}</p>
                {card.detail ? <p className="trust-transparency__detail">{card.detail}</p> : null}
              </a>
            ) : (
              <div className="trust-transparency__card">
                <p className="trust-transparency__value">{card.value}</p>
                <p className="trust-transparency__label">{card.label}</p>
                {card.detail ? <p className="trust-transparency__detail">{card.detail}</p> : null}
              </div>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
