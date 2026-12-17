import { describe, expect, it } from 'vitest';
import { buyerOrderStatusLabel, buyerRefundStatusText } from './buyerOrderStatus';

describe('buyerOrderStatusLabel', () => {
  it('maps every known status to Hebrew', () => {
    expect(buyerOrderStatusLabel('paid')).toBe('שולם');
    expect(buyerOrderStatusLabel('completed')).toBe('הושלם');
    expect(buyerOrderStatusLabel('pending_payment')).toBe('ממתין לתשלום');
    expect(buyerOrderStatusLabel('cancelled')).toBe('בוטל');
    expect(buyerOrderStatusLabel('needs_refund')).toBe('החזר כספי בטיפול');
    expect(buyerOrderStatusLabel('refunded')).toBe('הוחזר');
  });

  it('never leaks an unknown raw code', () => {
    expect(buyerOrderStatusLabel('weird_status')).toBe('בטיפול');
    expect(buyerOrderStatusLabel(undefined)).toBe('בטיפול');
  });
});

describe('buyerRefundStatusText', () => {
  it('explains cancelled-event refunds', () => {
    expect(buyerRefundStatusText('needs_refund', 'event_cancelled')).toBe('האירוע בוטל או נדחה — החזר כספי בטיפול');
    expect(buyerRefundStatusText('needs_refund', 'other')).toBe('החזר כספי בטיפול');
    expect(buyerRefundStatusText('refunded', 'event_cancelled')).toBe('הוחזר');
  });
});
