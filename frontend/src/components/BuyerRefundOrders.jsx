/* eslint-disable react/prop-types */
import { currencySymbol, formatAmountForCurrency } from '../utils/priceFormat';
import { formatEventDateTimeWithLocality } from '../utils/eventLocalTime';
import { getFullImageUrl } from '../utils/formatters';
import { buyerRefundStatusText } from '../utils/buyerOrderStatus';
import { SUPPORT_WHATSAPP_DISPLAY, SUPPORT_WHATSAPP_URL } from '../config/legalConfig';
import './BuyerRefundOrders.css';

/** Orders of cancelled/postponed events (or other refunds): no download, clear refund status. */
export default function BuyerRefundOrders({ orders }) {
  const rows = Array.isArray(orders) ? orders.filter((o) => o && o.id != null) : [];
  if (rows.length === 0) return null;

  return (
    <section className="buyer-refund-orders" aria-labelledby="buyer-refund-orders-title">
      <h3 id="buyer-refund-orders-title" className="buyer-refund-orders__title">
        הזמנות בהחזר כספי
      </h3>
      <ul className="buyer-refund-orders__list">
        {rows.map((order) => {
          const cur = String(order.currency || 'ILS').toUpperCase();
          const amount = order.total_paid_by_buyer ?? order.total_amount;
          const statusText = buyerRefundStatusText(order.status, order.refund_reason);
          const done = order.status === 'refunded';
          return (
            <li key={order.id} className="buyer-refund-orders__item purchase-card enterprise-card">
              <div className="buyer-refund-orders__thumb">
                {order.event_image_url ? (
                  <img
                    src={getFullImageUrl(order.event_image_url) || order.event_image_url}
                    alt=""
                    loading="lazy"
                    decoding="async"
                  />
                ) : (
                  <div className="row-thumbnail-placeholder" />
                )}
              </div>
              <div className="buyer-refund-orders__text">
                <div className="buyer-refund-orders__name">{order.event_name || 'אירוע'}</div>
                {order.event_date && (
                  <div className="buyer-refund-orders__meta">
                    {formatEventDateTimeWithLocality(order.event_date, {})}
                    {order.venue ? ` · ${order.venue}` : ''}
                  </div>
                )}
                <div className="buyer-refund-orders__meta">
                  הזמנה #{order.id}
                  {amount != null && amount !== '' && (
                    <>
                      {' · '}
                      <span dir="ltr">{currencySymbol(cur)}{formatAmountForCurrency(amount, cur)}</span>
                    </>
                  )}
                </div>
              </div>
              <span
                className={`buyer-refund-orders__status ${done ? 'buyer-refund-orders__status--done' : ''}`}
                data-testid={`refund-status-${order.id}`}
              >
                {statusText}
              </span>
            </li>
          );
        })}
      </ul>
      <p className="buyer-refund-orders__note">
        תקבלו החזר כספי מלא, ונעדכן אתכם במייל. שאלות?{' '}
        <a href={SUPPORT_WHATSAPP_URL} target="_blank" rel="noopener noreferrer">
          וואטסאפ <span dir="ltr">{SUPPORT_WHATSAPP_DISPLAY}</span>
        </a>
      </p>
    </section>
  );
}
