import { describe, expect, it } from 'vitest';
import { initSentryOnIdle, scrubBrowserEvent } from './lazySentry';

describe('scrubBrowserEvent', () => {
  it('drops query strings, cookies, bodies and user email', () => {
    const out = scrubBrowserEvent({
      request: {
        url: 'https://tradetix.co.il/checkout/success?order_id=1&token=secret#x',
        cookies: 'a=b', data: '{"password":"x"}', query_string: 'token=secret',
        headers: { Cookie: 'c', Authorization: 'Bearer t', 'User-Agent': 'UA' },
      },
      user: { id: 9, email: 'buyer@example.test' },
    });
    expect(out.request).toEqual({ url: 'https://tradetix.co.il/checkout/success', headers: { 'User-Agent': 'UA' } });
    expect(out.user).toEqual({ id: 9 });
    expect(JSON.stringify(out)).not.toContain('secret');
  });

  it('leaves events without request or user alone', () => {
    expect(scrubBrowserEvent({ message: 'x' })).toEqual({ message: 'x' });
  });
});

describe('initSentryOnIdle', () => {
  it('does nothing without a DSN', () => {
    expect(initSentryOnIdle('', { MODE: 'test' })).toBeNull();
  });
});
