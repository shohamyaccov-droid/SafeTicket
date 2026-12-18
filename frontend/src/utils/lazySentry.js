/**
 * Sentry browser error alerts, loaded after first paint so the main bundle stays small.
 * Errors only: no session replay, no tracing, no cookies, no PII (URLs lose their query string).
 * Off unless VITE_SENTRY_DSN is set at build time.
 */
let sentryPromise = null;

export function scrubBrowserEvent(event) {
  if (event?.request) {
    delete event.request.cookies;
    delete event.request.data;
    delete event.request.query_string;
    if (typeof event.request.url === 'string') event.request.url = event.request.url.split('?')[0].split('#')[0];
    if (event.request.headers) {
      delete event.request.headers.Cookie;
      delete event.request.headers.Authorization;
    }
  }
  if (event?.user) event.user = event.user.id ? { id: event.user.id } : {};
  return event;
}

export function initSentryOnIdle(dsn = import.meta.env.VITE_SENTRY_DSN, env = import.meta.env) {
  if (!dsn || typeof window === 'undefined' || sentryPromise) return sentryPromise;
  sentryPromise = new Promise((resolve) => {
    const start = () => {
      import('./sentryClient')
        .then((Sentry) => {
          Sentry.init({
            dsn,
            environment: env.MODE === 'production' ? 'production' : env.MODE,
            release: env.VITE_BUILD_ID || undefined,
            sendDefaultPii: false,
            tracesSampleRate: 0,
            integrations: [],
            beforeSend: scrubBrowserEvent,
            // Browser-extension / third-party script noise.
            denyUrls: [/extensions\//i, /^chrome:\/\//i, /^moz-extension:\/\//i, /googletagmanager\.com/i, /connect\.facebook\.net/i],
            ignoreErrors: ['ResizeObserver loop limit exceeded', 'ResizeObserver loop completed with undelivered notifications'],
          });
          resolve(Sentry);
        })
        .catch(() => resolve(null));
    };
    if ('requestIdleCallback' in window) window.requestIdleCallback(start, { timeout: 4000 });
    else window.setTimeout(start, 2000);
  });
  return sentryPromise;
}

/** Report an error caught by React (ErrorBoundary); queued until the SDK has loaded. */
export function reportError(error, context) {
  if (!sentryPromise) return;
  sentryPromise.then((Sentry) => {
    if (Sentry) Sentry.captureException(error, context);
  });
}
