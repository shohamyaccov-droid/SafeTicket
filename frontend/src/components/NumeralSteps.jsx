import { useState } from 'react';
import { ESCROW_RELEASE_HOURS } from '../config/legalConfig';
import './NumeralSteps.css';

const STEPS = [
  {
    id: 'pick',
    numeral: '01',
    title: 'בחירת כרטיס ומושב',
    body: 'בחירת כרטיס ומושב + תשלום מאובטח',
  },
  {
    id: 'deliver',
    numeral: '02',
    title: 'קבלה דיגיטלית',
    body: 'קבלת הכרטיס דיגיטלית מיד למייל ולאזור האישי',
  },
  {
    id: 'escrow',
    numeral: '03',
    title: 'הגנת נאמנות',
    body: `הגנת נאמנות: הכסף עובר למוכר רק ${ESCROW_RELEASE_HOURS} שעות אחרי תום האירוע`,
  },
];

export default function NumeralSteps() {
  const [active, setActive] = useState(0);
  const step = STEPS[active];

  const onKeyDown = (event) => {
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
    event.preventDefault();
    const dir = event.key === 'ArrowLeft' ? 1 : -1;
    setActive((current) => (current + dir + STEPS.length) % STEPS.length);
  };

  return (
    <section className="numeral-steps" aria-labelledby="numeral-steps-title">
      <h2 id="numeral-steps-title" className="numeral-steps__title">איך זה עובד</h2>
      <div className="numeral-steps__tabs" role="tablist" aria-label="שלבי הקנייה" onKeyDown={onKeyDown}>
        {STEPS.map((item, index) => {
          const selected = index === active;
          return (
            <button
              key={item.id}
              type="button"
              role="tab"
              id={`numeral-tab-${item.id}`}
              aria-label={`${item.numeral} ${item.title}`}
              aria-selected={selected}
              aria-controls={`numeral-panel-${item.id}`}
              tabIndex={selected ? 0 : -1}
              className={`numeral-steps__tab${selected ? ' is-active' : ''}`}
              onClick={() => setActive(index)}
            >
              <span className="numeral-steps__num">{item.numeral}</span>
              <span className="numeral-steps__label">{item.title}</span>
            </button>
          );
        })}
      </div>
      <div className="numeral-steps__track" aria-hidden="true">
        <span style={{ transform: `scaleX(${(active + 1) / STEPS.length})` }} />
      </div>
      <div
        role="tabpanel"
        id={`numeral-panel-${step.id}`}
        aria-labelledby={`numeral-tab-${step.id}`}
        className="numeral-steps__panel"
      >
        <p>{step.body}</p>
      </div>
    </section>
  );
}
