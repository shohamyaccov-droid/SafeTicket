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

describe('buyerAllInFromTicket edge cases', () => {
  const t = (p) => ({ asking_price: p, currency: 'ILS' });
  it('100 ILS at 7% totals 107 (same as checkout)', () => {
    const r = buyerAllInFromTicket(t(100), 7);
    expect(r.serviceFee).toBe(7);
    expect(r.totalAmount).toBe(107);
    expect(r.formattedTotal).toBe('107');
  });
  it('zero / missing price gives zero total', () => {
    expect(buyerAllInFromTicket(t(0), 7).totalAmount).toBe(0);
    expect(buyerAllInFromTicket(null, 7).totalAmount).toBe(0);
  });
  it('1 ILS rounds fee to agorot', () => {
    const r = buyerAllInFromTicket(t(1), 7);
    expect(r.serviceFee).toBe(0.07);
    expect(r.formattedTotal).toBe('1.07');
  });
  it('decimals round to agorot', () => {
    const r = buyerAllInFromTicket(t('33.33'), 7);
    expect(r.serviceFee).toBe(2.33);
    expect(r.formattedTotal).toBe('35.66');
  });
  it('large amounts stay exact', () => {
    const r = buyerAllInFromTicket(t(1000000), 7);
    expect(r.totalAmount).toBe(1070000);
  });
});
