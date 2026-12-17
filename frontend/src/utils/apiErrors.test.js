import { describe, expect, it } from 'vitest';
import { apiErrorMessageHe } from './apiErrors';

describe('apiErrorMessageHe', () => {
  it('uses the Hebrew fallback for a bare axios status line', () => {
    const err = { message: 'Request failed with status code 404', response: { status: 404, data: undefined } };
    expect(apiErrorMessageHe(err, 'לא ניתן לטעון את הארנק')).toBe('לא ניתן לטעון את הארנק');
  });

  it('uses the fallback when the message is a hidden crash dump', () => {
    expect(apiErrorMessageHe({ message: 'Traceback (most recent call last)' }, 'שגיאה')).toBe('שגיאה');
  });

  it('translates known backend errors to Hebrew', () => {
    const err = { response: { status: 400, data: { error: 'Not enough tickets available' } } };
    expect(apiErrorMessageHe(err, 'x')).toBe('אין מספיק כרטיסים זמינים עבור הבקשה הזו.');
  });

  it('maps network errors to a Hebrew connection message', () => {
    expect(apiErrorMessageHe({ code: 'ERR_NETWORK', message: 'Network Error' }, 'x')).toMatch(/חיבור/);
  });

  it('returns the fallback for empty input', () => {
    expect(apiErrorMessageHe(null, 'ברירת מחדל')).toBe('ברירת מחדל');
  });

  it('does not leak an HTML gateway page or axios internals', () => {
    const err = {
      message: 'Request failed with status code 502',
      config: { url: '/api/x' },
      response: { status: 502, data: '<html><body><h1>502 Bad Gateway</h1>' + 'x'.repeat(200) + '</body></html>' },
    };
    expect(apiErrorMessageHe(err, 'שגיאת שרת')).toBe('שגיאת שרת');
  });
});
