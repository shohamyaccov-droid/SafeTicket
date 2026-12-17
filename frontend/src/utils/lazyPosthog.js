let initStarted = false;

/** Download + init posthog-js after idle; same init options as the old PostHogProvider. */
export function loadPostHogOnIdle(token, options) {
  if (typeof window === 'undefined' || !token || initStarted) return () => {};
  let cancelled = false;
  const run = () => {
    if (cancelled || initStarted) return;
    initStarted = true;
    import('posthog-js')
      .then((mod) => {
        const posthog = mod.default || mod.posthog;
        posthog.init(token, options);
      })
      .catch(() => {
        initStarted = false;
      });
  };
  if (typeof window.requestIdleCallback === 'function') {
    const id = window.requestIdleCallback(run, { timeout: 4000 });
    return () => {
      cancelled = true;
      window.cancelIdleCallback(id);
    };
  }
  const t = window.setTimeout(run, 2000);
  return () => {
    cancelled = true;
    window.clearTimeout(t);
  };
}

export const CHUNK_RELOAD_KEY = 'tt_chunk_reload';
export const CHUNK_RELOAD_WINDOW_MS = 60000;

/** After a deploy, stale tabs miss hashed chunks: reload once per minute. */
export function installChunkReloadGuard(target = window) {
  const handler = (event) => {
    let last = 0;
    try {
      last = Number(sessionStorage.getItem(CHUNK_RELOAD_KEY)) || 0;
    } catch {
      /* ignore */
    }
    const now = Date.now();
    if (now - last < CHUNK_RELOAD_WINDOW_MS) return;
    try {
      sessionStorage.setItem(CHUNK_RELOAD_KEY, String(now));
    } catch {
      /* ignore */
    }
    event.preventDefault();
    target.location.reload();
  };
  target.addEventListener('vite:preloadError', handler);
  return () => target.removeEventListener('vite:preloadError', handler);
}
