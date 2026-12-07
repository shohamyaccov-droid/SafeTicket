import { useState, useEffect, useRef } from 'react';
import { useBodyScrollLock } from '../hooks/useBodyScrollLock';
import {
  buyerChargeFromBase,
  formatOfferAmount,
  formatAmountForCurrency,
  currencySymbol,
} from '../utils/priceFormat';
import useBuyerServiceFeePercent from '../hooks/useBuyerServiceFeePercent';
import { formatEventDateTimeWithLocality } from '../utils/eventLocalTime';
import { getFullImageUrl } from '../utils/formatters';
import { getAcceptedCheckoutSecondsRemaining } from '../utils/offerTimer';
import BuyerIdentityInlineForm from './BuyerIdentityInlineForm';
import { buyerMissingPaymeFields } from '../utils/buyerPaymeIdentity';
import './NegotiationModal.css';

/**
 * NegotiationModal - Chat-thread style UI (Vinted/eBay/Grailed)
 * Header: Event name, date, ticket info
 * Body: Scrollable chat bubbles (user's offers left/blue, other party right/gray)
 * Footer: Counter input + Accept/Reject buttons
 */
const NegotiationModal = ({
  group,
  isSeller,
  user,
  onClose,
  onAccept,
  onReject,
  onCounter,
  acceptingOfferId,
  rejectingOfferId,
  counteringOfferId,
  offerExpirationTimers,
  countdownTimers,
  onCompletePurchase,
  getOfferRoundBadge,
  formatTimeRemaining,
  formatOfferExpiration,
  getResponsesLeft,
  isOfferPurchaseComplete,
  canCompletePurchase = true,
  onNeedProfileDetails = null,
}) => {
  useBodyScrollLock(true);
  const serviceFeePercent = useBuyerServiceFeePercent();
  const [counterAmount, setCounterAmount] = useState('');
  const bodyRef = useRef(null);
  const footerRef = useRef(null);
  const counterInputRef = useRef(null);

  const scrollFooterIntoView = () => {
    const el = footerRef.current;
    if (!el) return;
    window.requestAnimationFrame(() => {
      el.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    });
  };

  useEffect(() => {
    const vv = window.visualViewport;
    if (!vv) return undefined;
    const onResize = () => {
      if (
        footerRef.current &&
        counterInputRef.current &&
        document.activeElement === counterInputRef.current
      ) {
        scrollFooterIntoView();
      }
    };
    vv.addEventListener('resize', onResize);
    return () => vv.removeEventListener('resize', onResize);
  }, []);

  const ticketDetails = group?.ticketDetails || {};
  const offers = group?.offers || [];
  const latestPending = offers.find((o) => o.status === 'pending');
  const acceptedOfferRow = offers
    .filter((o) => o.status === 'accepted')
    .sort(
      (a, b) =>
        new Date(b.accepted_at || b.updated_at || b.created_at || 0) -
        new Date(a.accepted_at || a.updated_at || a.created_at || 0)
    )[0];
  const purchaseLocked =
    acceptedOfferRow &&
    (typeof isOfferPurchaseComplete === 'function'
      ? isOfferPurchaseComplete(acceptedOfferRow)
      : false);
  const checkoutSecondsLeft = acceptedOfferRow
    ? getAcceptedCheckoutSecondsRemaining(acceptedOfferRow, countdownTimers)
    : 0;
  const roundCount = latestPending?.offer_round_count ?? 0;
  const isRecipient = (roundCount % 2 === 0 && isSeller) || (roundCount === 1 && !isSeller);
  const canCounter = isRecipient && latestPending?.status === 'pending' && roundCount < 2;
  const showActions = isRecipient && latestPending?.status === 'pending';
  const responsesLeft = getResponsesLeft ? getResponsesLeft(roundCount) : Math.max(0, 2 - roundCount);

  // Sort offers by created_at for chat order (oldest first)
  const sortedOffers = [...offers].sort(
    (a, b) => new Date(a.created_at || 0) - new Date(b.created_at || 0)
  );

  const listingCurrency =
    latestPending?.currency ||
    acceptedOfferRow?.currency ||
    sortedOffers[0]?.currency ||
    ticketDetails?.currency ||
    'ILS';
  const curSym = currencySymbol(listingCurrency);

  useEffect(() => {
    if (bodyRef.current) {
      bodyRef.current.scrollTop = bodyRef.current.scrollHeight;
    }
  }, [offers]);

  const handleCounter = () => {
    if (latestPending && counterAmount) {
      onCounter(latestPending.id, counterAmount);
      setCounterAmount('');
    }
  };

  const isMyOffer = (offer) => {
    const round = offer.offer_round_count ?? 0;
    if (isSeller) return round === 1;
    return round === 0 || round === 2;
  };

  const pendingId = latestPending != null ? Number(latestPending.id) : null;
  const acceptInFlightForThisOffer =
    pendingId != null && acceptingOfferId != null && Number(acceptingOfferId) === pendingId;
  const rejectInFlightForThisOffer =
    pendingId != null && rejectingOfferId != null && Number(rejectingOfferId) === pendingId;
  const counterInFlightForThisOffer =
    pendingId != null && counteringOfferId != null && Number(counteringOfferId) === pendingId;
  const offerActionBusy =
    acceptInFlightForThisOffer || rejectInFlightForThisOffer || counterInFlightForThisOffer;

  return (
    <div className="negotiation-modal-overlay" onClick={onClose}>
      <div className="negotiation-modal" onClick={(e) => e.stopPropagation()}>
        <button type="button" className="negotiation-modal-close" onClick={onClose}>×</button>

        {/* Header */}
        <div className="negotiation-modal-header">
          <div className="negotiation-header-content">
            {ticketDetails?.event_image_url ? (
              <img
                src={getFullImageUrl(ticketDetails.event_image_url) || ticketDetails.event_image_url}
                alt=""
                className="negotiation-header-img"
                width={56}
                height={56}
                loading="lazy"
                decoding="async"
              />
            ) : (
              <div className="negotiation-header-placeholder" />
            )}
            <div>
              <h2 className="negotiation-header-title">{ticketDetails?.event_name || 'אירוע'}</h2>
              {ticketDetails?.event_date && (
                <p className="negotiation-header-date">
                  {formatEventDateTimeWithLocality(ticketDetails.event_date, ticketDetails)}
                </p>
              )}
              <p className="negotiation-header-sub">
                {isSeller ? `הצעות מ-${offers[0]?.buyer_username || 'קונה'}` : 'המשא ומתן שלך'}
              </p>
            </div>
          </div>
        </div>

        {/* Body - Chat Bubbles */}
        <div className="negotiation-modal-body" ref={bodyRef}>
          {sortedOffers.map((offer) => {
            const mine = isMyOffer(offer);
            const badge = getOfferRoundBadge(offer);
            return (
              <div
                key={offer.id}
                className={`negotiation-bubble ${mine ? 'bubble-mine' : 'bubble-theirs'}`}
              >
                <div className="bubble-content">
                  <span className="bubble-amount">{curSym}{formatOfferAmount(offer, listingCurrency)}</span>
                  {offer.quantity > 1 && (
                    <span className="bubble-qty">× {offer.quantity} כרטיסים</span>
                  )}
                  <span className="bubble-badge">{badge}</span>
                  {offer.status !== 'pending' && (
                    <span className={`bubble-status status-${offer.status}`}>
                      {offer.status === 'accepted' ? 'אושר' : offer.status === 'rejected' ? 'נדחה' : offer.status === 'countered' ? 'הוצע נגד' : offer.status}
                    </span>
                  )}
                </div>
              </div>
            );
          })}
        </div>

        {/* Footer — ref + keyboard-safe scroll on mobile */}
        <div className="negotiation-modal-footer" ref={footerRef}>
          {acceptedOfferRow && (
            <div className="negotiation-footer-accepted">
              {purchaseLocked ? (
                <span
                  className="purchase-success-badge"
                  style={{
                    display: 'inline-block',
                    padding: '10px 16px',
                    borderRadius: '10px',
                    background: 'linear-gradient(135deg, #10b981 0%, #059669 100%)',
                    color: '#fff',
                    fontWeight: 600,
                  }}
                >
                  נרכש בהצלחה
                </span>
              ) : !isSeller && checkoutSecondsLeft > 0 ? (
                <>
                  <span className="countdown-text">
                    נותרו{' '}
                    {formatTimeRemaining(checkoutSecondsLeft)}
                  </span>
                  {!canCompletePurchase && (
                    <div className="negotiation-profile-hint">
                      <BuyerIdentityInlineForm
                        user={user}
                        missingFields={buyerMissingPaymeFields(user)}
                        submitLabel="שמור והמשך לתשלום"
                        onSaved={async () => {
                          await onNeedProfileDetails?.({ saved: true });
                          onCompletePurchase(acceptedOfferRow);
                        }}
                      />
                    </div>
                  )}
                  <button
                    type="button"
                    className="primary-button negotiation-action-btn"
                    data-e2e="negotiation-complete-purchase"
                    onClick={() => onCompletePurchase(acceptedOfferRow)}
                    disabled={checkoutSecondsLeft <= 0 || !canCompletePurchase}
                    title={
                      canCompletePurchase
                        ? undefined
                        : 'יש להשלים שם מלא ומספר טלפון'
                    }
                  >
                    השלם רכישה
                  </button>
                </>
              ) : !isSeller ? (
                <span className="expired-text">זמן התשלום פג</span>
              ) : (
                <span className="countdown-text" style={{ opacity: 0.9 }}>
                  {checkoutSecondsLeft > 0
                    ? `הקונה יכול להשלים תשלום בזמן: ${formatTimeRemaining(checkoutSecondsLeft)}`
                    : 'חלון התשלום נסגר — לא הושלמה רכישה'}
                </span>
              )}
            </div>
          )}
          {showActions && (
            <>
              {latestPending && formatOfferExpiration && (
                <div className="negotiation-footer-timer">
                  {formatOfferExpiration(latestPending)}
                </div>
              )}
              <div className="negotiation-footer-actions">
                <button
                  type="button"
                  className="accept-button negotiation-action-btn"
                  data-e2e="negotiation-accept-offer"
                  onClick={() => onAccept(Number(latestPending.id))}
                  disabled={offerActionBusy}
                >
                  {acceptInFlightForThisOffer ? (
                    <>
                      מאשר… <span className="button-spinner" aria-hidden />
                    </>
                  ) : (
                    'אישור'
                  )}
                </button>
                <button
                  type="button"
                  className="reject-button negotiation-action-btn"
                  onClick={() => onReject(latestPending.id)}
                  disabled={
                    offerActionBusy
                  }
                >
                  {rejectInFlightForThisOffer ? (
                    <>
                      דוחה… <span className="button-spinner" aria-hidden />
                    </>
                  ) : (
                    'דחייה'
                  )}
                </button>
              </div>
              {(canCounter || (roundCount >= 2 && responsesLeft === 0)) && (
                <div className="negotiation-footer-counter">
                  <div className="negotiation-attempt-counter">
                    {responsesLeft > 0
                      ? `נותרו ${responsesLeft} מתוך 2 תגובות`
                      : 'הגעת למגבלת התגובות'}
                  </div>
                  {canCounter && (
                    <>
                      <input
                        ref={counterInputRef}
                        type="number"
                        className="negotiation-counter-input"
                        value={counterAmount}
                        onChange={(e) => setCounterAmount(e.target.value)}
                        onFocus={scrollFooterIntoView}
                        placeholder="הכנס סכום"
                        min="0"
                        step="0.01"
                        dir="ltr"
                        enterKeyHint="done"
                      />
                      {/* PRIVACY: Only show fee preview to BUYER (isSeller=false) */}
                      {!isSeller && parseFloat(counterAmount) > 0 && (
                        <span className="counter-total-preview">
                          סה״כ לתשלום: {curSym}{formatAmountForCurrency(buyerChargeFromBase(parseFloat(counterAmount), serviceFeePercent).totalAmount, listingCurrency)}
                        </span>
                      )}
                      <button
                        type="button"
                        className="primary-button negotiation-action-btn"
                        data-e2e="negotiation-send-counter"
                        onClick={handleCounter}
                        disabled={
                          !counterAmount ||
                          responsesLeft <= 0 ||
                          offerActionBusy
                        }
                      >
                        {counterInFlightForThisOffer ? (
                          <>
                            שולח… <span className="button-spinner" aria-hidden />
                          </>
                        ) : (
                          'שלח הצעת נגד'
                        )}
                      </button>
                    </>
                  )}
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
};

export default NegotiationModal;
