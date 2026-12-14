import { describe, it, expect } from 'vitest';
import { formatExactAmountForCurrency, buyerAllInFromTicket } from './priceFormat';

describe('formatExactAmountForCurrency', () => {
  it('shows whole amounts without decimals', () => {
    expect(formatExactAmountForCurrency(321)).toBe('321');
  });
  it('shows fractional amounts with exactly two decimals, not rounded down', () => {
    expect(formatExactAmountForCurrency(96.3)).toBe('96.30');
    expect(formatExactAmountForCurrency('192.4')).toBe('192.40');
  });
  it('fee-inclusive browse price matches the charged total', () => {
    const r = buyerAllInFromTicket({ asking_price: 90, currency: 'ILS' }, 7);
    expect(r.formattedTotal).toBe('96.30');
  });
});
