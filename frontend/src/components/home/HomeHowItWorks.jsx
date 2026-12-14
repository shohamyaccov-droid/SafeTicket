/* eslint-disable react/prop-types */
import {
  eventPlaceLine,
  eventStartingPrice,
  eventTicketDateLine,
} from './homeLuxUtils';
import { DISPUTE_WINDOW_HOURS } from '../../config/legalConfig';

export const HOW_STEPS = [
  { n: '01', t: 'בוחרים כרטיס', d: 'רואים אזור, שורה ומחיר סופי כולל עמלת שירות, עוד לפני התשלום.' },
  { n: '02', t: 'משלמים. הכסף נשמר אצלנו', d: 'התשלום מאובטח, והכסף לא עובר למוכר בשלב הזה.' },
  { n: '03', t: 'הכרטיס אצלכם', d: 'אחרי שהתשלום אושר, הכרטיס מגיע לאזור האישי, מוכן לסריקה בכניסה.' },
  { n: '04', t: 'אחרי האירוע, המוכר מקבל', d: `הכסף משתחרר למוכר רק אחרי שהאירוע עבר. הכרטיס לא עבד? פונים אלינו עד ${DISPUTE_WINDOW_HOURS} שעות מסיום האירוע, לפני שהכסף משתחרר.` },
];

/** Deterministic QR-looking pattern (illustration only, not a real code). */
const QR_CELLS = (() => {
  const out = [];
  for (let k = 0; k < 21 * 21; k += 1) {
    const x = k % 21;
    const y = Math.floor(k / 21);
    const finder = (x < 7 && y < 7) || (x > 13 && y < 7) || (x < 7 && y > 13);
    const on = finder
      ? x % 20 === 0 || y % 20 === 0 || x === 6 || y === 6 || x === 14 || y === 14 ||
        (x % 14 >= 2 && x % 14 <= 4 && y % 14 >= 2 && y % 14 <= 4)
      : (x * 7 + y * 13 + x * y) % 3 === 0;
    if (on) out.push([x, y]);
  }
  return out;
})();

function SceneTicket({ event }) {
  const dateLine = event ? eventTicketDateLine(event.date) : '';
  const title = event ? String(event.name || '').trim() : '';
  const place = event ? eventPlaceLine(event) : '';
  const price = event ? eventStartingPrice(event) : null;
  return (
    <div className="hl-tk hl-scene__tk">
      <div className="hl-tk__top">
        <small>{dateLine || 'תאריך ושעה'}</small>
        <b>{title || 'האירוע שלכם'}</b>
        <span className="hl-tk__place">{place || 'אזור · שורה · מקום'}</span>
      </div>
      <div className="hl-tk__perf" />
      <div className="hl-scene__qr">
        <svg viewBox="0 0 21 21" fill="currentColor">
          {QR_CELLS.map(([x, y]) => (
            <rect key={`${x}-${y}`} x={x} y={y} width="1" height="1" />
          ))}
        </svg>
      </div>
      <div className="hl-tk__bot">
        {price ? <b>{price.text}</b> : <b className="hl-tk__cta">מחיר סופי</b>}
        <span>כולל עמלה</span>
      </div>
    </div>
  );
}

/** Pinned story: one ticket travels through four steps, keyed to scroll progress (--p). */
export default function HomeHowItWorks({ event }) {
  return (
    <section
      id="how"
      className="hl-how"
      data-scroll="pin"
      data-step="0"
      aria-labelledby="hl-how-title"
    >
      <div className="hl-stage hl-stage--how" data-stage>
        <div className="hl-how__grid">
          <div className="hl-how__copy">
            <h2 className="hl-how__k" id="hl-how-title">
              איך זה עובד
            </h2>
            <ol className="hl-how__lines">
              {HOW_STEPS.map((s, i) => (
                <li className="hl-how__line" style={{ '--n': i }} key={s.n}>
                  <span className="hl-how__n">{s.n}</span>
                  <h3>{s.t}</h3>
                  <p>{s.d}</p>
                </li>
              ))}
            </ol>
            <div className="hl-how__bar" aria-hidden="true">
              {HOW_STEPS.map((s, i) => (
                <i key={s.n} style={{ '--a': i / 4 }} />
              ))}
            </div>
          </div>
          <div className="hl-scene" aria-hidden="true">
            <div className="hl-phone" />
            <div className="hl-vault">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none">
                <rect x="5" y="10.5" width="14" height="9.5" rx="1.5" stroke="currentColor" strokeWidth="1.6" />
                <path d="M8.5 10.5V8a3.5 3.5 0 0 1 7 0v2.5" stroke="currentColor" strokeWidth="1.6" />
              </svg>
              הכסף שמור ב-<b>TradeTix</b>
            </div>
            <SceneTicket event={event} />
            <div className="hl-coin">₪</div>
            <div className="hl-stamp">נסרק ✓</div>
            <div className="hl-seller">
              <span>
                <svg width="26" height="26" viewBox="0 0 24 24" fill="none">
                  <circle cx="12" cy="8.5" r="3.6" stroke="currentColor" strokeWidth="1.5" />
                  <path d="M5 20c.8-3.6 3.6-5.4 7-5.4s6.2 1.8 7 5.4" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
                </svg>
              </span>
              המוכר
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
