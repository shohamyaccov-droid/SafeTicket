import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  computeClockOffsetMs,
  extractPaymentDeadline,
  formatDeadlineClock,
  paymeDeadlineNotice,
  remainingSecondsToDeadline,
} from './paymentDeadline';

describe('paymentDeadline', () => {
  afterEach(() => vi.useRealTimers());

  it('uses payment_deadline with server clock offset, falling back to lock_expires_at', () => {
    const now = Date.parse('2026-09-01T10:00:00Z');
    const a = extractPaymentDeadline(
      {
        payment_deadline: '2026-09-01T10:10:00Z',
        server_now: '2026-09-01T10:00:30Z', // client clock is 30s behind
        lock_expires_at: '2026-09-01T10:59:00Z',
      },
      now,
    );
    expect(a.offsetMs).toBe(30_000);
    expect(remainingSecondsToDeadline(a.deadlineMs, a.offsetMs, now)).toBe(570);

    const b = extractPaymentDeadline({ lock_expires_at: '2026-09-01T10:10:00Z' }, now);
    expect(b.offsetMs).toBe(0);
    expect(remainingSecondsToDeadline(b.deadlineMs, b.offsetMs, now)).toBe(600);
    expect(extractPaymentDeadline({}, now)).toBeNull();
    expect(computeClockOffsetMs('garbage', now)).toBe(0);
  });

  it('derives remaining time from the real clock after a gap (left at 9:50, back after 60s -> 8:50)', () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-09-01T10:00:10Z'));
    const info = extractPaymentDeadline({
      payment_deadline: '2026-09-01T10:10:00Z',
      server_now: '2026-09-01T10:00:10Z',
    });
    expect(remainingSecondsToDeadline(info.deadlineMs, info.offsetMs)).toBe(590);
    vi.setSystemTime(new Date('2026-09-01T10:01:10Z'));
    expect(remainingSecondsToDeadline(info.deadlineMs, info.offsetMs)).toBe(530);
    vi.setSystemTime(new Date('2026-09-01T10:11:00Z'));
    expect(remainingSecondsToDeadline(info.deadlineMs, info.offsetMs)).toBe(0);
  });

  it('formats the notice in Asia/Jerusalem time', () => {
    const ms = Date.parse('2026-07-01T09:05:00Z'); // 12:05 IDT
    expect(formatDeadlineClock(ms)).toBe('12:05');
    expect(paymeDeadlineNotice(ms)).toBe(
      'יש לך עד 12:05 להשלים את התשלום ב-PayMe. אחרי זה הכרטיסים משתחררים לקונים אחרים.',
    );
    expect(paymeDeadlineNotice(NaN)).toBe('');
  });
});
