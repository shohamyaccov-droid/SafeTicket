/**
 * Server-authoritative payment deadline helpers.
 * The browser clock is never trusted: remaining = deadline - (now + offset),
 * where offset = server_now - Date.now() captured when the server responded.
 */

function toMs(iso) {
  if (iso == null || iso === '') return null;
  const ms = Date.parse(iso);
  return Number.isFinite(ms) ? ms : null;
}

/** serverNow (ISO) -> offset in ms to add to Date.now(); 0 when unknown. */
export function computeClockOffsetMs(serverNowIso, clientNowMs = Date.now()) {
  const serverMs = toMs(serverNowIso);
  if (serverMs == null) return 0;
  return serverMs - clientNowMs;
}

/**
 * Extract {deadlineMs, offsetMs} from a backend payload
 * (pending checkout / payme init / order_payment_status).
 * Falls back to lock_expires_at when payment_deadline is missing.
 * Returns null when no deadline is present.
 */
export function extractPaymentDeadline(data, clientNowMs = Date.now()) {
  if (!data) return null;
  const deadlineMs = toMs(data.payment_deadline) ?? toMs(data.lock_expires_at);
  if (deadlineMs == null) return null;
  return { deadlineMs, offsetMs: computeClockOffsetMs(data.server_now, clientNowMs) };
}

/** Whole seconds left until the server deadline (never negative). */
export function remainingSecondsToDeadline(deadlineMs, offsetMs = 0, clientNowMs = Date.now()) {
  if (!Number.isFinite(deadlineMs)) return null;
  return Math.max(0, Math.floor((deadlineMs - (clientNowMs + (Number(offsetMs) || 0))) / 1000));
}

/** HH:MM in Israel time. */
export function formatDeadlineClock(deadlineMs) {
  if (!Number.isFinite(deadlineMs)) return '';
  return new Intl.DateTimeFormat('he-IL', {
    timeZone: 'Asia/Jerusalem',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).format(new Date(deadlineMs));
}

export function paymeDeadlineNotice(deadlineMs) {
  const clock = formatDeadlineClock(deadlineMs);
  if (!clock) return '';
  return `יש לך עד ${clock} להשלים את התשלום ב-PayMe. אחרי זה הכרטיסים משתחררים לקונים אחרים.`;
}
