import { useEffect } from 'react';
import {
  buyerAllInFromTicket,
  currencySymbol,
  formatListingAmountForCurrency,
  getTicketBaseNumeric,
  resolveTicketCurrency,
} from '../utils/priceFormat';
import EventTrustLine from './EventTrustLine';
import './EventMobileBuyBar.css';

/* eslint-disable react/prop-types -- project does not use PropTypes consistently */

/**
 * Mobile-only sticky checkout bar: price + לרכישה + one trust line.
 * With `serviceFeePercent` the price is the checkout total per ticket ("כולל עמלה");
 * without it, the listing base price. Hidden on desktop via CSS.
 * Parent should unmount when checkout/offer is open.
 */
export default function EventMobileBuyBar({
  ticket,
  remainingCount = null,
  busy = false,
  onBuy,
  serviceFeePercent = null,
}) {
  const active = Boolean(ticket);
  // Lets floating buttons (accessibility) lift above the bar. Display-only.
  useEffect(() => {
    if (!active || typeof document === 'undefined') return undefined;
    document.body.classList.add('has-buybar');
    return () => document.body.classList.remove('has-buybar');
  }, [active]);

  if (!ticket) return null;
  const currency = resolveTicketCurrency(ticket);
  const withFee = serviceFeePercent != null && Number.isFinite(Number(serviceFeePercent));
  const formatted = withFee
    ? buyerAllInFromTicket(ticket, Number(serviceFeePercent)).formattedTotal
    : formatListingAmountForCurrency(getTicketBaseNumeric(ticket), currency);
  const remaining = Number(remainingCount);
  const showScarcity = Number.isFinite(remaining) && remaining > 0 && remaining <= 3;
  const scarcityLabel =
    remaining === 1 ? 'נשאר כרטיס אחד בקבוצה הזו' : `נשארו ${remaining} כרטיסים בקבוצה הזו`;

  return (
    <div className="event-mobile-buy-bar" dir="rtl" role="region" aria-label="רכישה מהירה">
      <div className="event-mobile-buy-bar__price">
        <span className="event-mobile-buy-bar__line">
          <span className="event-mobile-buy-bar__from">
            {currencySymbol(currency)}{formatted}
          </span>
          {withFee ? <span className="event-mobile-buy-bar__fee">כולל עמלה</span> : null}
        </span>
        {showScarcity ? (
          <span className="event-mobile-buy-bar__scarcity">{scarcityLabel}</span>
        ) : null}
        <EventTrustLine onDark className="event-mobile-buy-bar__trust" />
      </div>
      <button
        type="button"
        className="event-mobile-buy-bar__cta"
        disabled={busy}
        onClick={onBuy}
      >
        {busy ? (
          <>
            מעביר לתשלום… <span className="button-spinner" aria-hidden />
          </>
        ) : (
          'לרכישה'
        )}
      </button>
    </div>
  );
}
