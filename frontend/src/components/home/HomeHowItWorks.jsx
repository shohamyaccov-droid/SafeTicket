/* eslint-disable react/prop-types */
import { useEffect, useRef, useState } from 'react';
import { DISPUTE_WINDOW_HOURS } from '../../config/legalConfig';

const IconSearch = () => (
  <svg viewBox="0 0 24 24" aria-hidden="true">
    <circle cx="11" cy="11" r="6.5" />
    <path d="m20 20-4-4" />
  </svg>
);
const IconTicket = () => (
  <svg viewBox="0 0 24 24" aria-hidden="true">
    <rect x="3" y="6" width="18" height="12" rx="1" />
    <path d="M15 6v12" strokeDasharray="2 2" />
  </svg>
);
const IconCheck = () => (
  <svg viewBox="0 0 24 24" aria-hidden="true">
    <path d="M4 12.5 9.5 18 20 6.5" />
  </svg>
);
const IconUpload = () => (
  <svg viewBox="0 0 24 24" aria-hidden="true">
    <path d="M12 16V4M7 9l5-5 5 5" />
    <path d="M4 16v4h16v-4" />
  </svg>
);
const IconShekel = () => <b className="sh">₪</b>;

export const BUY_STEPS = [
  { n: '01', Icon: IconSearch, t: 'בוחרים כרטיס', d: 'מחפשים אירוע ורואים את המחיר הסופי, כולל העמלה, עוד לפני התשלום.' },
  { n: '02', seal: true, t: 'משלמים. הכסף נשמר אצלנו', d: 'התשלום לא עובר למוכר. הוא נשמר אצלנו בצד, כמו במעטפה חתומה.' },
  { n: '03', Icon: IconTicket, t: 'הכרטיס אצלכם', d: 'אחרי אישור התשלום, הכרטיס מחכה באזור האישי ובמייל.' },
  {
    n: '04',
    Icon: IconCheck,
    t: 'אחרי האירוע, המוכר מקבל',
    d: `הכרטיס לא עבד? פונים אלינו עד ${DISPUTE_WINDOW_HOURS} שעות מסיום האירוע, לפני שהכסף משתחרר.`,
  },
];

export const SELL_STEPS = [
  { n: '01', Icon: IconUpload, t: 'מעלים את הכרטיס', d: 'בוחרים אירוע ומעלים את קובץ הכרטיס. לוקח כמה דקות.' },
  { n: '02', Icon: IconShekel, t: 'קובעים מחיר', d: 'עד המחיר ששילמתם. בלי עמלה למוכר.' },
  { n: '03', seal: true, t: 'מישהו קונה', d: 'הכסף של הקונה נשמר אצלנו, והכרטיס עובר אליו.' },
  { n: '04', Icon: IconCheck, t: 'הכסף אצלכם', d: 'אחרי שהאירוע עבר בלי תקלה, הכסף משתחרר אליכם.' },
];

const TABS = [
  { id: 'buy', label: 'אני קונה', steps: BUY_STEPS },
  { id: 'sell', label: 'אני מוכר', steps: SELL_STEPS },
];

const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));

function Steps({ steps }) {
  return (
    <ol className="hl-how__steps">
      {steps.map(({ n, Icon, seal, t, d }) => (
        <li key={n}>
          <span className="hl-how__num" aria-hidden="true">
            {n}
          </span>
          <span className={`hl-how__ico${seal ? ' is-seal' : ''}`} aria-hidden="true">
            {seal ? <b>T</b> : <Icon />}
          </span>
          <h3>{t}</h3>
          <p>{d}</p>
        </li>
      ))}
    </ol>
  );
}

/**
 * "How it works" diagram. Scroll progress `--h` (0..1) draws the connecting line and the money rail
 * and lights the steps. It is written straight to the DOM from one passive scroll listener (rAF), so
 * React never re-renders while scrolling. With reduced motion everything is visible and static.
 */
export default function HomeHowItWorks() {
  const [tab, setTab] = useState('buy');
  const sectionRef = useRef(null);
  const tabRefs = useRef({});

  useEffect(() => {
    const el = sectionRef.current;
    if (!el || typeof window === 'undefined') return undefined;
    const reduceMq = window.matchMedia?.('(prefers-reduced-motion: reduce)');
    const isStatic = () =>
      Boolean(reduceMq?.matches) || document.documentElement.classList.contains('a11y-no-animations');

    let raf = 0;
    const frame = () => {
      raf = 0;
      let h = 1;
      if (!isStatic()) {
        const r = el.getBoundingClientRect();
        h = clamp((window.innerHeight * 0.85 - r.top) / (r.height * 0.75));
      }
      el.style.setProperty('--h', h.toFixed(4));
      el.querySelectorAll('.hl-how__flow:not([hidden]) .hl-how__steps li').forEach((li, i) => {
        li.classList.toggle('lit', h >= i / 4 - 0.02);
      });
    };
    const schedule = () => {
      if (!raf) raf = window.requestAnimationFrame(frame);
    };
    frame();
    window.addEventListener('scroll', schedule, { passive: true });
    window.addEventListener('resize', schedule);
    return () => {
      window.removeEventListener('scroll', schedule);
      window.removeEventListener('resize', schedule);
      if (raf) window.cancelAnimationFrame(raf);
    };
  }, [tab]);

  const onTabKeyDown = (e) => {
    const i = TABS.findIndex((t) => t.id === tab);
    let next = -1;
    if (e.key === 'ArrowLeft' || e.key === 'ArrowDown') next = (i + 1) % TABS.length;
    else if (e.key === 'ArrowRight' || e.key === 'ArrowUp') next = (i - 1 + TABS.length) % TABS.length;
    else if (e.key === 'Home') next = 0;
    else if (e.key === 'End') next = TABS.length - 1;
    if (next < 0) return;
    e.preventDefault();
    const id = TABS[next].id;
    setTab(id);
    tabRefs.current[id]?.focus();
  };

  return (
    <section id="how" className="hl-how" ref={sectionRef} aria-labelledby="hl-how-title">
      <div className="hl-how__in">
        <div className="hl-how__head">
          <p className="hl-eb">איך זה עובד</p>
          <h2 className="hl-how__h" id="hl-how-title">
            ארבעה צעדים. <em>הכסף חתום עד אחרי האירוע.</em>
          </h2>
          <div className="hl-how__tabs" role="tablist" aria-label="בחירת מסלול" onKeyDown={onTabKeyDown}>
            {TABS.map(({ id, label }) => (
              <button
                key={id}
                type="button"
                role="tab"
                id={`how-tab-${id}`}
                className="hl-how__tab"
                aria-selected={tab === id}
                aria-controls={`how-flow-${id}`}
                tabIndex={tab === id ? 0 : -1}
                ref={(node) => {
                  tabRefs.current[id] = node;
                }}
                onClick={() => setTab(id)}
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        {TABS.map(({ id, steps }) => (
          <div
            key={id}
            className="hl-how__flow"
            id={`how-flow-${id}`}
            role="tabpanel"
            aria-labelledby={`how-tab-${id}`}
            hidden={tab !== id}
          >
            <Steps steps={steps} />
            {id === 'buy' ? (
              <div className="hl-how__money" role="group" aria-label="איפה הכסף נמצא בכל שלב">
                <span className="hl-how__lbl">איפה הכסף?</span>
                <div className="hl-how__rail" aria-hidden="true">
                  <i className="hl-how__fill" />
                  <i className="hl-how__coin" />
                </div>
                <div className="hl-how__pts">
                  <span>אצלכם</span>
                  <span className="hl">חתום אצלנו</span>
                  <span className="hl">חתום אצלנו</span>
                  <span>אצל המוכר</span>
                </div>
              </div>
            ) : null}
          </div>
        ))}
      </div>
    </section>
  );
}
