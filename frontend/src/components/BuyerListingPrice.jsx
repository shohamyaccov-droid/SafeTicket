import {
  buyerAllInFromTicket,
  currencySymbol,
  formatListingAmountForCurrency,
  getTicketBaseNumeric,
  resolveTicketCurrency,
} from '../utils/priceFormat';
import './BuyerListingPrice.css';

/**
 * Browse surfaces: face-value (base) price by default; fees appear in CheckoutModal.
 * Pass `serviceFeePercent` to show the checkout total per ticket (same
 * buyerChargeFromBase math as CheckoutModal) with a "כולל עמלה" label.
 */
/* eslint-disable-next-line react/prop-types */
const BuyerListingPrice = ({ ticket, compact = false, quantity = null, serviceFeePercent = null }) => {
  const currency = resolveTicketCurrency(ticket);
  const withFee = serviceFeePercent != null && Number.isFinite(Number(serviceFeePercent));
  const formatted = withFee
    ? buyerAllInFromTicket(ticket, Number(serviceFeePercent)).formattedTotal
    : formatListingAmountForCurrency(getTicketBaseNumeric(ticket), currency);
  const sym = currencySymbol(currency);

  const qty = quantity != null ? Number(quantity) : null;
  const qtyLabel =
    qty != null && qty > 0 ? `${qty} ${qty === 1 ? 'כרטיס' : 'כרטיסים'}` : null;

  return (
    <div className={`buyer-listing-price ${compact ? 'buyer-listing-price--compact' : ''}`}>
      {qtyLabel ? <div className="buyer-listing-price-qty">{qtyLabel}</div> : null}
      <div className="buyer-listing-price-main">
        <span>{sym}{formatted}</span>
        <span className="buyer-listing-price-per-ticket">לכרטיס</span>
      </div>
      {withFee ? <div className="buyer-listing-price-fee">כולל עמלה</div> : null}
    </div>
  );
};

export default BuyerListingPrice;
