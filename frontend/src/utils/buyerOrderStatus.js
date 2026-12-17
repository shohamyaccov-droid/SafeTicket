/** Hebrew labels for buyer order statuses (dashboard "הרכישות שלי"). Never show raw English codes. */

const BUYER_ORDER_STATUS_LABELS = {
  paid: 'שולם',
  completed: 'הושלם',
  pending: 'ממתין',
  pending_payment: 'ממתין לתשלום',
  cancelled: 'בוטל',
  needs_refund: 'החזר כספי בטיפול',
  refunded: 'הוחזר',
};

export function buyerOrderStatusLabel(status) {
  const key = String(status || '').trim();
  return BUYER_ORDER_STATUS_LABELS[key] || 'בטיפול';
}

/**
 * Longer explanation for a refund-track order.
 * refundReason: 'event_cancelled' (admin cancelled/postponed the event) or 'other' (late payment, chargeback…).
 */
export function buyerRefundStatusText(status, refundReason) {
  if (status === 'refunded') return 'הוחזר';
  if (status === 'needs_refund') {
    return refundReason === 'event_cancelled'
      ? 'האירוע בוטל או נדחה — החזר כספי בטיפול'
      : 'החזר כספי בטיפול';
  }
  return buyerOrderStatusLabel(status);
}
