import { useEffect, useState } from 'react';

/**
 * True while the user is scrolling down; flips back on scroll-up, near the top, or after an idle pause.
 * Used by floating corner widgets so they never sit on top of content (and CTAs) the user is reading.
 */
export function useScrollAway({ idleMs = 1400 } = {}) {
  const [away, setAway] = useState(false);

  useEffect(() => {
    let lastY = window.scrollY || 0;
    let ticking = false;
    let idleTimer = 0;

    const reveal = () => setAway(false);

    const onScroll = () => {
      if (ticking) return;
      ticking = true;
      window.requestAnimationFrame(() => {
        const y = window.scrollY || 0;
        const dy = y - lastY;
        if (y < 32) {
          setAway(false);
        } else if (dy > 10) {
          setAway(true);
        } else if (dy < -10) {
          setAway(false);
        }
        lastY = y;
        ticking = false;
        window.clearTimeout(idleTimer);
        idleTimer = window.setTimeout(reveal, idleMs);
      });
    };

    window.addEventListener('scroll', onScroll, { passive: true });
    return () => {
      window.removeEventListener('scroll', onScroll);
      window.clearTimeout(idleTimer);
    };
  }, [idleMs]);

  return away;
}

export default useScrollAway;
