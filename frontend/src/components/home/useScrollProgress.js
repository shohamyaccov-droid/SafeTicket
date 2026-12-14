import { useEffect } from 'react';

/**
 * One passive scroll listener + requestAnimationFrame. Writes `--p` (0..1) as an inline
 * custom property on every `[data-scroll]` element inside `rootRef`; CSS does the rest.
 *
 * data-scroll="pin"  : section taller than its sticky stage; p = progress through the pin.
 * data-scroll="flow" : p = 0 when the section enters the viewport, 1 when it leaves.
 *
 * Pinned sections also get `data-torn` / `data-step` flags, updated only when they change,
 * so React never re-renders while scrolling.
 *
 * Under prefers-reduced-motion nothing is attached: CSS renders the static composition.
 */
export function useScrollProgress(rootRef, enabled = true) {
  useEffect(() => {
    const root = rootRef.current;
    if (!enabled || !root || typeof window === 'undefined') return undefined;
    if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return undefined;

    const items = Array.from(root.querySelectorAll('[data-scroll]'));
    if (!items.length) return undefined;

    const geo = new Map();
    const measure = () => {
      for (const el of items) {
        const stage = el.querySelector('[data-stage]');
        const top = stage ? parseFloat(getComputedStyle(stage).top) || 0 : 0;
        geo.set(el, { stageH: stage ? stage.offsetHeight : 0, top });
      }
    };

    let raf = 0;
    const last = new Map();
    const tick = () => {
      raf = 0;
      const vh = window.innerHeight || 1;
      for (const el of items) {
        const r = el.getBoundingClientRect();
        if (r.bottom < -vh || r.top > vh * 2) continue; // far away: skip work
        const mode = el.getAttribute('data-scroll');
        let p;
        if (mode === 'flow') {
          p = (vh - r.top) / (r.height + vh);
        } else {
          const g = geo.get(el) || { stageH: vh, top: 0 };
          const travel = r.height - g.stageH;
          p = travel > 0 ? (g.top - r.top) / travel : 0;
        }
        p = Math.max(0, Math.min(1, p));
        const v = p.toFixed(4);
        if (last.get(el) !== v) {
          last.set(el, v);
          el.style.setProperty('--p', v);
          if (mode === 'pin') {
            const torn = p > 0.72 ? '1' : '0';
            if (el.dataset.torn !== undefined && el.dataset.torn !== torn) el.dataset.torn = torn;
            const step = String(Math.min(3, Math.floor(p * 4)));
            if (el.dataset.step !== undefined && el.dataset.step !== step) el.dataset.step = step;
          }
        }
      }
    };
    const schedule = () => {
      if (!raf) raf = window.requestAnimationFrame(tick);
    };
    const onResize = () => {
      measure();
      last.clear();
      schedule();
    };

    measure();
    tick();
    window.addEventListener('scroll', schedule, { passive: true });
    window.addEventListener('resize', onResize);
    window.addEventListener('orientationchange', onResize);
    return () => {
      window.removeEventListener('scroll', schedule);
      window.removeEventListener('resize', onResize);
      window.removeEventListener('orientationchange', onResize);
      if (raf) window.cancelAnimationFrame(raf);
    };
  }, [rootRef, enabled]);
}
