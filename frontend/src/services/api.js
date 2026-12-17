import axios from 'axios';

export const SESSION_EXPIRED_EVENT = 'tradetix:session-expired';

axios.defaults.withCredentials = true;
axios.defaults.xsrfCookieName = 'csrftoken';
axios.defaults.xsrfHeaderName = 'X-CSRFToken';

/** In-memory CSRF for cross-origin: csrftoken cookie is not visible on document.cookie for the API host. */
let csrfTokenFromApi = null;

/**
 * Mobile-first JWT: Authorization Bearer is the primary auth for cross-origin API calls.
 * Access + refresh are persisted in localStorage so iOS Safari survives reloads without cookies.
 */
let bearerAccessToken = null;
let bearerRefreshToken = null;
const LEGACY_ACCESS_KEY = 'safeticket_jwt_access';
/** TradeTix branding — migrated once from safeticket_* keys so users stay logged in. */
const BEARER_ACCESS_KEY = 'tradetix_jwt_access';
const BEARER_REFRESH_KEY = 'tradetix_jwt_refresh';

function _readLs(key) {
  try {
    const v = localStorage.getItem(key);
    return v && v !== '' ? v : null;
  } catch {
    return null;
  }
}

function _writeLs(key, val) {
  try {
    if (val == null || val === '') {
      localStorage.removeItem(key);
    } else {
      localStorage.setItem(key, String(val));
    }
  } catch {
    /* ignore quota / private mode */
  }
}

function hydrateAccessFromStorage() {
  let s = _readLs(BEARER_ACCESS_KEY);
  if (!s) {
    const legacy = _readLs(LEGACY_ACCESS_KEY);
    if (legacy) {
      _writeLs(BEARER_ACCESS_KEY, legacy);
      s = legacy;
    }
  }
  if (!s) {
    try {
      const sessionLegacy =
        sessionStorage.getItem('tradetix_bearer_access') ||
        sessionStorage.getItem('safeticket_bearer_access');
      if (sessionLegacy) {
        _writeLs(BEARER_ACCESS_KEY, sessionLegacy);
        sessionStorage.removeItem('tradetix_bearer_access');
        sessionStorage.removeItem('safeticket_bearer_access');
        s = sessionLegacy;
      }
    } catch {
      /* ignore */
    }
  }
  if (s) {
    bearerAccessToken = s;
  }
}

/**
 * Bearer for API calls: localStorage is source of truth (iOS Safari reload / multi-tab).
 * Memory is synced from LS when present so other code sees the same value.
 */
export function getEffectiveBearerAccess() {
  if (!bearerAccessToken) {
    hydrateAccessFromStorage();
  }
  try {
    const fromLs = localStorage.getItem(BEARER_ACCESS_KEY);
    if (fromLs && fromLs !== '') {
      bearerAccessToken = fromLs;
      return fromLs;
    }
  } catch {
    /* private mode / denied */
  }
  return bearerAccessToken;
}

function hydrateRefreshFromStorage() {
  if (bearerRefreshToken) return;
  let s = _readLs(BEARER_REFRESH_KEY);
  if (!s) {
    try {
      const legacy =
        sessionStorage.getItem('tradetix_bearer_refresh') ||
        sessionStorage.getItem('safeticket_bearer_refresh');
      if (legacy) {
        _writeLs(BEARER_REFRESH_KEY, legacy);
        sessionStorage.removeItem('tradetix_bearer_refresh');
        sessionStorage.removeItem('safeticket_bearer_refresh');
        s = legacy;
      }
    } catch {
      /* ignore */
    }
  }
  if (s) bearerRefreshToken = s;
}

hydrateRefreshFromStorage();
const _storedAccess = _readLs(BEARER_ACCESS_KEY);
if (_storedAccess) {
  bearerAccessToken = _storedAccess;
} else {
  hydrateAccessFromStorage();
}

function getRefreshForBearerFallback() {
  if (bearerRefreshToken) return bearerRefreshToken;
  hydrateRefreshFromStorage();
  return bearerRefreshToken;
}

function currentReturnTo() {
  if (typeof window === 'undefined') return '/';
  const path = `${window.location.pathname || '/'}${window.location.search || ''}${window.location.hash || ''}`;
  return path && path !== '/login' ? path : '/';
}

let refreshInFlight = null;
let lastSessionExpiredNotifyAt = 0;

export function notifySessionExpired() {
  if (typeof window === 'undefined') return;
  const now = Date.now();
  // Concurrent 401→refresh failures used to fan out dozens of toasts on iOS.
  if (now - lastSessionExpiredNotifyAt < 2500) return;
  lastSessionExpiredNotifyAt = now;
  const returnTo = currentReturnTo();
  try {
    sessionStorage.setItem('tradetix_return_to', returnTo);
  } catch {
    /* ignore private mode */
  }
  window.dispatchEvent(
    new CustomEvent(SESSION_EXPIRED_EVENT, {
      detail: { returnTo },
    }),
  );
}

/**
 * Single-flight access-token refresh.
 * ROTATE_REFRESH_TOKENS + BLACKLIST_AFTER_ROTATION: parallel refreshes blacklist
 * each other and clear a healthy session — especially visible on slow mobile networks.
 */
export async function refreshAccessToken() {
  if (!refreshInFlight) {
    refreshInFlight = (async () => {
      const rTok = getRefreshForBearerFallback();
      const refreshRes = await api.post(
        '/users/token/refresh/',
        rTok ? { refresh: rTok } : {},
        { skipAuth: true },
      );
      const access = refreshRes.data?.access;
      if (!access) {
        const err = new Error('refresh_missing_access');
        err.response = refreshRes;
        throw err;
      }
      setBearerFallback(access, refreshRes.data.refresh || rTok || undefined);
      return access;
    })().finally(() => {
      refreshInFlight = null;
    });
  }
  return refreshInFlight;
}

/** @internal vitest helpers */
export function __resetAuthSessionStateForTests() {
  refreshInFlight = null;
  lastSessionExpiredNotifyAt = 0;
}

function isPublicGuestEndpoint(url = '') {
  const path = String(url || '');
  // Authenticated SPA calls must KEEP Bearer JWT. Safari ITP blocks cross-site
  // cookies, so stripping Authorization makes request.user anonymous and checkout
  // returns 403 — which must NOT be treated as "session expired".
  // Guests pass skipAuth:true explicitly (orders/guest, reserve+email, payme+guest_email).
  return (
    path.includes('/users/csrf/') ||
    path.includes('/users/orders/guest/') ||
    path.includes('/users/shabbat/status/') ||
    path.includes('/users/pricing/settings/') ||
    path.includes('/users/promotions/launch/') ||
    path.includes('/users/coupons/validate/')
  );
}

/** Whether the request interceptor should omit Authorization (exported for tests). */
export function shouldStripAuthorization(url = '', skipAuth = false) {
  return Boolean(skipAuth) || isPublicGuestEndpoint(url);
}

export function isTransientNetworkOrGatewayError(error) {
  const status = error?.response?.status;
  const code = error?.code;
  return (
    code === 'ECONNABORTED' ||
    code === 'ERR_NETWORK' ||
    code === 'ERR_CANCELED' ||
    status === 502 ||
    status === 503 ||
    status === 504
  );
}

export function isPaymentVerificationUrl(url = '') {
  return /\/orders\/\d+\/(receipt|status|tickets\/download|cancel-payment)\/?/.test(String(url || ''));
}

/** Timeouts / 504s / PayMe status polls must never purge a valid session. */
export function shouldSkipSessionExpiredLogout(error, originalRequest) {
  if (originalRequest?.skipSessionExpired) return true;
  if (isTransientNetworkOrGatewayError(error)) return true;
  if (isPaymentVerificationUrl(originalRequest?.url)) return true;
  return false;
}

function stripAuthorizationHeader(config) {
  if (!config?.headers) return;
  const h = config.headers;
  if (typeof h.delete === 'function') {
    h.delete('Authorization');
    h.delete('authorization');
    return;
  }
  delete h.Authorization;
  delete h.authorization;
}

/** Production API when VITE_API_URL is missing at build time (never fall back to localhost in prod). */
const PRODUCTION_API_BASE_URL = 'https://safeticket-api.onrender.com/api';

/** Ensure base URL ends with /api (Render often sets host only, which would 404 and look like CORS). */
function normalizeApiBase(url) {
  const raw = url == null ? '' : String(url).trim();
  if (raw === '' || raw === 'undefined' || raw === 'null') {
    if (import.meta.env.PROD) {
      return PRODUCTION_API_BASE_URL;
    }
    return 'http://localhost:8000/api';
  }
  let base = raw.replace(/\/+$/, '');
  if (!base.endsWith('/api')) {
    base = `${base}/api`;
  }
  if (import.meta.env.PROD && /localhost|127\.0\.0\.1/i.test(base)) {
    throw new Error('VITE_API_URL must not point at localhost in production builds');
  }
  return base;
}

export const API_URL = normalizeApiBase(import.meta.env.VITE_API_URL);

/** CSRF for X-CSRFToken: prefer JSON warmup cache (cross-origin); else cookie (same-site dev). */
function getCsrfTokenForRequest() {
  if (csrfTokenFromApi != null && csrfTokenFromApi !== '') {
    return csrfTokenFromApi;
  }
  const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]*)/);
  if (!match) return null;
  try {
    return decodeURIComponent(match[1].trim());
  } catch {
    return match[1].trim();
  }
}

const api = axios.create({
  baseURL: API_URL,
  timeout: 60000,
  headers: {
    'Content-Type': 'application/json',
  },
  withCredentials: true,
});
api.defaults.withCredentials = true;

/** Apply token to axios defaults so every request sends X-CSRFToken (pairs with JSON /csrf warmup). */
function applyCsrfDefaultHeader(token) {
  if (token != null && token !== '') {
    const s = String(token);
    api.defaults.headers.common['X-CSRFToken'] = s;
    axios.defaults.headers.common['X-CSRFToken'] = s;
  }
}

/** Clear cached CSRF (e.g. stale token on mobile / after 403). */
export function resetCsrfTokenCache() {
  csrfTokenFromApi = null;
  delete api.defaults.headers.common['X-CSRFToken'];
  delete axios.defaults.headers.common['X-CSRFToken'];
}

/**
 * CRITICAL (iOS Safari): set axios default Authorization synchronously so the very next
 * request (e.g. getProfile right after login) cannot outrun the interceptor.
 */
export function syncAxiosDefaultAuthHeader() {
  const t = getEffectiveBearerAccess();
  if (t) {
    api.defaults.headers.common.Authorization = `Bearer ${t}`;
  } else {
    delete api.defaults.headers.common.Authorization;
  }
}

export function setBearerFallback(access, refresh) {
  bearerAccessToken = access != null && access !== '' ? String(access) : null;
  _writeLs(BEARER_ACCESS_KEY, bearerAccessToken);
  if (refresh != null && refresh !== '') {
    bearerRefreshToken = String(refresh);
    _writeLs(BEARER_REFRESH_KEY, bearerRefreshToken);
  }
  syncAxiosDefaultAuthHeader();
}

export function clearBearerFallback() {
  bearerAccessToken = null;
  bearerRefreshToken = null;
  _writeLs(BEARER_ACCESS_KEY, null);
  _writeLs(BEARER_REFRESH_KEY, null);
  syncAxiosDefaultAuthHeader();
}

if (_storedAccess) {
  syncAxiosDefaultAuthHeader();
}

function bodyTextLooksLikeCsrfFailure(data) {
  if (data == null) return false;
  if (typeof data === 'string') {
    return /csrf/i.test(data) || /CSRF verification failed/i.test(data);
  }
  if (typeof data === 'object') {
    const msg = data.detail || data.message || data.error;
    if (typeof msg === 'string' && /csrf/i.test(msg)) return true;
    try {
      return /csrf/i.test(JSON.stringify(data));
    } catch {
      return false;
    }
  }
  return false;
}

function stripContentTypeForMultipart(config) {
  if (!(config.data instanceof FormData)) {
    return;
  }
  const h = config.headers;
  if (!h) {
    return;
  }
  // Axios 1.x often uses AxiosHeaders; default instance also merges post/common Content-Type: application/json.
  if (typeof h.delete === 'function') {
    h.delete('Content-Type');
    h.delete('content-type');
  } else {
    delete h['Content-Type'];
    delete h['content-type'];
  }
  if (h.common) {
    delete h.common['Content-Type'];
  }
  if (h.post) {
    delete h.post['Content-Type'];
  }
}

// Attach X-CSRFToken for unsafe methods (POST, PUT, PATCH, DELETE).
// Cross-origin SPA: cookie is often unreadable — refresh token via /users/csrf/ before mutating if missing.
// FormData: strip every Content-Type variant first, then set CSRF (multipart boundary must not be forced).
api.interceptors.request.use(
  async (config) => {
    config.withCredentials = true;
    const method = (config.method || 'get').toLowerCase();
    stripContentTypeForMultipart(config);
    const bearer = getEffectiveBearerAccess();
    if (config.skipAuth || isPublicGuestEndpoint(config.url)) {
      stripAuthorizationHeader(config);
    } else if (bearer) {
      config.headers.Authorization = `Bearer ${bearer}`;
    }
    if (method !== 'get' && method !== 'head' && method !== 'options') {
      let token = getCsrfTokenForRequest();
      if (!token) {
        try {
          await ensureCsrfToken();
        } catch {
          /* dev same-site may rely on csrftoken cookie only */
        }
        token = getCsrfTokenForRequest();
      }
      if (token) {
        config.headers['X-CSRFToken'] = token;
      }
    }
    return config;
  },
  (error) => {
    return Promise.reject(error);
  }
);

// Handle 401: auto-refresh via HttpOnly cookie, then retry; else redirect to login
// IMPORTANT: Do NOT redirect when the failed request is getProfile - that's the initial
// auth check. Let it reject so AuthContext can set user=null (avoids infinite redirect loop).
api.interceptors.response.use(
  (response) => {
    const url = response.config?.url || '';
    const st = response.status;
    if ((st === 200 || st === 201) && response.data && typeof response.data === 'object') {
      const d = response.data;
      if (
        url.includes('/login/') ||
        url.includes('/register/') ||
        url.includes('/token/refresh/')
      ) {
        if (d.access) {
          setBearerFallback(d.access, d.refresh);
        }
      }
    }
    return response;
  },
  async (error) => {
    const originalRequest = error.config;
    if (!originalRequest) {
      return Promise.reject(error);
    }
    const is401 = error.response?.status === 401;
    const noRetryYet = !originalRequest._retry;
    const isAuthEndpoint = originalRequest.url?.includes('/login/') ||
      originalRequest.url?.includes('/register/') ||
      originalRequest.url?.includes('/token/refresh/') ||
      originalRequest.url?.includes('/logout/');
    const isGetProfile = originalRequest.url?.includes('/profile/');
    const isPublicGuestRequest = originalRequest.skipAuth || isPublicGuestEndpoint(originalRequest.url);

    // Payment verification polls / explicit skip: never refresh-or-logout.
    // A timeout or 401 here is "webhook still catching up", not a dead session.
    if (
      originalRequest.skipSessionExpired ||
      isPaymentVerificationUrl(originalRequest.url) ||
      isTransientNetworkOrGatewayError(error)
    ) {
      return Promise.reject(error);
    }

    if (is401 && noRetryYet && !isAuthEndpoint && !isPublicGuestRequest) {
      originalRequest._retry = true;
      try {
        await refreshAccessToken();
        return api(originalRequest);
      } catch (refreshError) {
        // getProfile 401 = not logged in; let AuthContext handle it (set user null)
        if (
          isGetProfile ||
          shouldSkipSessionExpiredLogout(error, originalRequest) ||
          isTransientNetworkOrGatewayError(refreshError)
        ) {
          return Promise.reject(error);
        }
        clearBearerFallback();
        notifySessionExpired();
        return Promise.reject(error);
      }
    }

    const is403 = error.response?.status === 403;
    const urlPath = originalRequest?.url || '';
    const reqMethod = (originalRequest.method || 'get').toLowerCase();
    const isCheckoutCsrfSensitive =
      reqMethod === 'post' &&
      (/\/tickets\/\d+\/reserve\//.test(urlPath) ||
        /\/tickets\/\d+\/release_reservation\//.test(urlPath) ||
        /\/tickets\/\d+\/unlock\//.test(urlPath) ||
        urlPath.includes('/payments/simulate/') ||
        urlPath.includes('/orders/guest/') ||
        urlPath.includes('/orders/'));
    const canCsrfRetry =
      is403 &&
      !originalRequest._csrfRetry &&
      !urlPath.includes('/users/csrf/');
    if (
      canCsrfRetry &&
      (bodyTextLooksLikeCsrfFailure(error.response?.data) || isCheckoutCsrfSensitive)
    ) {
      originalRequest._csrfRetry = true;
      resetCsrfTokenCache();
      try {
        await ensureCsrfToken();
      } catch {
        /* ignore */
      }
      const token = getCsrfTokenForRequest();
      if (token) {
        const h = originalRequest.headers;
        if (h && typeof h.set === 'function') {
          h.set('X-CSRFToken', token);
        } else if (h) {
          h['X-CSRFToken'] = token;
        }
      }
      return api(originalRequest);
    }

    return Promise.reject(error);
  }
);

const creds = { withCredentials: true };

export const authAPI = {
  register: (data) => api.post('/users/register/', data, creds),
  login: (data) => api.post('/users/login/', data, creds),
  logout: () => api.post('/users/logout/', {}, creds),
  requestPasswordReset: (email) => api.post('/users/password-reset/', { email }, creds),
  confirmPasswordReset: (data) => api.post('/users/password-reset/confirm/', data, creds),
  getProfile: () => api.get('/users/profile/', creds),
  updateProfile: async (data) => {
    await ensureCsrfToken();
    return api.patch('/users/profile/', data, creds);
  },
  upgradeToSeller: async (data) => {
    await ensureCsrfToken();
    return api.post('/users/me/upgrade-to-seller/', data, creds);
  },
  getDashboard: () => api.get('/users/dashboard/', creds),
  getCsrf: async () => {
    const response = await api.get('/users/csrf/', creds);
    const t = response.data?.csrfToken;
    if (t != null && t !== '') {
      csrfTokenFromApi = String(t);
      applyCsrfDefaultHeader(csrfTokenFromApi);
    }
    return response;
  },
};

/** Warm CSRF cache before multipart uploads (cross-origin: cookie not readable for API host). */
export async function ensureCsrfToken() {
  try {
    await authAPI.getCsrf();
  } catch {
    // Retry once (transient network / cold start on Render)
    try {
      await authAPI.getCsrf();
    } catch {
      /* same-site dev may still work via csrftoken cookie on document */
    }
  }
  const t = getCsrfTokenForRequest();
  if (t) {
    applyCsrfDefaultHeader(t);
  }
}

export const paymentAPI = {
  getShabbatStatus: async () => {
    return api.get('/users/shabbat/status/', { skipAuth: true });
  },
  simulatePayment: async (data) => {
    await ensureCsrfToken();
    syncAxiosDefaultAuthHeader();
    return api.post('/users/payments/simulate/', data);
  },
  paymeInitCheckout: async (data) => {
    await ensureCsrfToken();
    syncAxiosDefaultAuthHeader();
    const config = {};
    if (data?.guest_email) {
      config.skipAuth = true;
    } else {
      const bearer = getEffectiveBearerAccess();
      if (bearer) {
        config.headers = { Authorization: `Bearer ${bearer}` };
      }
    }
    return api.post('/users/payments/payme/init/', data, config);
  },
  mockPaymentSuccess: async (data) => {
    await ensureCsrfToken();
    syncAxiosDefaultAuthHeader();
    return api.post('/payments/mock-success/', data);
  },
};

export const orderAPI = {
  createOrder: async (data) => {
    await ensureCsrfToken();
    syncAxiosDefaultAuthHeader();
    const bearer = getEffectiveBearerAccess();
    const config = bearer ? { headers: { Authorization: `Bearer ${bearer}` } } : {};
    return api.post('/users/orders/', data, config);
  },
  guestCheckout: async (data) => {
    await ensureCsrfToken();
    return api.post('/users/orders/guest/', data, { skipAuth: true });
  },
  confirmPayment: async (orderId, data) => {
    await ensureCsrfToken();
    return api.post(
      `/users/orders/${orderId}/confirm-payment/`,
      data,
      data?.guest_email ? { skipAuth: true } : undefined,
    );
  },
  getReceipt: (orderId, guestEmail, guestOrderToken) =>
    api.get(`/users/orders/${orderId}/receipt/`, {
      params: guestEmail ? { email: guestEmail, token: guestOrderToken || '' } : {},
      skipAuth: Boolean(guestEmail),
      skipSessionExpired: true,
    }),
  getPaymentStatus: (orderId, accessToken) => {
    const access = accessToken != null && String(accessToken).trim() ? String(accessToken).trim() : '';
    return api.get(`/users/orders/${orderId}/status/`, {
      params: access ? { access } : {},
      skipAuth: Boolean(access),
      skipSessionExpired: true,
      timeout: 8000,
    });
  },
  cancelPendingPayment: async (orderId, { guestEmail, paymentConfirmToken, cartToken, guestOrderToken } = {}) => {
    await ensureCsrfToken();
    const data = {};
    const email = guestEmail != null && String(guestEmail).trim() ? String(guestEmail).trim() : '';
    const token = paymentConfirmToken != null && String(paymentConfirmToken).trim()
      ? String(paymentConfirmToken).trim()
      : '';
    const cart = cartToken != null && String(cartToken).trim() ? String(cartToken).trim() : '';
    if (email) data.guest_email = email;
    if (token) data.payment_confirm_token = token;
    if (cart) data.cart_token = cart;
    if (guestOrderToken) data.guest_order_token = String(guestOrderToken).trim();
    const asGuest = Boolean(email || token || cart) && !getEffectiveBearerAccess();
    return api.post(
      `/users/orders/${orderId}/cancel-payment/`,
      data,
      {
        skipAuth: asGuest,
        skipSessionExpired: true,
      },
    );
  },
  cancelPendingPaymentKeepalive: (orderId, { guestEmail, paymentConfirmToken, cartToken, guestOrderToken } = {}) => {
    if (orderId == null || orderId === '') return false;
    const email = guestEmail != null && String(guestEmail).trim() ? String(guestEmail).trim() : '';
    const token = paymentConfirmToken != null && String(paymentConfirmToken).trim()
      ? String(paymentConfirmToken).trim()
      : '';
    const cart = cartToken != null && String(cartToken).trim() ? String(cartToken).trim() : '';
    const payload = {};
    if (email) payload.guest_email = email;
    if (token) payload.payment_confirm_token = token;
    if (cart) payload.cart_token = cart;
    if (guestOrderToken) payload.guest_order_token = String(guestOrderToken).trim();
    const body = JSON.stringify(payload);
    const base = String(API_URL || '').replace(/\/+$/, '');
    const url = `${base}/users/orders/${orderId}/cancel-payment/`;
    const headers = {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    };
    const csrf = getCsrfTokenForRequest();
    if (csrf) headers['X-CSRFToken'] = csrf;
    const asGuest = Boolean(email || token || cart) && !getEffectiveBearerAccess();
    if (!asGuest) {
      const bearer = getEffectiveBearerAccess();
      if (bearer) headers.Authorization = `Bearer ${bearer}`;
    }
    let beaconOk = false;
    try {
      if (typeof navigator !== 'undefined' && typeof navigator.sendBeacon === 'function') {
        const blob = new Blob([body], { type: 'application/json' });
        beaconOk = Boolean(navigator.sendBeacon(url, blob));
      }
    } catch {
      beaconOk = false;
    }
    try {
      void fetch(url, {
        method: 'POST',
        headers,
        body,
        credentials: 'include',
        keepalive: true,
        mode: 'cors',
      }).catch(() => {});
      return true;
    } catch {
      return beaconOk;
    }
  },
  downloadTickets: (orderId, { guestEmail, downloadToken } = {}) =>
    api.get(`/users/orders/${orderId}/tickets/download/`, {
      params: {
        ...(downloadToken ? { dl: downloadToken } : {}),
      },
      skipAuth: Boolean(guestEmail || downloadToken),
      skipSessionExpired: true,
      responseType: 'blob',
      timeout: 60000,
    }),
  validateCoupon: async (data) => {
    await ensureCsrfToken();
    const bearer = getEffectiveBearerAccess();
    const config = bearer
      ? { headers: { Authorization: `Bearer ${bearer}` } }
      : { skipAuth: true };
    return api.post('/users/coupons/validate/', data, config);
  },
  getPricingSettings: async () => {
    return api.get('/users/pricing/settings/', { skipAuth: true });
  },
  getLaunchPromotion: async () => {
    return api.get('/users/promotions/launch/', { skipAuth: true });
  },
};

export const siteAPI = {
  getAnnouncementBanner: async () => {
    return api.get('/users/site/announcement-banner/', { skipAuth: true });
  },
  getTrustStats: async () => {
    return api.get('/users/site/trust-stats/', { skipAuth: true });
  },
};

/**
 * Ticket upload MUST use browser multipart (boundary set by the browser).
 * Axios can still merge Content-Type: application/json from defaults in some builds/adapters,
 * which makes Django parse JSON and leaves request.FILES empty → ghost rows / storage.exists fails.
 * Native fetch never sets Content-Type on FormData — same as MDN/CORS recommended pattern.
 */
async function postTicketMultipart(formData) {
  await ensureCsrfToken();
  if (!getCsrfTokenForRequest()) {
    resetCsrfTokenCache();
    await authAPI.getCsrf();
  }
  const base = API_URL.replace(/\/+$/, '');
  const ticketUrl = `${base}/users/tickets/`;
  const refreshUrl = `${base}/users/token/refresh/`;

  const postOnce = () => {
    const token = getCsrfTokenForRequest();
    const headers = {};
    if (token) {
      headers['X-CSRFToken'] = token;
    }
    const bearer = getEffectiveBearerAccess();
    if (bearer) {
      headers.Authorization = `Bearer ${bearer}`;
    }
    return fetch(ticketUrl, {
      method: 'POST',
      credentials: 'include',
      headers,
      body: formData,
    });
  };

  let res = await postOnce();
  if (res.status === 403) {
    const t403 = await res.clone().text();
    const looksCsrf =
      /csrf/i.test(t403) ||
      /CSRF verification failed/i.test(t403) ||
      (() => {
        try {
          const j = JSON.parse(t403);
          const d = j && (j.detail || j.message || j.error);
          return typeof d === 'string' && /csrf/i.test(d);
        } catch {
          return false;
        }
      })();
    if (looksCsrf) {
      resetCsrfTokenCache();
      try {
        await authAPI.getCsrf();
      } catch {
        await ensureCsrfToken();
      }
      res = await postOnce();
    }
  }
  if (res.status === 401) {
    try {
      await ensureCsrfToken();
      const tok = getCsrfTokenForRequest();
      const rTok = getRefreshForBearerFallback();
      const refreshRes = await fetch(refreshUrl, {
        method: 'POST',
        credentials: 'include',
        headers: {
          ...(tok ? { 'X-CSRFToken': tok } : {}),
          'Content-Type': 'application/json',
        },
        body: JSON.stringify(rTok ? { refresh: rTok } : {}),
      });
      const rtxt = await refreshRes.text();
      if (refreshRes.ok && rtxt) {
        try {
          const rd = JSON.parse(rtxt);
          if (rd.access) {
            setBearerFallback(rd.access, rd.refresh || rTok || undefined);
          }
        } catch {
          /* ignore */
        }
      }
    } catch {
      /* retry below may still 401 */
    }
    res = await postOnce();
  }

  const text = await res.text();
  let data = {};
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = { detail: text };
    }
  }
  if (!res.ok) {
    const body = data && typeof data === 'object' ? data : {};
    const rawMsg = body.error || body.detail;
    const msg =
      typeof rawMsg === 'string'
        ? rawMsg
        : rawMsg != null
          ? JSON.stringify(rawMsg)
          : `Request failed: ${res.status}`;
    const err = new Error(msg);
    err.response = { status: res.status, data: body };
    throw err;
  }
  return { data, status: res.status, statusText: res.statusText };
}

export const ticketAPI = {
  getTickets: (config = {}) => api.get('/users/tickets/', config),
  getTicket: (id, config = {}) => api.get(`/users/tickets/${id}/`, config),
  getTicketDetails: (id) => api.get(`/users/tickets/${id}/details/`),
  /** FormData: native fetch (reliable multipart). Otherwise Axios. */
  createTicket: (data) =>
    typeof FormData !== 'undefined' && data instanceof FormData
      ? postTicketMultipart(data)
      : api.post('/users/tickets/', data, {
          ...creds,
          timeout: 120000,
          maxBodyLength: Infinity,
          maxContentLength: Infinity,
        }),
  updateTicket: (id, data) => api.put(`/users/tickets/${id}/`, data),
  updateTicketPrice: (id, price) => {
    const amount = Number.parseFloat(String(price ?? '').replace(',', '.'));
    const serialized = Number.isFinite(amount) ? String(amount) : String(price ?? '');
    return api.patch(`/users/tickets/${id}/update-price/`, {
      original_price: serialized,
      listing_price: serialized,
    });
  },
  deleteTicket: (id) => api.delete(`/users/tickets/${id}/`),
  downloadPDF: (id, email = null) => {
    const config = {
      responseType: 'blob',
    };
    if (email) {
      config.params = { email };
      config.skipAuth = true;
    }
    return api.get(`/users/tickets/${id}/download_pdf/`, config);
  },
  /** Proof of purchase — staff/seller only (same auth as backend download_receipt). */
  downloadReceipt: (id) =>
    api.get(`/users/tickets/${id}/download_receipt/`, { responseType: 'blob' }),
  reserveTicket: async (id, email = null, options = {}) => {
    await ensureCsrfToken();
    const data = {};
    const guestEmail = email != null && String(email).trim() ? String(email).trim() : '';
    const cartToken = options.cart_token != null && String(options.cart_token).trim()
      ? String(options.cart_token).trim()
      : '';
    if (guestEmail) data.email = guestEmail;
    if (cartToken) data.cart_token = cartToken;
    if (options.offer_id != null) data.offer_id = options.offer_id;
    if (options.listing_group_id) data.listing_group_id = options.listing_group_id;
    // Always send an integer quantity so mobile selects / string state cannot omit it.
    const qtyRaw = options.quantity != null ? options.quantity : 1;
    const qty = Math.max(1, Math.min(10, parseInt(String(qtyRaw), 10) || 1));
    data.quantity = qty;
    const asGuest = Boolean(guestEmail || cartToken) && !getEffectiveBearerAccess();
    return api.post(
      `/users/tickets/${id}/reserve/`,
      data,
      asGuest ? { skipAuth: true } : undefined,
    );
  },
  releaseReservation: async (id, email = null, cartToken = null) => {
    await ensureCsrfToken();
    const guestEmail = email != null && String(email).trim() ? String(email).trim() : '';
    const token = cartToken != null && String(cartToken).trim() ? String(cartToken).trim() : '';
    const data = {};
    if (guestEmail) data.email = guestEmail;
    if (token) data.cart_token = token;
    const asGuest = Boolean(guestEmail || token) && !getEffectiveBearerAccess();
    return api.post(
      `/users/tickets/${id}/unlock/`,
      data,
      asGuest ? { skipAuth: true } : undefined,
    );
  },
  /**
   * Best-effort release that survives tab close / navigation (axios is often aborted).
   * sendBeacon first (pagehide/beforeunload), then fetch keepalive with CSRF/Bearer.
   */
  releaseReservationKeepalive: (id, email = null, cartToken = null) => {
    if (id == null || id === '') return false;
    const guestEmail = email != null && String(email).trim() ? String(email).trim() : '';
    const token = cartToken != null && String(cartToken).trim() ? String(cartToken).trim() : '';
    const payload = {};
    if (guestEmail) payload.email = guestEmail;
    if (token) payload.cart_token = token;
    const body = JSON.stringify(payload);
    const base = String(API_URL || '').replace(/\/+$/, '');
    const unlockPath = `/users/tickets/${id}/unlock/`;
    const url = `${base}${unlockPath}`;
    const headers = {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    };
    const csrf = getCsrfTokenForRequest();
    if (csrf) headers['X-CSRFToken'] = csrf;
    const asGuest = Boolean(guestEmail || token) && !getEffectiveBearerAccess();
    if (!asGuest) {
      const bearer = getEffectiveBearerAccess();
      if (bearer) headers.Authorization = `Bearer ${bearer}`;
    }
    let beaconOk = false;
    try {
      if (typeof navigator !== 'undefined' && typeof navigator.sendBeacon === 'function') {
        const blob = new Blob([body], { type: 'application/json' });
        beaconOk = Boolean(navigator.sendBeacon(url, blob));
      }
    } catch {
      beaconOk = false;
    }
    try {
      void fetch(url, {
        method: 'POST',
        headers,
        body,
        credentials: 'include',
        keepalive: true,
        mode: 'cors',
      }).catch(() => {});
      return true;
    } catch {
      return beaconOk;
    }
  },
  unlockTicket: (id, email = null, cartToken = null) =>
    ticketAPI.releaseReservation(id, email, cartToken),
};

export const eventAPI = {
  /** Pass axios config (params, signal, timeout, etc.) */
  getEvents: (config = {}) => api.get('/users/events/', config),
  getEvent: (id, config = {}) => api.get(`/users/events/${encodeURIComponent(id)}/`, config),
  getEventTickets: (id, params = {}) => api.get(`/users/events/${encodeURIComponent(id)}/tickets/`, { params }),
  createEvent: (data) => api.post('/users/events/', data),
  updateEvent: (id, data) => api.put(`/users/events/${id}/`, data),
  deleteEvent: (id) => api.delete(`/users/events/${id}/`),
};

export const artistAPI = {
  getArtists: (config = {}) => api.get('/users/artists/', config),
  getArtist: (id, config = {}) => api.get(`/users/artists/${encodeURIComponent(id)}/`, config),
  getArtistEvents: (id, config = {}) => api.get(`/users/artists/${encodeURIComponent(id)}/events/`, config),
  createArtist: (data) => api.post('/users/artists/', data),
  updateArtist: (id, data) => api.put(`/users/artists/${id}/`, data),
  deleteArtist: (id) => api.delete(`/users/artists/${id}/`),
};

export const alertAPI = {
  subscribeAlert: async (data) => {
    await ensureCsrfToken();
    return api.post('/alerts/subscribe/', data);
  },
  /** @deprecated use subscribeAlert */
  createAlert: async (data) => alertAPI.subscribeAlert(data),
};

export const offerAPI = {
  /** Normalize payload for DRF (ticket PK int, amount as decimal string, quantity int). */
  createOffer: async (data) => {
    await ensureCsrfToken();
    const rawT = data?.ticket ?? data?.ticket_id;
    const tid = rawT != null ? parseInt(String(rawT), 10) : NaN;
    const ticket = Number.isFinite(tid) ? tid : rawT;
    const amtRaw = data?.amount ?? data?.price;
    const amountNum = typeof amtRaw === 'number' ? amtRaw : parseFloat(String(amtRaw ?? ''));
    const qRaw = data?.quantity ?? 1;
    const quantity = Math.max(1, parseInt(String(qRaw), 10) || 1);
    const payload = {
      ticket,
      amount: Number.isFinite(amountNum) ? String(amountNum) : '0',
      quantity,
    };
    return api.post('/users/offers/', payload);
  },
  getOffers: () => api.get('/users/offers/'),
  getReceivedOffers: () => api.get('/users/offers/received/'),
  getSentOffers: () => api.get('/users/offers/sent/'),
  acceptOffer: async (offerId) => {
    await ensureCsrfToken();
    const id = encodeURIComponent(String(offerId));
    return api.post(`/users/offers/${id}/accept/`);
  },
  rejectOffer: async (offerId) => {
    await ensureCsrfToken();
    return api.post(`/users/offers/${offerId}/reject/`);
  },
  counterOffer: async (offerId, data) => {
    await ensureCsrfToken();
    return api.post(`/users/offers/${offerId}/counter/`, data);
  },
  getOffer: (offerId) => api.get(`/users/offers/${offerId}/`),
};

export const adminAPI = {
  getPendingTickets: () => api.get('/users/admin/pending-tickets/'),
  getDashboardStats: () => api.get('/users/admin/dashboard/stats/'),
  getTransactions: (params) => api.get('/users/admin/transactions/', { params }),
  getOffersDashboard: (params) => api.get('/users/admin/offers/', { params }),
  getGodModeDashboard: (params) => api.get('/users/admin/god-mode/', { params }),
  getGa4Overview: () => api.get('/users/admin/ga4-overview/'),
  getGa4Behavior: () => api.get('/users/admin/ga4-behavior/'),
  getPayouts: (params) => api.get('/users/admin/payouts/', { params }),
  exportPayoutsCsv: (params) =>
    api.get('/users/admin/payouts/export/', { params, responseType: 'blob' }),
  markPayoutPaid: async (payoutId, data = {}) => {
    await ensureCsrfToken();
    return api.post(`/users/admin/payouts/${payoutId}/mark-paid/`, data);
  },
  cancelOrder: async (orderId, data = {}) => {
    await ensureCsrfToken();
    return api.post(`/users/admin/orders/${orderId}/cancel/`, data);
  },
  approveTicket: async (ticketId, data = {}) => {
    await ensureCsrfToken();
    return api.post(`/users/admin/tickets/${ticketId}/approve/`, data);
  },
  updateTicketSeating: async (ticketId, data) => {
    await ensureCsrfToken();
    return api.post(`/users/admin/tickets/${ticketId}/seating/`, data);
  },
  rejectTicket: async (ticketId) => {
    await ensureCsrfToken();
    return api.post(`/users/admin/tickets/${ticketId}/reject/`);
  },
};

export const walletAPI = {
  getWallet: () => api.get('/users/me/wallet/'),
};

export const contactAPI = {
  createContactMessage: (data) => api.post('/users/contact-messages/', data),
};

export const eventRequestAPI = {
  create: (data) => api.post('/users/event-requests/', data),
};

export default api;

