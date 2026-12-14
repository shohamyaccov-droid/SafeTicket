/** Guest checkout identity helpers. */

const PAYME_PENDING_KEY = 'payme_pending_order';
const ORDER_ACCESS_KEY = 'payme_order_access';
const PAYME_PENDING_MS = 45 * 60 * 1000;

/** Optional `deadline` = { deadlineMs, offsetMs } from the server (payment_deadline / server_now). */
export function stashPaymePendingOrder(orderId, deadline) {
  try {
    const id = Number(orderId);
    if (!Number.isFinite(id) || id <= 0) return;
    const payload = { id, ts: Date.now() };
    if (deadline && Number.isFinite(deadline.deadlineMs)) {
      payload.deadlineMs = deadline.deadlineMs;
      payload.offsetMs = Number(deadline.offsetMs) || 0;
    }
    sessionStorage.setItem(PAYME_PENDING_KEY, JSON.stringify(payload));
  } catch {
    /* ignore quota / private mode */
  }
}

export function readPaymePendingOrder(now = Date.now()) {
  try {
    const raw = sessionStorage.getItem(PAYME_PENDING_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    const id = Number(parsed?.id);
    const ts = Number(parsed?.ts);
    if (!Number.isFinite(id) || id <= 0 || !Number.isFinite(ts) || now - ts > PAYME_PENDING_MS) {
      sessionStorage.removeItem(PAYME_PENDING_KEY);
      return null;
    }
    const deadlineMs = Number(parsed?.deadlineMs);
    const result = { id, ts };
    if (Number.isFinite(deadlineMs) && deadlineMs > 0) {
      result.deadlineMs = deadlineMs;
      result.offsetMs = Number(parsed?.offsetMs) || 0;
    }
    return result;
  } catch {
    return null;
  }
}

export function stashOrderAccessToken(orderId, token) {
  try {
    const id = Number(orderId);
    const value = String(token || '').trim();
    if (!Number.isFinite(id) || id <= 0 || !value) return;
    sessionStorage.setItem(ORDER_ACCESS_KEY, JSON.stringify({ id, token: value, ts: Date.now() }));
  } catch {
    /* ignore quota / private mode */
  }
}

const GUEST_ORDER_TOKEN_KEY = 'safeticket_guest_order_token';

export function stashGuestOrderToken(orderId, token) {
  try {
    const id = Number(orderId);
    const value = String(token || '').trim();
    if (!Number.isFinite(id) || id <= 0 || !value) return;
    sessionStorage.setItem(GUEST_ORDER_TOKEN_KEY, JSON.stringify({ id, token: value, ts: Date.now() }));
  } catch {
    /* ignore quota / private mode */
  }
}

export function readGuestOrderToken(orderId) {
  try {
    const raw = sessionStorage.getItem(GUEST_ORDER_TOKEN_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    const id = Number(parsed?.id);
    const token = String(parsed?.token || '').trim();
    if (!Number.isFinite(id) || id !== Number(orderId) || !token) return null;
    return token;
  } catch {
    return null;
  }
}

/** Latest stashed guest order token (any order id) — proves ownership when re-submitting checkout. */
export function readAnyGuestOrderToken() {
  try {
    const raw = sessionStorage.getItem(GUEST_ORDER_TOKEN_KEY);
    if (!raw) return null;
    const token = String(JSON.parse(raw)?.token || '').trim();
    return token || null;
  } catch {
    return null;
  }
}

export function readOrderAccessToken(orderId) {
  try {
    const raw = sessionStorage.getItem(ORDER_ACCESS_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    const id = Number(parsed?.id);
    const token = String(parsed?.token || '').trim();
    if (!Number.isFinite(id) || id !== Number(orderId) || !token) return null;
    if (Date.now() - Number(parsed?.ts) > PAYME_PENDING_MS) {
      sessionStorage.removeItem(ORDER_ACCESS_KEY);
      return null;
    }
    return token;
  } catch {
    return null;
  }
}

export function clearPaymePendingOrder() {
  try {
    sessionStorage.removeItem(PAYME_PENDING_KEY);
  } catch {
    /* ignore */
  }
}

/**
 * Resume /checkout/payme/success only when the buyer really comes back from PayMe
 * (referrer). A plain Back/visit to `/` must never force-navigate.
 */
export function shouldRescuePaymeReturn(pathname, referrer, pending) {
  if (!pending) return false;
  const path = String(pathname || '');
  if (path.startsWith('/checkout/payme/')) return false;
  if (path.startsWith('/checkout/cancel')) return false;
  return /payme/i.test(String(referrer || ''));
}



export function guestHasCheckoutEmail(user, guestEmail) {
  if (user) return true;
  return Boolean(String(guestEmail || '').trim());
}

export function guestCanReserveCart(user, guestEmail, cartToken) {
  if (user) return true;
  if (String(guestEmail || '').trim()) return true;
  return Boolean(String(cartToken || '').trim());
}

export function isGuestEmailRequiredError(err) {
  const data = err?.response?.data ?? err?.data ?? err;
  const code = data?.code;
  const text = `${code || ''} ${data?.error || ''} ${data?.detail || ''} ${err?.message || ''}`;
  return code === 'guest_email_required' || /guest_email_required|נדרש אימייל כדי לשמור/.test(text);
}
