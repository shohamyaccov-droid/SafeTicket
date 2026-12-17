import { useState, useEffect, useRef, useMemo } from 'react';
import { useBodyScrollLock } from '../hooks/useBodyScrollLock';
import useFocusScrollIntoView from '../hooks/useFocusScrollIntoView';
import useVisualViewportInset from '../hooks/useVisualViewportInset';
import { createPortal } from 'react-dom';
import { useNavigate } from 'react-router-dom';
import { authAPI, orderAPI, paymentAPI, ticketAPI, ensureCsrfToken, getEffectiveBearerAccess, syncAxiosDefaultAuthHeader, notifySessionExpired, refreshAccessToken } from '../services/api';
import {
  buyerChargeFromBase,
  buyerChargeFromBaseWithAffiliateCoupon,
  buyerChargeFromBaseWithFixedCoupon,
  resolveTicketCurrency,
  currencySymbol,
  formatAmountForCurrency,
  getTicketBaseNumeric,
  getTicketPrice,
  formatPrice,
} from '../utils/priceFormat';
import { toastError, toastSuccess } from '../utils/toast';
import { Analytics } from '../utils/analytics';
import { downloadTicketFromAxiosBlob, ticketFileMimeFromAxiosHeaders } from '../utils/ticketDownload';
import {
  AFFILIATE_BUYER_DISCOUNT_PERCENT,
  AFFILIATE_COMMISSION_PERCENT,
  AFFILIATE_PLATFORM_NET_PERCENT,
  BUYER_FEE_PERCENT_WITH_COUPON,
  BUYER_SERVICE_FEE_PERCENT,
} from '../constants/pricing';
import { usePricingSettings } from '../hooks/useBuyerServiceFeePercent';
import { formatBuyerFeePercent } from '../services/pricingSettings';
import CheckoutLegalAcceptance, {
  validateLegalAcceptance,
} from './CheckoutLegalAcceptance';
import MarketingConsentCheckbox from './MarketingConsentCheckbox';
import ShabbatModal from './ShabbatModal';
import BuyerIdentityInlineForm from './BuyerIdentityInlineForm';
import BuyerTrustLine from './BuyerTrustLine';
import CheckoutBuyerProtection, { CheckoutEscrowNote, CheckoutDecisionStrip } from './CheckoutBuyerProtection';
import { apiErrorMessageHe } from '../utils/apiErrors';
import CheckoutSecureBadges from './CheckoutSecureBadges';
import { buyerMissingPaymeFields } from '../utils/buyerPaymeIdentity';
import { isGuestContactComplete, validateGuestContact as sharedValidateGuestContact } from '../utils/contactValidation';
import { isCheckoutAuthSessionFailure } from '../utils/checkoutAuth';
import {
  extractPaymentDeadline,
  paymeDeadlineNotice,
  remainingSecondsToDeadline,
} from '../utils/paymentDeadline';
import { guestCanReserveCart, isGuestEmailRequiredError, stashPaymePendingOrder, stashOrderAccessToken, readOrderAccessToken, stashGuestOrderToken, readGuestOrderToken, readAnyGuestOrderToken, clearPaymePendingOrder } from '../utils/checkoutGuest';
import { getOrCreateCartToken, holdTimerLabel } from '../utils/cartToken';
import { pickBuyableListingTicket } from '../utils/ticketAvailability';
import {
  CART_HOLD_SECONDS,
  PAYMENT_HOLD_SECONDS,
  remainingSecondsUntil,
} from '../utils/ticketLock';
import {
  closePaymeTab,
  isCancelledOrderStatus,
  isPaidOrderStatus,
  navigatePaymeTab,
  openBlankPaymeTab,
  openPaymeCheckoutTab,
  PAYME_WAIT_POLL_MS,
  shouldUsePaymeCheckout,
} from '../utils/paymeCheckout';
import { useAuth } from '../context/AuthContext';
import { useAuthModal } from '../context/AuthModalContext';
import './CheckoutModal.css';

/** Buy Now: server cart hold (see TicketViewSet reserve). Negotiation: post-accept checkout window. */
const CART_RESERVE_SECONDS = CART_HOLD_SECONDS;
const OFFER_CHECKOUT_FALLBACK_SECONDS = 24 * 60 * 60;

function portalCheckoutRoot(node) {
  if (typeof document === 'undefined') return null;
  return createPortal(node, document.body);
}

/** Django CSRF / generic HTML error pages — never show raw HTML in toasts (especially on mobile). */
const CHECKOUT_CSRF_HTML_MESSAGE =
  'שגיאת אבטחה בתקשורת. אנא רענן את העמוד ונסה שוב.';

function responseDataLooksLikeHtml(data) {
  if (typeof data !== 'string' || !data.length) return false;
  const head = data.slice(0, 800).toLowerCase();
  return (
    head.includes('<html') ||
    head.includes('<!doctype') ||
    head.includes('<body') ||
    head.includes('body {') ||
    head.includes('csrf verification failed') ||
    (head.includes('forbidden') && head.includes('403'))
  );
}

function formatCheckoutBackendError(err) {
  if (
    err?.code === 'ECONNABORTED' ||
    err?.code === 'ERR_NETWORK' ||
    err?.code === 'ERR_CANCELED'
  ) {
    return 'יש בעיית חיבור לשרת. בדקו את האינטרנט ונסו שוב.';
  }
  const data = err?.response?.data;
  const status = err?.response?.status;
  if (data == null || data === '') {
    return err?.message ? String(err.message) : '';
  }
  if (typeof data === 'string') {
    if (responseDataLooksLikeHtml(data) || (status === 403 && /csrf|forbidden/i.test(data))) {
      return CHECKOUT_CSRF_HTML_MESSAGE;
    }
    const stripped = data.replace(/<[^>]+>/g, '').trim();
    if (responseDataLooksLikeHtml(stripped) || (status === 403 && /csrf verification failed/i.test(stripped))) {
      return CHECKOUT_CSRF_HTML_MESSAGE;
    }
    return stripped.slice(0, 600);
  }
  const d = data.detail ?? data.error ?? data.message;
  if (typeof d === 'string') return d;
  if (Array.isArray(d)) {
    return d
      .map((x) => (typeof x === 'string' ? x : JSON.stringify(x)))
      .join('; ');
  }
  if (d && typeof d === 'object') {
    try {
      return JSON.stringify(d);
    } catch {
      return err?.message || '';
    }
  }
  try {
    return JSON.stringify(data);
  } catch {
    return err?.message || '';
  }
}

function toFriendlyCheckoutMessage(detail) {
  const text = String(detail || '').trim();
  if (!text) return 'לא הצלחנו להשלים את הפעולה כרגע. נסו שוב בעוד רגע.';
  if (/בצאת שבת|שבת|SHABBAT/i.test(text)) {
    return 'בצאת שבת תתחדש האפשרות לתשלום';
  }
  if (/csrf verification failed|csrf/i.test(text)) return CHECKOUT_CSRF_HTML_MESSAGE;
  if (/authentication credentials were not provided|not authenticated|unauthorized/i.test(text)) {
    return 'החיבור שלך פג תוקף. אנא התחבר מחדש.';
  }
  // Do NOT map bare "forbidden"/403 here — Safari CSRF and PayMe ownership checks
  // return 403 while the session is still valid.
  if (/amount mismatch|invalid total|does not match/i.test(text)) {
    return 'סכום התשלום לא תואם להצעה. רעננו את העמוד ונסו שוב.';
  }
  if (/ineligible offer|invalid offer|offer for checkout|הצעה זו פגה/i.test(text)) {
    return 'ההצעה אינה זמינה לתשלום כרגע. רעננו את הדף או בקשו הצעה חדשה.';
  }
  if (/no longer available|not available|sold|נמכר|אינו זמין/i.test(text)) {
    return 'הכרטיס כבר לא זמין. רעננו את הרשימה ובחרו כרטיס אחר.';
  }
  if (/held_by_other|held by another|someone else|reserved|locked|שמור כרגע|בעגלה של מישהו אחר/i.test(text)) {
    return 'הכרטיס שמור כרגע על ידי רוכש אחר. נסו שוב בעוד כמה דקות.';
  }
  if (/buyer (name|phone) is required|phone is required|name is required|missing_buyer/i.test(text)) {
    return 'MISSING_BUYER_IDENTITY';
  }
  if (/guest_email_required|נדרש אימייל כדי לשמור/.test(text)) {
    return 'GUEST_EMAIL_REQUIRED';
  }
  if (/payment failed|payment error|could not process payment|payment provider/i.test(text)) {
    return 'התשלום לא הושלם. בדקו את פרטי התשלום ונסו שוב.';
  }
  if (/timeout|network|failed to fetch|econnaborted|err_network|err_canceled/i.test(text)) {
    return 'יש בעיית חיבור לשרת. בדקו את האינטרנט ונסו שוב.';
  }
  if (/insufficient_inventory|not enough tickets|order quantity must match|invalid quantity|אין מספיק כרטיסים/i.test(text)) {
    return 'הכמות שנבחרה אינה זמינה כרגע. עדכנו כמות ונסו שוב.';
  }
  // Avoid matching Hebrew "כמות" in unrelated copy — only English quantity field errors.
  if (/(^|[^a-z])quantity([^a-z]|$)/i.test(text) && !/invalid or ineligible/i.test(text)) {
    return 'הכמות שנבחרה אינה זמינה כרגע. עדכנו כמות ונסו שוב.';
  }
  return text;
}

function validateGuestContact({ email, phone }) {
  return sharedValidateGuestContact({ email, phone });
}

/** Pre-production mock gateway: digits-only PAN length 13–19; no Luhn (e.g. 1111111111111111 allowed). */
function validateMockPaymentFields(form) {
  const name = String(form.cardholderName || '').trim();
  if (name.length < 2) return 'נא להזין שם בעל כרטיס';
  const rawCard = String(form.cardNumber || '').replace(/\s/g, '');
  if (!/^\d{13,19}$/.test(rawCard)) return 'מספר כרטיס אשראי לא תקין';
  const expRaw = String(form.expiryDate || '').replace(/\D/g, '');
  if (expRaw.length !== 4) return 'תאריך תפוגה בפורמט MM/YY';
  const mm = parseInt(expRaw.slice(0, 2), 10);
  const yy = parseInt(expRaw.slice(2, 4), 10);
  if (mm < 1 || mm > 12) return 'חודש לא תקין';
  const now = new Date();
  const yFull = 2000 + yy;
  const curY = now.getFullYear();
  const curM = now.getMonth() + 1;
  if (yFull < curY || (yFull === curY && mm < curM)) return 'תוקף הכרטיס בעבר';
  const cvv = String(form.cvv || '').replace(/\D/g, '');
  if (!/^\d{3,4}$/.test(cvv)) return 'CVV לא תקין';
  return null;
}

const normalizeSplitType = (rawSplitType) => {
  if (!rawSplitType) return 'any';
  const str = String(rawSplitType).trim().toLowerCase();
  if (str.includes('זוגות') || str.includes('pairs')) return 'pairs';
  if (str.includes('הכל') || str.includes('all')) return 'all';
  return 'any';
};

function coerceCheckoutQuantity(value, fallback = 1) {
  const n = typeof value === 'number' ? value : parseInt(String(value ?? ''), 10);
  if (!Number.isFinite(n) || n < 1) return fallback;
  return Math.min(10, Math.floor(n));
}

function stopCheckoutModalEvent(e) {
  e.stopPropagation();
}

/**
 * Isolated coupon field: never bubbles to the overlay dismiss handler, and Enter
 * applies the coupon instead of submitting the checkout/payment form.
 */
function CheckoutCouponField({
  inputId,
  couponInput,
  setCouponInput,
  appliedCoupon,
  couponBusy,
  couponError,
  onApply,
  onClear,
}) {
  const handleSubmit = (e) => {
    e.preventDefault();
    e.stopPropagation();
    void onApply();
  };

  const handleInputKeyDown = (e) => {
    e.stopPropagation();
    if (e.key === 'Enter') {
      e.preventDefault();
      void onApply();
    }
  };

  return (
    <form
      className="checkout-coupon-box"
      dir="rtl"
      noValidate
      onSubmit={handleSubmit}
      onMouseDown={stopCheckoutModalEvent}
      onPointerDown={stopCheckoutModalEvent}
      onClick={stopCheckoutModalEvent}
    >
      <label htmlFor={inputId} className="checkout-coupon-label">
        יש לך קוד קופון?
      </label>
      <div className="checkout-coupon-row">
        <input
          id={inputId}
          type="text"
          value={couponInput}
          onChange={(e) => {
            e.stopPropagation();
            setCouponInput(e.target.value);
          }}
          onKeyDown={handleInputKeyDown}
          onMouseDown={stopCheckoutModalEvent}
          onPointerDown={stopCheckoutModalEvent}
          onClick={stopCheckoutModalEvent}
          placeholder="הזן קוד קופון"
          disabled={Boolean(appliedCoupon) || couponBusy}
          autoComplete="off"
          dir="ltr"
        />
        {appliedCoupon ? (
          <button type="button" className="checkout-coupon-btn" onClick={onClear}>
            הסר
          </button>
        ) : (
          <button
            type="button"
            className="checkout-coupon-btn"
            onClick={(e) => {
              e.preventDefault();
              e.stopPropagation();
              void onApply();
            }}
            disabled={couponBusy}
          >
            {couponBusy ? 'בודק…' : 'הפעל'}
          </button>
        )}
      </div>
      {couponError ? <p className="checkout-coupon-error" role="alert">{couponError}</p> : null}
      {appliedCoupon ? (
        <p className="checkout-coupon-ok">
          הקופון הופעל בהצלחה — המחיר הכולל עודכן.
        </p>
      ) : null}
    </form>
  );
}

const CheckoutModal = ({ ticket, ticketGroup, user, quantity: initialQuantity = 1, onClose, acceptedOffer = null, splitType: splitTypeOverride = null, onErrorToParent = null, autoStartPayme = false }) => {
  useBodyScrollLock(true);
  useFocusScrollIntoView(true);
  useVisualViewportInset(true);
  const { refreshProfile } = useAuth();
  const { openLogin, openRegister } = useAuthModal();
  const [step, setStep] = useState('info'); // 'info', 'payment', 'success'
  const [quantity, setQuantity] = useState(() => coerceCheckoutQuantity(initialQuantity, 1));
  const [guestForm, setGuestForm] = useState({
    firstName: '',
    lastName: '',
    email: '',
    phone: '',
  });
  const [identityOverride, setIdentityOverride] = useState(null);
  const identityOverrideRef = useRef(null);
  const [showIdentityForm, setShowIdentityForm] = useState(false);
  const [retryPayAfterIdentity, setRetryPayAfterIdentity] = useState(false);
  const [paymentForm, setPaymentForm] = useState({
    cardNumber: '',
    expiryDate: '',
    cvv: '',
    cardholderName: '',
  });
  const [loading, setLoading] = useState(false);
  const [infoStepBusy, setInfoStepBusy] = useState(false);
  const infoStepBusyRef = useRef(false);
  const [pdfDownloadBusyId, setPdfDownloadBusyId] = useState(null);
  /** 'idle' | 'creating_order' | 'confirming_payment' | 'redirecting' — shown while pending_payment → paid / Payme */
  const [paymentPhase, setPaymentPhase] = useState('idle');
  const [error, setError] = useState('');
  const [orderId, setOrderId] = useState(null);
  const [orderData, setOrderData] = useState(null);
  const [pdfUrl, setPdfUrl] = useState(null);
  const [timeRemaining, setTimeRemaining] = useState(CART_RESERVE_SECONDS);
  /** Initial budget for progress bar (reservation / offer checkout window). */
  const timerBudgetRef = useRef(CART_RESERVE_SECONDS);
  /** Buy Now: true only after /reserve succeeds so the 2m clock runs on info + payment. */
  const [reservationActive, setReservationActive] = useState(false);
  const [reservationInitializing, setReservationInitializing] = useState(false);
  const [paidAmounts, setPaidAmounts] = useState(null); // Store actual paid amounts: { baseAmount, serviceFee, totalAmount }
  const [checkoutSucceeded, setCheckoutSucceeded] = useState(false); // Completed purchase — never return to payment for this session
  const [couponInput, setCouponInput] = useState('');
  const [appliedCoupon, setAppliedCoupon] = useState(null); // server preview payload
  const [couponBusy, setCouponBusy] = useState(false);
  const [couponError, setCouponError] = useState('');
  const [legalAccepted, setLegalAccepted] = useState(() => Boolean(autoStartPayme && user));
  const [legalError, setLegalError] = useState('');
  const [agreedToMarketing, setAgreedToMarketing] = useState(false);
  const [shabbatOpen, setShabbatOpen] = useState(false);
  const [shabbatHavdalah, setShabbatHavdalah] = useState(null);
  const [shabbatMessage, setShabbatMessage] = useState('בצאת שבת תתחדש האפשרות לתשלום');
  const liveFees = usePricingSettings();
  const feeConfig = {
    serviceFeePercent: liveFees.serviceFeePercent ?? BUYER_SERVICE_FEE_PERCENT,
    feeWithCouponPercent: liveFees.feeWithCouponPercent ?? BUYER_FEE_PERCENT_WITH_COUPON,
    discountPercent: liveFees.discountPercent ?? AFFILIATE_BUYER_DISCOUNT_PERCENT,
    affiliatePercent: liveFees.affiliatePercent ?? AFFILIATE_COMMISSION_PERCENT,
    platformNetPercent: liveFees.platformNetPercent ?? AFFILIATE_PLATFORM_NET_PERCENT,
  };
  const couponApplyLockRef = useRef(false);
  /** True only when pointerdown started on the dimmed overlay itself (not modal content). */
  const overlayDismissFromBackdropRef = useRef(false);
  const timerRef = useRef(null);
  const reservationRef = useRef(false); // Track if reservation was made
  const reserveInFlightRef = useRef(false);
  const reserveGenerationRef = useRef(0);
  const transactionCompleteRef = useRef(false); // Prevents timer/cleanup from reverting UI after successful order
  const paymentSubmittingRef = useRef(false); // Pause reservation timer while payment API runs
  /**
   * True once the buyer starts checkout / PayMe (incl. Apple Pay sheet).
   * Must block reservation release: iOS Apple Pay + PayMe redirect fire pagehide/blur/unmount
   * which previously unlocked inventory mid-payment.
   */
  const isProcessingPaymentRef = useRef(false);
  /** True after PayMe opens in a new tab — X/cancel must unlock; the 10m payment timer keeps ticking. */
  const awaitingPaymeRef = useRef(false);
  const [awaitingPayme, setAwaitingPayme] = useState(false);
  const holdExpiredRef = useRef(false);
  /** Server-authoritative payment deadline: { deadlineMs, offsetMs } (offset = server_now - Date.now()). */
  const paymentDeadlineRef = useRef(null);
  const [paymeDeadlineMs, setPaymeDeadlineMs] = useState(null);
  const paymeExpiredRef = useRef(false);
  const [paymeExpired, setPaymeExpired] = useState(false);
  /** Lets focus/visibility handlers trigger an immediate order_payment_status check. */
  const paymeCheckNowRef = useRef(async () => {});
  const [pendingPaymeOrderId, setPendingPaymeOrderId] = useState(null);
  const [paymeSaleUrl, setPaymeSaleUrl] = useState('');
  const [paymeRedirectSeconds, setPaymeRedirectSeconds] = useState(5);
  const pendingPaymeOrderIdRef = useRef(null);
  const paymeConfirmTokenRef = useRef('');
  const paymeSaleUrlRef = useRef('');
  const paymeTabRef = useRef(null);
  const paymePollTimerRef = useRef(null);
  const paymeRedirectTimerRef = useRef(null);
  const paymeRedirectStartedRef = useRef(false);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;
  /** True while Close/X is releasing the hold — in-flight reserve must unlock when it lands. */
  const checkoutClosingRef = useRef(false);
  /** Synchronous snapshot so success UI never waits on PDF download or lost React state */
  const successSnapshotRef = useRef(null);
  const navigate = useNavigate();
  const navigateRef = useRef(navigate);
  navigateRef.current = navigate;
  /** Production builds always use PayMe. Local Vite DEV may opt in via VITE_USE_PAYME. */
  const usePayme = shouldUsePaymeCheckout();
  /** Mock/simulate checkout UI — Vite DEV only (never hostname-based; prod builds must not expose this). */
  const isLocalDev = import.meta.env.DEV === true;
  const stepRef = useRef(step);
  stepRef.current = step;
  const guestEmailRef = useRef('');
  const cartTokenRef = useRef(getOrCreateCartToken());
  useEffect(() => {
    guestEmailRef.current = (guestForm.email || '').trim();
  }, [guestForm.email]);
  const checkoutTicket = pickBuyableListingTicket(ticketGroup) || ticket;
  const ticketIdRef = useRef(checkoutTicket?.id);
  ticketIdRef.current = checkoutTicket?.id;
  const userRef = useRef(user);
  userRef.current = user;
  const skipCartReserveRef = useRef(false);

  useEffect(() => {
    // Keep mount effect for future diagnostics without noisy console logs in production.
  }, [ticket, ticketGroup]);

  // Get locked quantity from accepted offer if it exists (accepted_at = server truth after accept)
  const isNegotiatedPrice =
    acceptedOffer &&
    (acceptedOffer.status === 'accepted' || acceptedOffer.accepted_at != null);
  /**
   * Accepted offers do NOT exclusively lock inventory. Proceed to Payment uses the same
   * two-stage cart reservation as buy-now so the listing stays visible until checkout starts.
   */
  const skipCartReserveForNegotiatedOffer = false;
  skipCartReserveRef.current = skipCartReserveForNegotiatedOffer;
  const offerQtyParsed = acceptedOffer?.quantity != null
    ? parseInt(String(acceptedOffer.quantity), 10)
    : NaN;
  const lockedQuantity =
    isNegotiatedPrice && Number.isFinite(offerQtyParsed) && offerQtyParsed > 0
      ? offerQtyParsed
      : null;
  const checkoutTicketIdRef = useRef(null);
  useEffect(() => {
    const tid = checkoutTicket?.id || ticket?.id;
    if (tid == null) return;
    const tidChanged = checkoutTicketIdRef.current !== tid;
    if (tidChanged) {
      checkoutTicketIdRef.current = tid;
    }
    if (tidChanged) {
      timerBudgetRef.current = CART_RESERVE_SECONDS;
      setTimeRemaining(CART_RESERVE_SECONDS);
      setReservationActive(false);
      holdExpiredRef.current = false;
      paymentDeadlineRef.current = null;
      paymeExpiredRef.current = false;
      setPaymeExpired(false);
      setPaymeDeadlineMs(null);
    }
  }, [ticket?.id, checkoutTicket?.id]);
  
  // Get available quantity - if locked quantity exists, use that; otherwise use ticket/group quantity
  const seatAvail = parseInt(
    String(ticketGroup?.available_count ?? ticket?.available_quantity ?? 1),
    10,
  );
  const availableQuantity = lockedQuantity
    || (Number.isFinite(seatAvail) && seatAvail > 0 ? seatAvail : 1);

  const internalSplitTypeRaw =
    (ticketGroup?.tickets && ticketGroup.tickets[0]?.split_type) ||
    ticketGroup?.split_type ||
    ticket?.split_type ||
    null;
  const splitType = splitTypeOverride || normalizeSplitType(internalSplitTypeRaw);

  const buildQuantityOptions = () => {
    const max = availableQuantity;
    if (!max || max < 1) return [1];
    if (lockedQuantity) {
      const qty = typeof lockedQuantity === 'number' ? lockedQuantity : parseInt(lockedQuantity, 10);
      return !isNaN(qty) && qty > 0 ? [qty] : [1];
    }
    if (splitType === 'all') {
      return [max];
    }
    if (splitType === 'pairs') {
      const options = [];
      for (let i = 2; i <= max; i += 2) {
        options.push(i);
      }
      // Fallback: if no even options (e.g., max === 1), allow max
      return options.length ? options : [max];
    }
    const options = [];
    for (let i = 1; i <= max; i += 1) {
      options.push(i);
    }
    return options;
  };

  const quantityOptions = buildQuantityOptions();

  // Seat Transparency: allocated seats for selected quantity (from first N tickets, sorted by id)
  const allocatedSeatsText = (() => {
    const tickets = ticketGroup?.tickets || [];
    if (!tickets.length || quantity < 1) return null;
    const sorted = [...tickets].sort((a, b) => (a.id || 0) - (b.id || 0));
    const sliced = sorted.slice(0, quantity);
    const seats = sliced
      .map((t) => {
        const seat = t.seat_number ?? t.seat_numbers ?? '';
        const row = t.row_number ?? t.row ?? '';
        if (row && seat) return `שורה ${row} כיסא ${seat}`;
        if (seat) return String(seat);
        if (row) return `שורה ${row}`;
        return null;
      })
      .filter(Boolean);
    if (!seats.length) return null;
    return seats.join(', ');
  })();

  const checkoutCurrency = useMemo(() => {
    if (orderData?.currency) return String(orderData.currency).toUpperCase();
    if (acceptedOffer?.currency) return String(acceptedOffer.currency).toUpperCase();
    return resolveTicketCurrency(ticket);
  }, [orderData?.currency, acceptedOffer?.currency, ticket]);

  const curSym = currencySymbol(checkoutCurrency);

  // Listing unit base in event currency (ILS often integer in API; GBP/EUR allow decimals)
  const listUnitFace = getTicketBaseNumeric(ticket);
  const offerBaseAmountStr = isNegotiatedPrice && acceptedOffer?.amount != null ? String(acceptedOffer.amount) : null;
  const negotiatedQty = lockedQuantity || initialQuantity || 1;
  const negotiatedBaseTotal = offerBaseAmountStr != null ? parseFloat(offerBaseAmountStr) : null;
  const negotiatedUnitBase = negotiatedBaseTotal != null && negotiatedQty > 0 ? negotiatedBaseTotal / negotiatedQty : null;
  const basePriceNum = negotiatedUnitBase != null ? negotiatedUnitBase : listUnitFace;
  const listBaseSubtotalShekels =
    !isNegotiatedPrice && listUnitFace > 0 ? listUnitFace * quantity : 0;
  const chargeFn = appliedCoupon
    ? appliedCoupon.discount_type === 'fixed'
      ? (base) => buyerChargeFromBaseWithFixedCoupon(
          base,
          appliedCoupon.fixed_discount_amount,
          feeConfig.serviceFeePercent,
        )
      : (base) => buyerChargeFromBaseWithAffiliateCoupon(base, {
          feeWithCouponPercent: feeConfig.feeWithCouponPercent,
          discountPercent: feeConfig.discountPercent,
          affiliatePercent: feeConfig.affiliatePercent,
          platformNetPercent: feeConfig.platformNetPercent,
        })
    : (base) => buyerChargeFromBase(base, feeConfig.serviceFeePercent);
  const negotiatedBundleBreakdown =
    isNegotiatedPrice && negotiatedBaseTotal != null && negotiatedBaseTotal > 0
      ? chargeFn(negotiatedBaseTotal)
      : null;
  const listBreakdown =
    !isNegotiatedPrice && listBaseSubtotalShekels > 0 ? chargeFn(listBaseSubtotalShekels) : null;
  const unitDisplayPrice =
    !isNaN(basePriceNum) && basePriceNum > 0 ? chargeFn(basePriceNum).totalAmount : 0;
  const effectivePrice = String(negotiatedBaseTotal != null ? negotiatedBaseTotal : listUnitFace);
  const effectiveUnitPrice = negotiatedUnitBase != null ? negotiatedUnitBase : listUnitFace;
  const unitPriceForDisplay = unitDisplayPrice;
  const standardReceiptBaseTotal = listBreakdown?.baseAmount ?? 0;
  const standardReceiptTotalPay = listBreakdown?.totalAmount ?? 0;
  const checkoutBaseForCoupon =
    isNegotiatedPrice && negotiatedBaseTotal != null && negotiatedBaseTotal > 0
      ? negotiatedBaseTotal
      : listBaseSubtotalShekels;
  const grossServiceFee =
    checkoutBaseForCoupon > 0
      ? buyerChargeFromBase(checkoutBaseForCoupon, feeConfig.serviceFeePercent).serviceFee
      : 0;
  const feePercentLabel = formatBuyerFeePercent(feeConfig.serviceFeePercent);

  // Update quantity when initialQuantity prop changes
  useEffect(() => {
    // If there's a locked quantity from accepted offer, use that
    if (lockedQuantity) {
      const qty = coerceCheckoutQuantity(lockedQuantity, 1);
      setQuantity(qty);
    } else if (splitType === 'all') {
      // Strongly enforce: must buy all
      setQuantity(coerceCheckoutQuantity(availableQuantity, 1));
    } else {
      const options = buildQuantityOptions();
      let defaultQty = coerceCheckoutQuantity(initialQuantity, options[0] || 1);
      if (!options.includes(defaultQty)) {
        defaultQty = options[0] || 1;
      }
      setQuantity(defaultQty);
    }
  }, [initialQuantity, availableQuantity, lockedQuantity, splitType]);

  // Handle quantity change with validation (always store a number — mobile <select> yields strings)
  const handleQuantityChange = (e) => {
    const newQuantity = coerceCheckoutQuantity(e.target.value, NaN);
    if (!Number.isFinite(newQuantity)) return;

    if (!quantityOptions.includes(newQuantity)) {
      if (splitType === 'all') {
        setError('יש לרכוש את כל הכרטיסים יחד');
      } else if (splitType === 'pairs') {
        setError('ניתן לרכוש כרטיסים בזוגות בלבד');
      } else {
        setError(`ניתן לבחור עד ${availableQuantity} כרטיסים בלבד`);
      }
      return;
    }

    setQuantity(newQuantity);
    setError(''); // Clear any previous errors
  };

  const handleGuestChange = (e) => {
    if (e.target.name === 'email') {
      guestEmailRef.current = (e.target.value || '').trim();
    }
    setGuestForm({
      ...guestForm,
      [e.target.name]: e.target.value,
    });
  };

  const handlePaymentChange = (e) => {
    let value = e.target.value;
    
    // Format card number with spaces (LTR format for numbers)
    if (e.target.name === 'cardNumber') {
      // Remove all spaces first, then add them back in groups of 4
      value = value.replace(/\s/g, '').replace(/(.{4})/g, '$1 ').trim();
      if (value.length > 19) return; // Max 16 digits + 3 spaces = 19 chars
    }
    
    // Format expiry date (MM/YY format - standard format)
    if (e.target.name === 'expiryDate') {
      // Remove all non-digits
      value = value.replace(/\D/g, '');
      // Add slash after 2 digits
      if (value.length >= 2) {
        value = value.substring(0, 2) + '/' + value.substring(2, 4);
      }
      if (value.length > 5) return; // MM/YY = 5 chars max
    }
    
    // CVV - only numbers, max 3-4 digits
    if (e.target.name === 'cvv') {
      value = value.replace(/\D/g, '');
      if (value.length > 4) return;
    }
    
    setPaymentForm({
      ...paymentForm,
      [e.target.name]: value,
    });
  };

  const handleInfoSubmit = async (e) => {
    e.preventDefault();
    if (infoStepBusyRef.current || infoStepBusy || paymentSubmittingRef.current || loading) return;
    infoStepBusyRef.current = true;
    setInfoStepBusy(true);
    setError('');
    try {
      const q = coerceCheckoutQuantity(quantity, NaN);
      const availNum = coerceCheckoutQuantity(availableQuantity, 1);
      const validOptions = buildQuantityOptions().map((n) => coerceCheckoutQuantity(n, NaN)).filter(Number.isFinite);
      if (!Number.isFinite(q) || q < 1 || q > availNum) {
        setError(`כמות לא תקינה. ניתן לבחור בין 1 ל-${availNum} כרטיסים`);
        return;
      }
      if (!validOptions.includes(q)) {
        if (splitType === 'all') {
          setError('חובה לקנות את כל הכמות יחד');
        } else if (splitType === 'pairs') {
          setError('ניתן לקנות בזוגות בלבד');
        } else {
          setError(`כמות לא תקינה. בחר מתוך: ${validOptions.join(', ')}`);
        }
        return;
      }
      if (!user) {
        if (!isGuestContactComplete(guestForm)) {
          setError(validateGuestContact(guestForm) || 'נא להזין אימייל ומספר טלפון');
          return;
        }
        const gErr = validateGuestContact(guestForm);
        if (gErr) {
          setError(gErr);
          return;
        }
        guestEmailRef.current = guestForm.email.trim();
        try {
          await ensureCsrfToken();
        } catch {
          /* reserve/order calls will surface a concrete API error if CSRF is unavailable */
        }
      }

      // TOS must be accepted before opening payment / locking inventory.
      const legalMsg = validateLegalAcceptance(legalAccepted);
      if (legalMsg) {
        setLegalError(legalMsg);
        setError(legalMsg);
        return;
      }
      setLegalError('');

      // Shomer Shabbat: intercept "המשך לתשלום" before opening the payment step
      if (await guardShabbatBeforePayment()) {
        return;
      }

      setError('');
      setLegalError('');

      const checkoutStartValue = (negotiatedBundleBreakdown || listBreakdown)?.totalAmount;
      Analytics.checkoutStart(ticket?.id, {
        value: checkoutStartValue,
        currency: resolveTicketCurrency(ticket) || 'ILS',
        quantity,
        source: 'continue_to_payment',
      });

      const paymeTab = usePayme ? openBlankPaymeTab() : null;
      await executeCheckout(Boolean(isLocalDev && !usePayme), paymeTab);
    } finally {
      infoStepBusyRef.current = false;
      setInfoStepBusy(false);
    }
  };

  const handleApplyCoupon = async () => {
    if (couponApplyLockRef.current || couponBusy) return;
    const code = (couponInput || '').trim();
    if (!code) {
      setCouponError('נא להזין קוד קופון.');
      return;
    }
    if (!checkoutBaseForCoupon || checkoutBaseForCoupon <= 0) {
      setCouponError('לא ניתן להחיל קופון לפני בחירת כרטיסים.');
      return;
    }
    couponApplyLockRef.current = true;
    setCouponBusy(true);
    setCouponError('');
    try {
      const payload = {
        code,
        base_amount: String(checkoutBaseForCoupon),
      };
      // Optional identity when already known (helps affiliate one-use preview); not required.
      if (!user && (guestForm.email || '').trim()) {
        payload.guest_email = guestForm.email.trim();
      }
      const res = await orderAPI.validateCoupon(payload);
      const data = res.data || {};
      setAppliedCoupon({
        code: data.code || code.toUpperCase(),
        discount_type: data.discount_type || 'percentage',
        discount_amount: data.discount_amount,
        fixed_discount_amount: data.fixed_discount_amount,
        total_amount: data.total_amount,
        buyer_service_fee: data.buyer_service_fee,
        buyer_fee_discount: data.buyer_fee_discount,
        affiliate_name: data.affiliate_name,
      });
      toastSuccess('הקופון הוחל בהצלחה — המחיר הכולל עודכן.');
    } catch (err) {
      setAppliedCoupon(null);
      setCouponError(apiErrorMessageHe(err, 'לא הצלחנו להחיל את הקופון. נסו שוב.'));
    } finally {
      setCouponBusy(false);
      couponApplyLockRef.current = false;
    }
  };

  const handleClearCoupon = () => {
    setAppliedCoupon(null);
    setCouponInput('');
    setCouponError('');
  };

  const openShabbatRestrictionModal = (payload = {}) => {
    const havdalah =
      payload?.havdalah_time ||
      payload?.havdalahTime ||
      null;
    const msg =
      payload?.message ||
      payload?.error ||
      'בצאת שבת תתחדש האפשרות לתשלום';
    setShabbatHavdalah(havdalah);
    setShabbatMessage(String(msg));
    setShabbatOpen(true);
  };

  /** Returns true when payment must be blocked (modal opened). */
  const guardShabbatBeforePayment = async () => {
    try {
      const res = await paymentAPI.getShabbatStatus();
      const data = res?.data || {};
      if (data.is_shabbat) {
        openShabbatRestrictionModal(data);
        return true;
      }
      return false;
    } catch {
      // If status check fails, allow the click — backend payment endpoints still enforce Shabbat.
      return false;
    }
  };

  const executeCheckout = async (mockBypass = false, paymeTab = null) => {
    if (checkoutSucceeded || transactionCompleteRef.current) {
      return;
    }
    if (paymentSubmittingRef.current || isProcessingPaymentRef.current) {
      return;
    }
    // Lock synchronously before any await so double-taps cannot race past React state.
    paymentSubmittingRef.current = true;
    isProcessingPaymentRef.current = true;
    setLoading(true);
    setPaymentPhase('idle');

    let paymeHandoffStarted = false;

    try {
    const legalMsg = validateLegalAcceptance(legalAccepted);
    if (legalMsg) {
      setLegalError(legalMsg);
      setError(legalMsg);
      return;
    }
    setLegalError('');
    if (!skipCartReserveForNegotiatedOffer && !reservationActive) {
      setError(reservationInitializing ? 'שומרים את הכרטיס עבורך… נסה שוב בעוד רגע.' : 'הכרטיס עדיין לא נשמר. נסה שוב בעוד רגע.');
      return;
    }
    setError('');

    // Belt-and-suspenders: block payment submit during Shabbat even if user reached this step
    if (await guardShabbatBeforePayment()) {
      return;
    }

    if (!mockBypass && !usePayme) {
      const payErr = validateMockPaymentFields(paymentForm);
      if (payErr) {
        setError(payErr);
        return;
      }
    }

    if (user) {
      syncAxiosDefaultAuthHeader();
      let bearer = getEffectiveBearerAccess();
      if (!bearer) {
        try {
          bearer = await refreshAccessToken();
        } catch {
          bearer = null;
        }
      }
      if (!bearer) {
        const authMsg = 'החיבור שלך פג תוקף. אנא התחבר מחדש.';
        setError(authMsg);
        toastError(authMsg);
        onClose?.();
        notifySessionExpired();
        return;
      }
    }
      // Validate quantity before processing payment
      if (quantity < 1 || quantity > availableQuantity) {
        throw new Error(`כמות לא תקינה. ניתן לבחור בין 1 ל-${availableQuantity} כרטיסים`);
      }
      
      let baseAmount, serviceFee, totalAmount;
      
      if (isNegotiatedPrice) {
        const raw = acceptedOffer.amount;
        const negotiatedBase = typeof raw === 'number' ? raw : parseFloat(String(raw));
        if (isNaN(negotiatedBase) || negotiatedBase <= 0) {
          throw new Error('מחיר הצעה לא תקין');
        }
        const ch = chargeFn(negotiatedBase);
        baseAmount = ch.baseAmount;
        serviceFee = ch.serviceFee;
        totalAmount = ch.totalAmount;
      } else {
        const unitFace = listUnitFace;
        if (!Number.isFinite(unitFace) || unitFace < 0) {
          throw new Error('מחיר כרטיס לא תקין');
        }
        const ch = chargeFn(unitFace * quantity);
        baseAmount = ch.baseAmount;
        serviceFee = ch.serviceFee;
        totalAmount = ch.totalAmount;
      }
      
      // Final validation
      if (isNaN(baseAmount) || baseAmount <= 0 || isNaN(totalAmount) || totalAmount <= 0) {
        throw new Error('מחיר כרטיס לא תקין');
      }
      
      // CRITICAL: Store the actual paid amounts for the success screen (Phase 2: integers for negotiated)
      const paidSnapshot = {
        baseAmount: baseAmount.toFixed(2),
        serviceFee: serviceFee.toFixed(2),
        totalAmount: totalAmount.toFixed(2),
      };
      setPaidAmounts(paidSnapshot);

      // Get listing_group_id from ticketGroup if available (CRITICAL for grouped tickets)
      const listingGroupId = ticketGroup?.listing_group_id || ticket?.listing_group_id;

      const finalTotal = totalAmount;

      if (!mockBypass && !usePayme) {
        const paymentData = {
          ticket_id: checkoutTicket?.id || ticket.id,
          amount: finalTotal,
          quantity: quantity,
          timestamp: Date.now(),
          listing_group_id: listingGroupId,
        };

        if (isNegotiatedPrice && acceptedOffer && acceptedOffer.id) {
          paymentData.offer_id = acceptedOffer.id;
        }
        if (!user && guestForm?.email?.trim()) {
          paymentData.guest_email = guestForm.email.trim();
        }

        await ensureCsrfToken();
        const paymentResponse = await paymentAPI.simulatePayment(paymentData);

        if (!paymentResponse.data || !paymentResponse.data.success) {
          throw new Error(paymentResponse.data?.message || 'סימולציית התשלום נכשלה');
        }
      }

      // Create order - ensure total_amount is a Number
      setPaymentPhase('creating_order');
      let orderResponse;
      // Get listing_group_id from ticketGroup if available
      const listing_group_id = ticketGroup?.listing_group_id || ticket?.listing_group_id;
      
      // Ensure all values are properly defined and formatted
      const ticketId = checkoutTicket?.id || ticket?.id;
      const eventName = ticket?.event_name || ticket?.event?.name || 'אירוע';
      
      // Ensure quantity is a valid integer (mobile <select> may yield strings)
      const orderQuantity = coerceCheckoutQuantity(quantity, NaN);
      if (!Number.isFinite(orderQuantity) || orderQuantity < 1) {
        throw new Error('שגיאה: כמות לא תקינה');
      }
      
      // Match backend Decimal(0.01) rounding — float drift breaks negotiated offer amount checks
      const orderTotalAmount = Number(Number(finalTotal).toFixed(2));
      
      if (!ticketId) {
        throw new Error('שגיאה: לא נמצא מזהה כרטיס');
      }
      
      if (isNaN(orderTotalAmount) || orderTotalAmount <= 0) {
        throw new Error('שגיאה: סכום הזמנה לא תקין');
      }
      
      if (user) {
        // Authenticated user checkout
        const orderData = {
          ticket: ticketId,
          total_amount: orderTotalAmount,
          quantity: orderQuantity,
          event_name: eventName,
          accepted_terms: true,
          agreed_to_marketing: Boolean(agreedToMarketing),
        };
        
        // CRITICAL: If this is a negotiated price from an accepted offer, include offer_id
        // This tells the backend to bypass list-price validation and use the offer amount
        if (isNegotiatedPrice && acceptedOffer && acceptedOffer.id) {
          orderData.offer_id = acceptedOffer.id;
        }

        // Only add listing_group_id if it exists
        if (listing_group_id) {
          orderData.listing_group_id = listing_group_id;
        }
        if (appliedCoupon?.code) {
          orderData.coupon_code = appliedCoupon.code;
        }

        await ensureCsrfToken();
        orderResponse = await orderAPI.createOrder(orderData);
      } else {
        // Guest checkout
        const orderData = {
          guest_first_name: guestForm.firstName.trim(),
          guest_last_name: guestForm.lastName.trim(),
          guest_email: guestForm.email.trim(),
          guest_phone: guestForm.phone.trim(),
          ticket_id: ticketId,
          total_amount: orderTotalAmount,
          quantity: orderQuantity,
          event_name: eventName,
          accepted_terms: true,
          agreed_to_marketing: Boolean(agreedToMarketing),
        };
        
        // CRITICAL: If this is a negotiated price from an accepted offer, include offer_id
        if (isNegotiatedPrice && acceptedOffer && acceptedOffer.id) {
          orderData.offer_id = acceptedOffer.id;
        }

        // Only add listing_group_id if it exists
        if (listing_group_id) {
          orderData.listing_group_id = listing_group_id;
        }
        if (appliedCoupon?.code) {
          orderData.coupon_code = appliedCoupon.code;
        }
        const cartToken = cartTokenRef.current || getOrCreateCartToken();
        if (cartToken) {
          orderData.cart_token = cartToken;
        }
        // Re-submit after a double click / reload: prove ownership of our own pending order.
        const priorGuestToken = readAnyGuestOrderToken();
        if (priorGuestToken) {
          orderData.guest_order_token = priorGuestToken;
        }

        await ensureCsrfToken();
        orderResponse = await orderAPI.guestCheckout(orderData);
      }

      const pendingOrder = orderResponse.data;
      const pendingId = pendingOrder?.id;
      if (pendingId == null) {
        throw new Error('יצירת ההזמנה נכשלה — לא התקבל מזהה הזמנה');
      }
      stashOrderAccessToken(pendingId, pendingOrder?.order_access_token);
      stashGuestOrderToken(pendingId, pendingOrder?.guest_order_token);

      const serverDeadline = extractPaymentDeadline(pendingOrder);
      if (serverDeadline) {
        paymentDeadlineRef.current = serverDeadline;
        setPaymeDeadlineMs(serverDeadline.deadlineMs);
      }
      const paymentRemaining = serverDeadline
        ? remainingSecondsToDeadline(serverDeadline.deadlineMs, serverDeadline.offsetMs)
        : remainingSecondsUntil(pendingOrder?.lock_expires_at);
      const stage2Seconds = paymentRemaining != null && paymentRemaining > 0
        ? paymentRemaining
        : PAYMENT_HOLD_SECONDS;
      timerBudgetRef.current = stage2Seconds;
      setTimeRemaining(stage2Seconds);

      if (mockBypass) {
        setPaymentPhase('confirming_payment');
        await ensureCsrfToken();
        const mockPayload = { order_id: pendingId };
        if (!user && guestForm?.email?.trim()) {
          mockPayload.guest_email = guestForm.email.trim();
        }
        const mockRes = await paymentAPI.mockPaymentSuccess(mockPayload);
        if (!mockRes.data?.finalized) {
          throw new Error(mockRes.data?.error || 'סימולציית התשלום נכשלה');
        }
        transactionCompleteRef.current = true;
        reservationRef.current = false;
        Analytics.checkoutComplete(pendingId, {
          value: paidSnapshot?.totalAmount,
          currency: 'ILS',
        });
        toastSuccess('התשלום הושלם בהצלחה! הכרטיס נוסף לרכישות שלך.');
        onClose?.();
        navigate('/dashboard');
        return;
      }

      if (usePayme) {
        setPaymentPhase('redirecting');
        await ensureCsrfToken();
        const origin = window.location.origin.replace(/\/+$/, '');
        const successUrl = `${origin}/checkout/payme/success?order_id=${encodeURIComponent(String(pendingId))}`;
        const cancelParams = new URLSearchParams({ order_id: String(pendingId) });
        const pendingTok = pendingOrder?.payment_confirm_token;
        if (pendingTok) cancelParams.set('token', String(pendingTok));
        const failureUrl = `${origin}/checkout/cancel?${cancelParams.toString()}`;
        stashPaymePendingOrder(pendingId, paymentDeadlineRef.current);
        const initPayload = {
          order_id: pendingId,
          success_url: successUrl,
          failure_url: failureUrl,
        };
        if (!user && guestForm?.email?.trim()) {
          initPayload.guest_email = guestForm.email.trim();
          // Server requires proof of order ownership (tokens come from the checkout response).
          if (pendingOrder?.guest_order_token) {
            initPayload.guest_order_token = String(pendingOrder.guest_order_token);
          }
          if (pendingOrder?.payment_confirm_token) {
            initPayload.payment_confirm_token = String(pendingOrder.payment_confirm_token);
          }
          try {
            sessionStorage.setItem('payme_checkout_guest_email', initPayload.guest_email);
          } catch {
            /* ignore */
          }
        } else {
          try {
            sessionStorage.removeItem('payme_checkout_guest_email');
          } catch {
            /* ignore */
          }
        }
        // Always send buyer identity for PayMe (dashboard / negotiated checkout).
        const override = identityOverrideRef.current || identityOverride || {};
        const buyerFirst =
          String(override.firstName || (user ? user.first_name : guestForm.firstName) || '').trim();
        const buyerLast =
          String(override.lastName || (user ? user.last_name : guestForm.lastName) || '').trim();
        const buyerFullName =
          `${buyerFirst} ${buyerLast}`.trim()
          || (user
            ? String(user.full_name || '').trim() || String(user.username || '').trim()
            : `${guestForm.firstName.trim()} ${guestForm.lastName.trim()}`.trim());
        const buyerPhone = String(
          override.phone
            || (user ? user.phone_number || user.bit_phone_number : guestForm.phone)
            || ''
        ).trim();
        if (buyerFirst) initPayload.buyer_first_name = buyerFirst;
        if (buyerLast) initPayload.buyer_last_name = buyerLast;
        if (buyerFullName) {
          initPayload.buyer_full_name = buyerFullName;
          initPayload.buyer_name = buyerFullName;
        }
        if (buyerPhone) {
          initPayload.buyer_phone_number = buyerPhone;
          initPayload.buyer_phone = buyerPhone;
        }
        let paymeRes;
        try {
          paymeRes = await paymentAPI.paymeInitCheckout(initPayload);
        } catch (initErr) {
          const body = initErr?.response?.data;
          if (initErr?.response?.status === 409 && body?.code === 'payment_deadline_passed') {
            // Deadline passed server-side: show the existing expired state (status is still checked once).
            const late = extractPaymentDeadline(body);
            if (late) {
              paymentDeadlineRef.current = late;
              setPaymeDeadlineMs(late.deadlineMs);
            }
            paymeConfirmTokenRef.current = pendingOrder?.payment_confirm_token
              ? String(pendingOrder.payment_confirm_token)
              : '';
            pendingPaymeOrderIdRef.current = pendingId;
            holdExpiredRef.current = true;
            paymeExpiredRef.current = true;
            setPaymeExpired(true);
            setTimeRemaining(0);
            paymeSaleUrlRef.current = '';
            setPaymeSaleUrl('');
            setPendingPaymeOrderId(pendingId);
            awaitingPaymeRef.current = true;
            setAwaitingPayme(true);
            paymeHandoffStarted = true;
            return;
          }
          throw initErr;
        }
        if (paymeRes.data?.already_paid) {
          // An earlier PayMe tab already paid: the success page polls and shows paid / needs_refund.
          transactionCompleteRef.current = true;
          reservationRef.current = false;
          navigate(`/checkout/payme/success?order_id=${encodeURIComponent(String(pendingId))}`);
          onClose?.();
          return;
        }
        const redirectUrl = paymeRes.data?.redirect_url;
        if (!redirectUrl) {
          throw new Error(
            import.meta.env.DEV && paymeRes.data?.error
              ? paymeRes.data.error
              : 'לא הצלחנו לפתוח את עמוד התשלום כרגע. נסו שוב בעוד רגע.',
          );
        }
        // The deadline is fixed server-side and never extended: only refresh the clock offset.
        const initDeadline = extractPaymentDeadline(paymeRes.data);
        if (initDeadline) {
          const prevDeadline = paymentDeadlineRef.current;
          paymentDeadlineRef.current = {
            deadlineMs: prevDeadline?.deadlineMs ?? initDeadline.deadlineMs,
            offsetMs: initDeadline.offsetMs,
          };
          setPaymeDeadlineMs(paymentDeadlineRef.current.deadlineMs);
          stashPaymePendingOrder(pendingId, paymentDeadlineRef.current);
        }
        if (paymentDeadlineRef.current) {
          const liveRemaining = remainingSecondsToDeadline(
            paymentDeadlineRef.current.deadlineMs,
            paymentDeadlineRef.current.offsetMs,
          );
          timerBudgetRef.current = Math.max(timerBudgetRef.current, liveRemaining);
          setTimeRemaining(liveRemaining);
        }
        paymeExpiredRef.current = false;
        setPaymeExpired(false);
        const orderTok = pendingOrder?.payment_confirm_token;
        paymeConfirmTokenRef.current = orderTok ? String(orderTok) : '';
        pendingPaymeOrderIdRef.current = pendingId;
        setPendingPaymeOrderId(pendingId);
        paymeSaleUrlRef.current = redirectUrl;
        setPaymeSaleUrl(redirectUrl);
        paymeRedirectStartedRef.current = false;
        setPaymeRedirectSeconds(5);
        paymeTabRef.current = paymeTab && !paymeTab.closed ? paymeTab : null;
        awaitingPaymeRef.current = true;
        setAwaitingPayme(true);
        paymeHandoffStarted = true;
        return;
      }

      setPaymentPhase('confirming_payment');
      await authAPI.getCsrf().catch(() => {});

      if (import.meta.env.PROD) {
        throw new Error('תשלום חייב לעבור דרך עמוד התשלום המאובטח. רעננו את העמוד ונסו שוב.');
      }

      const confirmPayload = { mock_payment_ack: true };
      const orderTok = pendingOrder?.payment_confirm_token;
      if (orderTok) {
        confirmPayload.payment_confirm_token = String(orderTok);
      }
      // DEV only — never ship webhook secrets in production bundles.
      if (import.meta.env.DEV) {
        const vitePaySecret = import.meta.env.VITE_MOCK_PAYMENT_WEBHOOK_SECRET;
        if (vitePaySecret != null && String(vitePaySecret).trim() !== '') {
          confirmPayload.payment_secret = String(vitePaySecret).trim();
        }
      }
      if (!user && guestForm?.email?.trim()) {
        confirmPayload.guest_email = guestForm.email.trim();
      }
      const confirmResponse = await orderAPI.confirmPayment(pendingId, confirmPayload);
      orderResponse = confirmResponse;

      const raw = orderResponse.data;
      if (!raw) {
        throw new Error('יצירת ההזמנה נכשלה');
      }
      const resolvedId = raw.id ?? raw.order_id ?? raw.order?.id ?? raw.pk;
      if (resolvedId == null) {
        throw new Error('יצירת ההזמנה נכשלה — לא התקבל מזהה הזמנה');
      }
      const orderPayload = { ...raw, id: resolvedId };

      // Snapshot FIRST (sync) — success UI must not depend on PDF or batched state
      successSnapshotRef.current = {
        orderId: resolvedId,
        orderData: orderPayload,
        paidAmounts: paidSnapshot,
      };

      setOrderId(resolvedId);
      setOrderData(orderPayload);

      reservationRef.current = false;
      transactionCompleteRef.current = true;
      setCheckoutSucceeded(true);
      setStep('success');
      Analytics.checkoutComplete(resolvedId, {
        value: paidSnapshot?.totalAmount,
        currency: 'ILS',
      });

      // PDF after success — never block transition (was causing payment form to reappear if PDF hung)
      const emailForPdf = user ? null : guestForm.email.trim();
      void (async () => {
        try {
          const pdfResponse = await ticketAPI.downloadPDF(ticket.id, emailForPdf);
          const ct = ticketFileMimeFromAxiosHeaders(pdfResponse.headers);
          const blob = new Blob([pdfResponse.data], { type: ct });
          const url = window.URL.createObjectURL(blob);
          setPdfUrl(url);
        } catch (pdfError) {
          toastError('לא ניתן להכין את קובץ הכרטיס כרגע. ניתן להוריד שוב מעמוד ההזמנה.');
        }
      })();
    } catch (err) {
      const status = err.response?.status;
      const res = err.response;
      // Must run before the generic 403→session-expired branch: Shabbat returns 403
      // with code SHABBAT_RESTRICTION for authenticated buyers too.
      if (res?.status === 403 && res?.data?.code === 'SHABBAT_RESTRICTION') {
        openShabbatRestrictionModal(res.data);
        setLoading(false);
        setPaymentPhase('idle');
        paymentSubmittingRef.current = false;
        return;
      }
      if (user && isCheckoutAuthSessionFailure(err)) {
        const authMsg = 'החיבור שלך פג תוקף. אנא התחבר מחדש.';
        setError(authMsg);
        toastError(authMsg);
        onClose?.();
        notifySessionExpired();
        return;
      }
      if (user && status === 403) {
        const csrfMsg = formatCheckoutBackendError(err);
        const looksCsrf =
          /csrf/i.test(String(csrfMsg || '')) ||
          responseDataLooksLikeHtml(res?.data) ||
          /csrf/i.test(JSON.stringify(res?.data || {}));
        if (looksCsrf) {
          setError(CHECKOUT_CSRF_HTML_MESSAGE);
          toastError(CHECKOUT_CSRF_HTML_MESSAGE);
          setLoading(false);
          setPaymentPhase('idle');
          paymentSubmittingRef.current = false;
          return;
        }
      }
      const formatted = formatCheckoutBackendError(err);
      const detail =
        formatted ||
        (typeof res?.data?.detail === 'string' ? res.data.detail : '') ||
        (typeof res?.data?.error === 'string' ? res.data.error : '') ||
        (typeof res?.data === 'string' && !responseDataLooksLikeHtml(res.data) ? res.data : '') ||
        err.message ||
        '';
      const code = res?.data?.code || '';
      if (isGuestEmailRequiredError(err) || code === 'guest_email_required') {
        setError('');
        setStep('info');
        setLoading(false);
        setPaymentPhase('idle');
        paymentSubmittingRef.current = false;
        return;
      }
      const missingIdentity =
        code === 'missing_buyer_name' ||
        code === 'missing_buyer_phone' ||
        /missing_buyer|buyer (name|phone) is required/i.test(String(detail));
      if (missingIdentity) {
        setShowIdentityForm(true);
        setRetryPayAfterIdentity(true);
        setError('חסרים פרטי קונה לתשלום — מלאו אותם כאן והמשיכו.');
        setLoading(false);
        setPaymentPhase('idle');
        paymentSubmittingRef.current = false;
        return;
      }
      const userFacing = toFriendlyCheckoutMessage(detail);
      if (userFacing === 'GUEST_EMAIL_REQUIRED') {
        setError('');
        setStep('info');
        setLoading(false);
        setPaymentPhase('idle');
        paymentSubmittingRef.current = false;
        return;
      }
      setError(userFacing === 'MISSING_BUYER_IDENTITY'
        ? 'חסרים פרטי קונה לתשלום — מלאו אותם כאן והמשיכו.'
        : userFacing);
      if (userFacing === 'MISSING_BUYER_IDENTITY') {
        setShowIdentityForm(true);
        setRetryPayAfterIdentity(true);
      }
      toastError(
        userFacing === 'MISSING_BUYER_IDENTITY'
          ? 'חסרים פרטי קונה לתשלום — מלאו אותם כאן והמשיכו.'
          : userFacing
      );
      // Enterprise UX: Show Toast for "ticket was just sold" - beautiful feedback instead of raw alert
      const isSoldError = /sold|נמכר|just sold/i.test(userFacing);
      if (isSoldError && onErrorToParent) {
        onErrorToParent({ message: 'הכרטיס נמכר ברגע זה. ריעננו את הרשימה – נסה כרטיס אחר.', type: 'error' });
      }
    } finally {
      if (!paymeHandoffStarted) {
        closePaymeTab(paymeTab);
      }
      if (paymeHandoffStarted) {
        paymentSubmittingRef.current = false;
        setLoading(false);
        setPaymentPhase('awaiting_payme');
        return;
      }
      isProcessingPaymentRef.current = false;
      paymentSubmittingRef.current = false;
      setLoading(false);
      setPaymentPhase('idle');
    }
  };

  const handlePaymentSubmit = async (e) => {
    e.preventDefault();
    e.stopPropagation();
    const checkoutStartValue = (negotiatedBundleBreakdown || listBreakdown)?.totalAmount;
    Analytics.checkoutStart(ticket?.id, {
      value: checkoutStartValue,
      currency: resolveTicketCurrency(ticket) || 'ILS',
      quantity,
      source: 'continue_to_payment',
    });
    const paymeTab = usePayme ? openBlankPaymeTab() : null;
    await executeCheckout(false, paymeTab);
  };

  const handleMockPayment = async (e) => {
    e.preventDefault();
    e.stopPropagation();
    const checkoutStartValue = (negotiatedBundleBreakdown || listBreakdown)?.totalAmount;
    Analytics.checkoutStart(ticket?.id, {
      value: checkoutStartValue,
      currency: resolveTicketCurrency(ticket) || 'ILS',
      quantity,
      source: 'continue_to_payment',
    });
    await executeCheckout(true);
  };

  const executeCheckoutRef = useRef(executeCheckout);
  executeCheckoutRef.current = executeCheckout;
  const autoPayStartedRef = useRef(false);

  useEffect(() => {
    if (!autoStartPayme) return;
    if (autoPayStartedRef.current) return;
    if (step !== 'payment') return;
    if (showIdentityForm) return;
    if (loading) return;
    if (reservationInitializing) return;
    if (!skipCartReserveForNegotiatedOffer && !reservationActive) return;
    if (!user) {
      const g = guestForm;
      if (!isGuestContactComplete(g)) {
        setShowIdentityForm(true);
        setRetryPayAfterIdentity(true);
        return;
      }
    }
    autoPayStartedRef.current = true;
    void executeCheckoutRef.current(false);
  }, [
    autoStartPayme,
    step,
    showIdentityForm,
    loading,
    reservationInitializing,
    skipCartReserveForNegotiatedOffer,
    reservationActive,
    user,
    guestForm,
  ]);

  const handleDownloadPDF = async (ticketId, index = null) => {
    if (!ticketId) {
      const msg = 'שגיאה: מזהה כרטיס חסר';
      setError(msg);
      toastError(msg);
      return;
    }
    if (pdfDownloadBusyId != null) {
      return;
    }
    setPdfDownloadBusyId(ticketId);
    try {
      const email = user ? null : (guestForm?.email?.trim() || null);
      const response = await ticketAPI.downloadPDF(ticketId, email);
      downloadTicketFromAxiosBlob(response, { ticketId, index });
    } catch (err) {
      const msg = 'הורדת הכרטיס נכשלה. אנא נסה שוב מאוחר יותר.';
      setError(msg);
      toastError(msg);
    } finally {
      setPdfDownloadBusyId(null);
    }
  };

  const guestCheckoutEmail = () => {
    if (userRef.current) return null;
    return guestEmailRef.current || (guestForm.email || '').trim() || null;
  };

  const sessionCartToken = () => cartTokenRef.current || getOrCreateCartToken();

  const fireReleaseHold = ({ keepalive = false } = {}) => {
    const tid = ticketIdRef.current;
    if (!tid || skipCartReserveRef.current || transactionCompleteRef.current) return null;
    // Never unlock while create-order / PayMe init is in flight — waiting-room cancel clears this first.
    if (!awaitingPaymeRef.current && (isProcessingPaymentRef.current || paymentSubmittingRef.current)) return null;
    const email = guestCheckoutEmail();
    const cartToken = sessionCartToken();
    reservationRef.current = false;
    setReservationActive(false);
    if (keepalive) {
      ticketAPI.releaseReservationKeepalive(tid, email, cartToken);
      return null;
    }
    return ticketAPI.releaseReservation(tid, email, cartToken).catch(() => {
      ticketAPI.releaseReservationKeepalive(tid, email, cartToken);
    });
  };

  const stopPaymeWaitPolling = () => {
    if (paymePollTimerRef.current != null) {
      window.clearTimeout(paymePollTimerRef.current);
      paymePollTimerRef.current = null;
    }
  };

  const clearPaymeRedirectTimer = () => {
    if (paymeRedirectTimerRef.current != null) {
      window.clearInterval(paymeRedirectTimerRef.current);
      paymeRedirectTimerRef.current = null;
    }
  };

  const launchPaymeRedirect = () => {
    if (!awaitingPaymeRef.current || paymeRedirectStartedRef.current) return;
    const url = paymeSaleUrlRef.current;
    if (!url) return;
    paymeRedirectStartedRef.current = true;
    const tab = paymeTabRef.current;
    if (tab && !tab.closed && navigatePaymeTab(tab, url)) return;
    const opened = openPaymeCheckoutTab(url);
    if (opened) paymeTabRef.current = opened;
  };

  const goToPaymeSuccess = (orderId) => {
    transactionCompleteRef.current = true;
    reservationRef.current = false;
    awaitingPaymeRef.current = false;
    isProcessingPaymentRef.current = false;
    paymentSubmittingRef.current = false;
    clearPaymeRedirectTimer();
    stopPaymeWaitPolling();
    setAwaitingPayme(false);
    clearPaymePendingOrder();
    navigateRef.current(`/checkout/payme/success?order_id=${encodeURIComponent(String(orderId))}`);
    onCloseRef.current?.();
  };

  const cancelPaymeWaitAndUnlock = async ({ keepalive = false } = {}) => {
    clearPaymeRedirectTimer();
    paymeRedirectStartedRef.current = true;
    stopPaymeWaitPolling();
    awaitingPaymeRef.current = false;
    setAwaitingPayme(false);
    closePaymeTab(paymeTabRef.current);
    paymeTabRef.current = null;
    const orderId = pendingPaymeOrderIdRef.current;
    const confirmToken = paymeConfirmTokenRef.current;
    const email = guestCheckoutEmail();
    const cartToken = sessionCartToken();
    isProcessingPaymentRef.current = false;
    paymentSubmittingRef.current = false;
    if (orderId) {
      const payload = {
        guestEmail: email,
        paymentConfirmToken: confirmToken,
        cartToken,
        guestOrderToken: readGuestOrderToken(orderId) || undefined,
      };
      if (keepalive) {
        orderAPI.cancelPendingPaymentKeepalive(orderId, payload);
      } else {
        try {
          const res = await orderAPI.cancelPendingPayment(orderId, payload);
          const ticketIds = Array.isArray(res?.data?.ticket_ids) ? res.data.ticket_ids : [];
          await Promise.allSettled(
            ticketIds
              .filter((tid) => Number(tid) !== Number(ticketIdRef.current))
              .map((tid) => ticketAPI.unlockTicket(tid, email, cartToken)),
          );
        } catch (err) {
          if (err?.response?.status === 409 && isPaidOrderStatus(err?.response?.data?.status)) {
            goToPaymeSuccess(orderId);
            return { paid: true };
          }
          orderAPI.cancelPendingPaymentKeepalive(orderId, payload);
        }
      }
    }
    fireReleaseHold({ keepalive: true });
    if (!keepalive) {
      try {
        await fireReleaseHold();
      } catch {
        /* best-effort */
      }
    }
    pendingPaymeOrderIdRef.current = null;
    paymentDeadlineRef.current = null;
    paymeExpiredRef.current = false;
    setPaymeExpired(false);
    setPaymeDeadlineMs(null);
    clearPaymePendingOrder();
    paymeConfirmTokenRef.current = '';
    setPendingPaymeOrderId(null);
    paymeSaleUrlRef.current = '';
    setPaymeSaleUrl('');
    return { paid: false };
  };

  useEffect(() => {
    if (!awaitingPayme || !paymeSaleUrl) return undefined;
    paymeRedirectStartedRef.current = false;
    setPaymeRedirectSeconds(5);
    let left = 5;
    paymeRedirectTimerRef.current = window.setInterval(() => {
      if (!awaitingPaymeRef.current) {
        clearPaymeRedirectTimer();
        return;
      }
      left -= 1;
      if (left <= 0) {
        clearPaymeRedirectTimer();
        setPaymeRedirectSeconds(0);
        launchPaymeRedirect();
        return;
      }
      setPaymeRedirectSeconds(left);
    }, 1000);
    return () => clearPaymeRedirectTimer();
  }, [awaitingPayme, paymeSaleUrl]);

  useEffect(() => {
    if (!awaitingPayme || pendingPaymeOrderId == null) return undefined;
    let cancelled = false;
    const orderId = pendingPaymeOrderId;

    /** One order_payment_status round-trip. Returns true when polling should stop. */
    const checkOnce = async () => {
      if (cancelled || transactionCompleteRef.current || !awaitingPaymeRef.current) return true;
      try {
        const accessToken = readOrderAccessToken(orderId) || undefined;
        const res = await orderAPI.getPaymentStatus(orderId, accessToken);
        const s = res.data?.status;
        if (cancelled || !awaitingPaymeRef.current) return true;
        if (isPaidOrderStatus(s) || String(s || '').toLowerCase() === 'needs_refund') {
          // Success page renders paid vs needs_refund from the same server status.
          goToPaymeSuccess(orderId);
          return true;
        }
        // Keep the visible timer pinned to the server deadline (never extended).
        const fresh = extractPaymentDeadline(res.data);
        if (fresh && paymentDeadlineRef.current) {
          paymentDeadlineRef.current = {
            deadlineMs: paymentDeadlineRef.current.deadlineMs,
            offsetMs: fresh.offsetMs,
          };
          stashPaymePendingOrder(orderId, paymentDeadlineRef.current);
        } else if (fresh) {
          paymentDeadlineRef.current = fresh;
          setPaymeDeadlineMs(fresh.deadlineMs);
          stashPaymePendingOrder(orderId, fresh);
        }
        if (paymeExpiredRef.current) return true;
        if (isCancelledOrderStatus(s)) {
          clearPaymeRedirectTimer();
          paymeRedirectStartedRef.current = true;
          awaitingPaymeRef.current = false;
          isProcessingPaymentRef.current = false;
          paymentSubmittingRef.current = false;
          stopPaymeWaitPolling();
          setAwaitingPayme(false);
          fireReleaseHold({ keepalive: true });
          toastSuccess('הכרטיס שוחרר. אחרים יכולים לרכוש אותו עכשיו.');
          onCloseRef.current?.();
          return true;
        }
      } catch {
        /* keep polling through transient errors */
      }
      return false;
    };

    const poll = async () => {
      const done = await checkOnce();
      if (done || cancelled || !awaitingPaymeRef.current) return;
      paymePollTimerRef.current = window.setTimeout(poll, PAYME_WAIT_POLL_MS);
    };

    paymeCheckNowRef.current = checkOnce;
    void poll();
    return () => {
      cancelled = true;
      paymeCheckNowRef.current = async () => true;
      stopPaymeWaitPolling();
    };
  }, [awaitingPayme, pendingPaymeOrderId]);

  /**
   * Background tabs throttle intervals and Back/BFCache can restore a stale view:
   * on return, recompute from the server deadline and re-check the order status.
   */
  useEffect(() => {
    if (!awaitingPayme) return undefined;
    const onReturn = () => {
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;
      if (transactionCompleteRef.current || !awaitingPaymeRef.current) return;
      const dl = paymentDeadlineRef.current;
      if (dl) {
        const rem = remainingSecondsToDeadline(dl.deadlineMs, dl.offsetMs);
        setTimeRemaining(rem);
        if (rem <= 0) {
          void expireCheckoutHoldRef.current();
          return;
        }
      }
      void paymeCheckNowRef.current();
    };
    document.addEventListener('visibilitychange', onReturn);
    window.addEventListener('focus', onReturn);
    window.addEventListener('pageshow', onReturn);
    return () => {
      document.removeEventListener('visibilitychange', onReturn);
      window.removeEventListener('focus', onReturn);
      window.removeEventListener('pageshow', onReturn);
    };
  }, [awaitingPayme]);

  // Lock inventory as soon as checkout opens (first "המשך לתשלום" on the event page).
  // Negotiated offers already hold inventory from accept; skip cart /reserve.
  useEffect(() => {
    const tid = checkoutTicket?.id || ticket?.id;
    if (!tid) return undefined;

    if (step !== 'info' && step !== 'payment' && !skipCartReserveForNegotiatedOffer) {
      return undefined;
    }

    const generation = ++reserveGenerationRef.current;
    let cancelled = false;

    const reserveTicket = async () => {
      if (stepRef.current === 'success') return;
      if (checkoutClosingRef.current) return;
      if (reserveInFlightRef.current) return;
      if (!guestCanReserveCart(user, guestEmailRef.current, sessionCartToken())) {
        setReservationInitializing(false);
        return;
      }

      try {
        reserveInFlightRef.current = true;
        setReservationInitializing(true);
        if (skipCartReserveForNegotiatedOffer) {
          const cr = acceptedOffer?.checkout_time_remaining;
          const budget =
            typeof cr === 'number' && cr > 0 ? cr : OFFER_CHECKOUT_FALLBACK_SECONDS;
          timerBudgetRef.current = budget;
          setTimeRemaining(budget);
          setReservationActive(true);
          reservationRef.current = true;
          return;
        }

        // Only hard-block terminal states — reserve API handles active/reserved ownership.
        const reserveTarget = pickBuyableListingTicket(ticketGroup) || ticket;
        if (reserveTarget?.status && !['active', 'reserved'].includes(String(reserveTarget.status))) {
          setError('הכרטיס אינו זמין כרגע. אנא נסה כרטיס אחר.');
          setTimeout(() => {
            handleClose();
          }, 3000);
          return;
        }

        const email = user ? null : guestEmailRef.current || null;
        await ensureCsrfToken();
        if (user) {
          syncAxiosDefaultAuthHeader();
        }
        const reserveOpts = { cart_token: sessionCartToken() };
        if (isNegotiatedPrice && acceptedOffer?.id) {
          reserveOpts.offer_id = acceptedOffer.id;
        }
        const listingGroupId =
          ticketGroup?.listing_group_id || ticket?.listing_group_id || null;
        if (listingGroupId) {
          reserveOpts.listing_group_id = listingGroupId;
        }
        const reserveQty = coerceCheckoutQuantity(lockedQuantity || quantity, 1);
        reserveOpts.quantity = reserveQty;
        const response = await ticketAPI.reserveTicket(tid, email, reserveOpts);

        if (cancelled || generation !== reserveGenerationRef.current || checkoutClosingRef.current) {
          // Stale async result (closed modal). Release orphan lock.
          if (
            response?.data?.success
            && !isProcessingPaymentRef.current
            && !paymentSubmittingRef.current
            && !transactionCompleteRef.current
            && checkoutClosingRef.current
          ) {
            const token = sessionCartToken();
            ticketAPI.releaseReservationKeepalive(tid, email, token);
            void ticketAPI.releaseReservation(tid, email, token).catch(() => {});
          }
          return;
        }

        if (response.data && response.data.success) {
          reservationRef.current = true;
          setReservationActive(true);
          if (response.data.expires_at) {
            const expiresAt = new Date(response.data.expires_at);
            const now = new Date();
            const remaining = Math.max(0, Math.floor((expiresAt - now) / 1000));
            timerBudgetRef.current = remaining;
            setTimeRemaining(remaining);
          } else {
            timerBudgetRef.current = CART_RESERVE_SECONDS;
            setTimeRemaining(CART_RESERVE_SECONDS);
          }
        }
      } catch (err) {
        if (cancelled || generation !== reserveGenerationRef.current || checkoutClosingRef.current) return;
        if (isGuestEmailRequiredError(err)) {
          setError('');
          setStep('info');
          return;
        }
        const res = err.response;
        const errCode = res?.data?.code || '';
        if (
          errCode === 'held_by_other' ||
          res?.data?.status === 'reserved' ||
          res?.data?.error?.includes('someone else')
        ) {
          const errorMsg = res?.data?.error || 'הכרטיס נמצא כעת בעגלה של מישהו אחר. הוא עשוי להיות זמין שוב בעוד כמה דקות.';
          setError(errorMsg);
          toastError(errorMsg);
          setTimeout(() => {
            handleClose();
          }, 5000);
        } else if (res?.data?.error?.includes('no longer available') || res?.data?.error?.includes('not available')) {
          const errorMsg = res?.data?.error || 'הכרטיס אינו זמין עוד. אנא נסה כרטיס אחר.';
          setError(errorMsg);
          toastError(errorMsg);
          setTimeout(() => {
            handleClose();
          }, 3000);
        } else {
          const detail = formatCheckoutBackendError(err);
          const suffix =
            (errCode ? `${errCode} ` : '') +
            (detail ||
              (typeof res?.data?.error === 'string' ? res.data.error : '') ||
              (typeof res?.data?.detail === 'string' ? res.data.detail : '') ||
              err.message ||
              '');
          const errorMsg = toFriendlyCheckoutMessage(suffix);
          setError(errorMsg);
          toastError(errorMsg);
        }
      } finally {
        if (generation === reserveGenerationRef.current) {
          reserveInFlightRef.current = false;
          setReservationInitializing(false);
        }
      }
    };

    void reserveTicket();

    return () => {
      cancelled = true;
      reserveInFlightRef.current = false;
      // Quantity / identity re-renders while still in checkout must NOT drop the cart lock.
      // True unmount / abandon is handled by the dedicated unmount + pagehide effects.
      if (stepRef.current === 'info' || stepRef.current === 'payment' || skipCartReserveForNegotiatedOffer) {
        return;
      }
      if (transactionCompleteRef.current || checkoutClosingRef.current) return;
      if (reservationRef.current) {
        fireReleaseHold({ keepalive: true });
        void fireReleaseHold();
      }
    };
  }, [ticket?.id, checkoutTicket?.id, ticket?.listing_group_id, ticketGroup?.listing_group_id, user, skipCartReserveForNegotiatedOffer, acceptedOffer?.id, lockedQuantity, quantity, isNegotiatedPrice, step]);

  // True component unmount: unlock only if payment is not in flight.
  useEffect(() => {
    return () => {
      if (transactionCompleteRef.current || skipCartReserveRef.current) return;
      // Awaiting PayMe: the buyer is paying in another tab / left temporarily. Do NOT cancel —
      // the server deadline + cleanup job release the hold. Explicit cancel (X / button) still works.
      if (awaitingPaymeRef.current) return;
      if (isProcessingPaymentRef.current || paymentSubmittingRef.current) return;
      if (!reservationRef.current && !reserveInFlightRef.current && !checkoutClosingRef.current) return;
      const tid = ticketIdRef.current;
      if (!tid) return;
      const email = userRef.current ? null : guestEmailRef.current || null;
      const token = cartTokenRef.current;
      reservationRef.current = false;
      ticketAPI.releaseReservationKeepalive(tid, email, token);
    };
  }, []);

  // Tab close / browser back / BFCache: axios may be cancelled; keepalive fetch survives.
  // While awaiting PayMe nothing is cancelled here (server deadline handles expiry).
  useEffect(() => {
    const releaseOnLeave = () => {
      if (transactionCompleteRef.current || skipCartReserveRef.current) return;
      // Awaiting PayMe: the buyer is paying in another tab / left temporarily. Do NOT cancel —
      // the server deadline + cleanup job release the hold. Explicit cancel (X / button) still works.
      if (awaitingPaymeRef.current) return;
      if (isProcessingPaymentRef.current || paymentSubmittingRef.current) return;
      if (!reservationRef.current && !reserveInFlightRef.current) return;
      const tid = ticketIdRef.current;
      if (!tid) return;
      const email = userRef.current ? null : guestEmailRef.current || null;
      const token = cartTokenRef.current;
      reservationRef.current = false;
      ticketAPI.releaseReservationKeepalive(tid, email, token);
    };
    window.addEventListener('pagehide', releaseOnLeave);
    window.addEventListener('beforeunload', releaseOnLeave);
    return () => {
      window.removeEventListener('pagehide', releaseOnLeave);
      window.removeEventListener('beforeunload', releaseOnLeave);
    };
  }, []);

  const expireCheckoutHoldRef = useRef(async () => {});
  expireCheckoutHoldRef.current = async () => {
    if (holdExpiredRef.current || transactionCompleteRef.current) return;
    holdExpiredRef.current = true;
    const expiredMsg = skipCartReserveRef.current
      ? 'פג זמן התשלום להצעה. סגרו ונסו שוב או פנו לתמיכה.'
      : 'פג הזמן. הכרטיסים שוחררו חזרה למלאי. אנא נסה שוב.';
    try {
      if (awaitingPaymeRef.current) {
        // Deadline passed while the buyer is here: payment may have just completed — check once first.
        // Flag first so a server-side "cancelled" does not close the modal before the expired state shows.
        paymeExpiredRef.current = true;
        await paymeCheckNowRef.current();
        if (transactionCompleteRef.current || !awaitingPaymeRef.current) return;
        setPaymeExpired(true);
        stopPaymeWaitPolling();
        clearPaymeRedirectTimer();
        clearPaymePendingOrder();
        return;
      } else if (!skipCartReserveRef.current) {
        fireReleaseHold({ keepalive: true });
        await fireReleaseHold();
      }
    } catch {
      /* best-effort release */
    }
    setError(expiredMsg);
    toastError(expiredMsg);
    onCloseRef.current?.();
  };

  /** Countdown: 2m details-form lock ticks after reserve; jumps to 10m when PayMe wait starts. */
  useEffect(() => {
    if (checkoutSucceeded || step === 'success') {
      if (timerRef.current) {
        clearInterval(timerRef.current);
        timerRef.current = null;
      }
      return undefined;
    }

    const negotiated = skipCartReserveForNegotiatedOffer;
    const shouldTick =
      awaitingPayme ||
      (negotiated && (step === 'info' || step === 'payment')) ||
      (!negotiated && (reservationActive || step === 'payment') && (step === 'info' || step === 'payment'));

    if (!shouldTick) {
      if (timerRef.current) {
        clearInterval(timerRef.current);
        timerRef.current = null;
      }
      return undefined;
    }

    timerRef.current = setInterval(() => {
      setTimeRemaining((prev) => {
        if (transactionCompleteRef.current) {
          return prev;
        }
        const pauseForInFlightPayment =
          !awaitingPaymeRef.current
          && (paymentSubmittingRef.current || isProcessingPaymentRef.current);
        if (pauseForInFlightPayment) {
          return prev;
        }
        // Awaiting PayMe: remaining time always comes from the server deadline, never from a local countdown.
        const dl = awaitingPaymeRef.current ? paymentDeadlineRef.current : null;
        const serverRemaining = dl ? remainingSecondsToDeadline(dl.deadlineMs, dl.offsetMs) : null;
        if (serverRemaining != null && serverRemaining > 0) return serverRemaining;
        if (serverRemaining != null || prev <= 1) {
          clearInterval(timerRef.current);
          timerRef.current = null;
          if (transactionCompleteRef.current || holdExpiredRef.current) {
            return 0;
          }
          window.setTimeout(() => {
            void expireCheckoutHoldRef.current();
          }, 0);
          return 0;
        }
        return prev - 1;
      });
    }, 1000);

    return () => {
      if (timerRef.current) {
        clearInterval(timerRef.current);
        timerRef.current = null;
      }
    };
  }, [
    step,
    reservationActive,
    skipCartReserveForNegotiatedOffer,
    checkoutSucceeded,
    awaitingPayme,
    ticket?.id,
    user,
    guestForm.email,
  ]);

  /** MM:SS for cart holds; H:MM:SS only for multi-hour negotiated checkout windows. */
  const formatTime = (rawSeconds) => {
    const seconds = Math.max(0, Math.floor(Number(rawSeconds) || 0));
    const h = Math.floor(seconds / 3600);
    const m = Math.floor((seconds % 3600) / 60);
    const s = seconds % 60;
    if (h === 0) {
      return `${String(m).padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
    }
    return `${h}:${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
  };

  const defaultTimerBudget = skipCartReserveForNegotiatedOffer
    ? OFFER_CHECKOUT_FALLBACK_SECONDS
    : CART_RESERVE_SECONDS;
  const budget =
    timerBudgetRef.current > 0 ? timerBudgetRef.current : defaultTimerBudget;
  const progressPercentage =
    budget > 0 ? Math.min(100, Math.max(0, ((budget - timeRemaining) / budget) * 100)) : 0;
  const waitingForReservation =
    !skipCartReserveForNegotiatedOffer && !reservationActive && step === 'payment';
  const guestContactIncomplete = !user && !isGuestContactComplete(guestForm);
  const infoSubmitDisabled =
    loading ||
    infoStepBusy ||
    !legalAccepted ||
    timeRemaining === 0 ||
    (!skipCartReserveForNegotiatedOffer && !reservationActive) ||
    guestContactIncomplete;
  // Presentation only: explains which of the conditions above is blocking the button.
  let infoDisabledHint = '';
  if (infoSubmitDisabled && !loading && !infoStepBusy) {
    if (timeRemaining === 0) infoDisabledHint = 'תוקף השמירה פג — בחרו כרטיס מחדש';
    else if (!skipCartReserveForNegotiatedOffer && !reservationActive) infoDisabledHint = 'שומרים עבורכם את הכרטיס…';
    else if (guestContactIncomplete) infoDisabledHint = 'כדי להמשיך: מלאו אימייל וטלפון';
    else if (!legalAccepted) infoDisabledHint = 'כדי להמשיך: אשרו את התקנון';
  }
  const infoTotalDisplay = isNegotiatedPrice
    ? (negotiatedBundleBreakdown ? formatAmountForCurrency(negotiatedBundleBreakdown.totalAmount, checkoutCurrency) : formatAmountForCurrency(0, checkoutCurrency))
    : formatAmountForCurrency(standardReceiptTotalPay, checkoutCurrency);
  const paymentSubmitDisabled =
    loading ||
    checkoutSucceeded ||
    timeRemaining === 0 ||
    waitingForReservation ||
    reservationInitializing ||
    !legalAccepted;

  const handleClose = async () => {
    if (awaitingPaymeRef.current) {
      checkoutClosingRef.current = true;
      const result = await cancelPaymeWaitAndUnlock();
      if (result?.paid) return;
      toastSuccess('הכרטיס שוחרר. אחרים יכולים לרכוש אותו עכשיו.');
      onClose();
      return;
    }
    if (isProcessingPaymentRef.current || paymentSubmittingRef.current) {
      // Do not unlock or dismiss while create-order / PayMe init is still in flight.
      return;
    }
    checkoutClosingRef.current = true;
    if (pdfUrl) {
      window.URL.revokeObjectURL(pdfUrl);
    }
    if (timerRef.current) {
      clearInterval(timerRef.current);
    }

    // Release reservation if not completed (keepalive first so unlock survives unmount).
    if (transactionCompleteRef.current) {
      onClose();
      return;
    }
    if (!skipCartReserveForNegotiatedOffer && step !== 'success') {
      const hadHold = reservationRef.current || reserveInFlightRef.current || reservationActive;
      if (hadHold || step === 'info' || step === 'payment') {
        fireReleaseHold({ keepalive: true });
        try {
          await fireReleaseHold();
        } catch {
          /* best-effort release */
        }
      }
    }

    onClose();
  };

  const handleOverlayPointerDown = (e) => {
    overlayDismissFromBackdropRef.current = e.target === e.currentTarget;
  };

  const handleOverlayClick = (e) => {
    if (e.target !== e.currentTarget) return;
    if (!overlayDismissFromBackdropRef.current) return;
    overlayDismissFromBackdropRef.current = false;
    void handleClose();
  };

  const couponFieldProps = {
    couponInput,
    setCouponInput,
    appliedCoupon,
    couponBusy,
    couponError,
    onApply: handleApplyCoupon,
    onClear: handleClearCoupon,
  };

  // Success screen — must win over payment step if checkoutSucceeded (PDF no longer blocks transition)
  const renderWithShabbatModal = (node) => (
    <>
      {node}
      <ShabbatModal
        open={shabbatOpen}
        onClose={() => setShabbatOpen(false)}
        havdalahTime={shabbatHavdalah}
        message={shabbatMessage}
      />
    </>
  );

  if (awaitingPayme) {
    return renderWithShabbatModal(portalCheckoutRoot(
      <div
        className="modal-overlay checkout-modal-overlay"
        onPointerDown={handleOverlayPointerDown}
        onMouseDown={handleOverlayPointerDown}
        onClick={handleOverlayClick}
      >
        <div
          className="modal-content checkout-modal-shell payme-waiting-panel"
          onPointerDown={stopCheckoutModalEvent}
          onMouseDown={stopCheckoutModalEvent}
          onClick={stopCheckoutModalEvent}
        >
          <button type="button" className="close-button" onClick={handleClose} aria-label="סגירה">×</button>
          <p className="checkout-modal-brand">TradeTix</p>
          {paymeExpired ? (
            <>
              <h2>הזמן להשלמת התשלום הסתיים</h2>
              <p className="payme-waiting-copy">
                הכרטיסים שוחררו חזרה למלאי. אם כבר שילמתם, נבדוק את התשלום ונעדכן אתכם במייל.
                אפשר להתחיל את הרכישה מחדש.
              </p>
            </>
          ) : (
            <>
              <div className="payme-waiting-spinner" role="status" aria-label="ממתינים להשלמת התשלום" />
              <h2>ממתינים להשלמת התשלום</h2>
              <p className="payme-redirect-countdown" aria-live="polite">
                {paymeRedirectSeconds > 0
                  ? `מעבירים אתכם ל-PayMe בעוד ${paymeRedirectSeconds}...`
                  : 'מעבירים אתכם ל-PayMe...'}
              </p>
              {paymeDeadlineMs ? (
                <p className="payme-waiting-deadline" role="note">
                  {paymeDeadlineNotice(paymeDeadlineMs)}
                </p>
              ) : null}
              <p className="payme-waiting-copy">
                הכרטיס שמור עבורכם. לחצו על הכפתור למטה כדי לעבור לעמוד התשלום (אם העמוד לא נפתח אוטומטית) — ההזמנה תתעדכן כאן אוטומטית מיד לאחר האישור.
              </p>
              <div className="reservation-notice reservation-timer-top payme-waiting-timer">
                <div>
                  <span className="checkout-reservation-banner-label">זמן שנותר להשלמת התשלום</span>
                  <span
                    className={`timer-countdown ${
                      timeRemaining < 60 ? 'timer-warning' : ''
                    } ${timeRemaining === 0 ? 'timer-expired' : ''}`}
                  >
                    {formatTime(timeRemaining)}
                  </span>
                </div>
              </div>
            </>
          )}
          {pendingPaymeOrderId ? (
            <p className="payme-waiting-order">מספר הזמנה: #{pendingPaymeOrderId}</p>
          ) : null}
          <div className="payme-waiting-actions">
            {paymeSaleUrl && !paymeExpired ? (
              <a
                className="payme-waiting-pay"
                href={paymeSaleUrl}
                target="_blank"
                rel="noopener noreferrer"
              >
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true">
                  <rect x="5" y="11" width="14" height="9" rx="2" stroke="currentColor" strokeWidth="2" />
                  <path d="M8 11V8.2a4 4 0 0 1 8 0V11" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
                </svg>
                מעבר לעמוד התשלום
              </a>
            ) : null}
            <button
              type="button"
              className="payme-waiting-cancel"
              onClick={handleClose}
            >
              {paymeExpired ? 'להתחיל מחדש' : 'ביטול הזמנה'}
            </button>
          </div>
        </div>
      </div>
    ));
  }

  if (checkoutSucceeded || step === 'success') {
    const snap = successSnapshotRef.current;
    const resolvedOrderId = orderId ?? snap?.orderId;
    const resolvedOrderData = orderData ?? snap?.orderData;
    const resolvedPaid = paidAmounts ?? snap?.paidAmounts;
    const payIso = String(
      resolvedOrderData?.currency || acceptedOffer?.currency || resolveTicketCurrency(ticket)
    ).toUpperCase();
    const paySym = currencySymbol(payIso);
    return renderWithShabbatModal(portalCheckoutRoot(
      <div
        className="success-overlay"
        onPointerDown={handleOverlayPointerDown}
        onMouseDown={handleOverlayPointerDown}
        onClick={handleOverlayClick}
      >
        <div
          className="success-celebration"
          onPointerDown={stopCheckoutModalEvent}
          onMouseDown={stopCheckoutModalEvent}
          onClick={stopCheckoutModalEvent}
        >
          <div className="success-celebration-content">
            <div className="success-checkmark-large">
              <svg viewBox="0 0 100 100" className="checkmark-svg">
                <circle cx="50" cy="50" r="45" className="checkmark-circle" />
                <path d="M30 50 L45 65 L70 35" className="checkmark-path" />
              </svg>
            </div>
            <h1 className="success-title-large">הרכישה הושלמה</h1>
            <h2 className="success-subtitle">הזמנה אושרה בהצלחה!</h2>
            <p className="success-order-number">מספר הזמנה: #{resolvedOrderId}</p>
            
            <div className="success-ticket-summary">
              <h3>{ticket?.event_name || 'אירוע'}</h3>
              <div className="success-ticket-details">
                <p><strong>מיקום:</strong> {ticket?.event_venue || ticket?.venue || 'לא צוין'}</p>
                {isNegotiatedPrice && (
                  <p><strong>מחיר מוסכם:</strong> <span style={{color: '#10b981', fontSize: '0.9em'}}>{paySym}{formatAmountForCurrency(resolvedPaid?.baseAmount ?? effectivePrice, payIso)}</span></p>
                )}
                {quantity > 1 && (
                  <p><strong>כמות:</strong> {quantity}</p>
                )}
                {resolvedOrderData?.total_paid_by_buyer != null || resolvedOrderData?.final_negotiated_price != null ? (
                  <>
                    {resolvedOrderData?.final_negotiated_price != null && (
                      <p><strong>מחיר מוסכם (למוכר):</strong> {paySym}{formatAmountForCurrency(resolvedOrderData.final_negotiated_price, payIso)}</p>
                    )}
                    {resolvedOrderData?.buyer_service_fee != null && Number(resolvedOrderData.buyer_service_fee) > 0 && (
                      <p><strong>דמי ניהול ותפעול האתר ({feeConfig.serviceFeePercent}%):</strong> {paySym}{formatAmountForCurrency(resolvedOrderData.buyer_service_fee, payIso)}</p>
                    )}
                    <p><strong>סך הכל לתשלום:</strong> {paySym}{formatAmountForCurrency(resolvedOrderData.total_paid_by_buyer ?? resolvedOrderData.total_amount, payIso)}</p>
                  </>
                ) : resolvedPaid ? (
                  <>
                    <p><strong>מחיר הכרטיס:</strong> {paySym}{formatAmountForCurrency(resolvedPaid.baseAmount, payIso)}</p>
                    <p><strong>דמי ניהול ותפעול האתר ({feeConfig.serviceFeePercent}%):</strong> {paySym}{formatAmountForCurrency(grossServiceFee, payIso)}</p>
                    <p><strong>סך הכל לתשלום:</strong> {paySym}{formatAmountForCurrency(resolvedPaid.totalAmount, payIso)}</p>
                  </>
                ) : (
                  <>
                    <p><strong>מחיר הכרטיס:</strong> {paySym}{(negotiatedBundleBreakdown || listBreakdown)?.baseAmount != null ? formatAmountForCurrency((negotiatedBundleBreakdown || listBreakdown).baseAmount, payIso) : '—'}</p>
                    <p><strong>דמי ניהול ותפעול האתר ({feeConfig.serviceFeePercent}%):</strong> {paySym}{formatAmountForCurrency(grossServiceFee, payIso)}</p>
                    <p><strong>סך הכל לתשלום:</strong> {paySym}{(negotiatedBundleBreakdown || listBreakdown)?.totalAmount != null ? formatAmountForCurrency((negotiatedBundleBreakdown || listBreakdown).totalAmount, payIso) : '—'}</p>
                  </>
                )}
              </div>
            </div>

            {!user && (
              <div className="guest-post-purchase-panel" role="region" aria-label="הוראות לאורח">
                <p className="guest-post-purchase-lead">
                  <strong>הרכישה הושלמה ללא הרשמה.</strong> הורידו את קובץ הכרטיס כעת והשמרו אותו בטלפון או במחשב לפני האירוע.
                </p>
                <ul className="guest-post-purchase-list">
                  <li>לחצו על &quot;הורדת כרטיס&quot; — זה הכרטיס התקף לכניסה.</li>
                  <li>אם הזנתם אימייל בקופה, נשלח אליכם עותק (בדקו גם בתיקיית ספאם).</li>
                  <li>אין חובה להירשם; אפשר לפתוח חשבון מאוחר יותר כדי לראות הזמנות עתידיות בדשבורד.</li>
                </ul>
              </div>
            )}
            
            <div className="success-actions">
              <div className="success-download-buttons">
                {(() => {
                  const ticketIds = resolvedOrderData?.tickets?.length > 0
                    ? resolvedOrderData.tickets.map((t) => t.id)
                    : (resolvedOrderData?.ticket_ids?.length > 0 ? resolvedOrderData.ticket_ids : (ticket?.id ? [ticket.id] : []));
                  const CheckIcon = () => (
                    <span className="download-check-icon" aria-hidden="true">✓</span>
                  );
                  const DownloadIcon = () => (
                    <svg width="18" height="18" viewBox="0 0 20 20" fill="none" xmlns="http://www.w3.org/2000/svg">
                      <path d="M10 2V12M10 12L6 8M10 12L14 8M3 14V16C3 17.1 3.9 18 5 18H15C16.1 18 17 17.1 17 16V14" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"/>
                    </svg>
                  );
                  if (ticketIds.length > 1) {
                    return ticketIds.map((tid, idx) => (
                      <button
                        key={tid}
                        type="button"
                        onClick={() => handleDownloadPDF(tid, idx)}
                        className="success-download-button"
                        disabled={pdfDownloadBusyId != null}
                        data-e2e="checkout-success-pdf"
                      >
                        <CheckIcon />
                        <DownloadIcon />
                        {`הורד כרטיס ${idx + 1}`}
                      </button>
                    ));
                  }
                  if (ticketIds.length === 1) {
                    return (
                      <button
                        type="button"
                        onClick={() => handleDownloadPDF(ticketIds[0])}
                        className="success-download-button"
                        disabled={pdfDownloadBusyId != null}
                        data-e2e="checkout-success-pdf"
                      >
                        <CheckIcon />
                        <DownloadIcon />
                        הורדת כרטיס
                      </button>
                    );
                  }
                  return (
                    <button
                      type="button"
                      onClick={() => handleDownloadPDF(ticket?.id)}
                      className="success-download-button"
                      disabled={!ticket?.id || pdfDownloadBusyId != null}
                      data-e2e="checkout-success-pdf"
                    >
                      <CheckIcon />
                      <DownloadIcon />
                      הורדת כרטיס
                    </button>
                  );
                })()}
              </div>
              {user ? (
                <button
                  type="button"
                  onClick={() => {
                    navigate('/dashboard');
                    onClose();
                  }}
                  className="success-close-button success-primary-dashboard"
                >
                  מעבר לאזור האישי
                </button>
              ) : (
                <>
                  <button
                    type="button"
                    onClick={() => {
                      navigate('/');
                      onClose();
                    }}
                    className="success-close-button success-primary-dashboard"
                  >
                    חזרה לעמוד הבית
                  </button>
                  <button
                    type="button"
                    className="success-register-cta"
                    onClick={() => {
                      onClose();
                      openRegister();
                    }}
                  >
                    פתיחת חשבון (אופציונלי) — ניהול הזמנות
                  </button>
                </>
              )}
              <button onClick={handleClose} className="success-close-button" type="button">
                סגור
              </button>
            </div>
          </div>
        </div>
      </div>
    ));
  }

  // Payment screen — never after a completed checkout (even if step lags)
  if (step === 'payment' && !checkoutSucceeded) {
    return renderWithShabbatModal(portalCheckoutRoot(
      <div
        className="modal-overlay checkout-modal-overlay"
        onPointerDown={handleOverlayPointerDown}
        onMouseDown={handleOverlayPointerDown}
        onClick={handleOverlayClick}
      >
        <div
          className="modal-content checkout-modal-shell checkout-modal-shell--payment"
          onPointerDown={stopCheckoutModalEvent}
          onMouseDown={stopCheckoutModalEvent}
          onClick={stopCheckoutModalEvent}
        >
          <button type="button" className="close-button" onClick={handleClose} aria-label="סגירה">×</button>
          <p className="checkout-modal-brand">TradeTix</p>
          <div className="checkout-stepper" role="list" aria-label="שלבי קופה">
            <span className="checkout-step checkout-step--done" role="listitem">1 · פרטים</span>
            <span className="checkout-step-sep" aria-hidden>›</span>
            <span className="checkout-step checkout-step--active" role="listitem" aria-current="step">2 · תשלום</span>
          </div>
          <div className="secure-checkout-header">
            <svg width="20" height="20" viewBox="0 0 20 20" fill="none" xmlns="http://www.w3.org/2000/svg">
              <path d="M10 1L3 4V9C3 13.55 6.16 17.74 10 19C13.84 17.74 17 13.55 17 9V4L10 1Z" fill="currentColor"/>
              <path d="M8 9L9 10L12 7" stroke="white" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"/>
            </svg>
            <h2>{autoStartPayme ? 'מעביר לתשלום מאובטח' : 'תשלום מאובטח'}</h2>
          </div>
          {autoStartPayme && !showIdentityForm ? (
            <p className="checkout-autostart-status" role="status">
              {loading || paymentPhase !== 'idle'
                ? 'יוצרים הזמנה ומעבירים לעמוד התשלום…'
                : error
                  ? error
                  : 'שומרים את הכרטיס ומעבירים לתשלום…'}
            </p>
          ) : null}
          
          {/* Reservation Notice with Countdown Timer - at top */}
          <div className="reservation-notice reservation-timer-top">
            <div>
              <svg width="20" height="20" viewBox="0 0 20 20" fill="none" xmlns="http://www.w3.org/2000/svg">
                <path d="M10 1L3 4V9C3 13.55 6.16 17.74 10 19C13.84 17.74 17 13.55 17 9V4L10 1Z" fill="currentColor"/>
                <path d="M8 9L9 10L12 7" stroke="white" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"/>
              </svg>
              <span className="checkout-reservation-banner-label">
                {skipCartReserveForNegotiatedOffer
                  ? 'הצעה מאושרת — יש לך עד 24 שעות להשלים את התשלום, או שרוכש אחר יקנה את הכרטיס (המוקדם מביניהם). זמן נותר:'
                  : awaitingPayme
                    ? 'רכישה ישירה: הכרטיס שמור ל-10 דקות · זמן נותר:'
                    : 'רכישה ישירה: הכרטיס שמור ל-2 דקות · זמן נותר:'}
              </span>
              <span
                className={`timer-countdown ${
                  timeRemaining < (skipCartReserveForNegotiatedOffer ? 300 : 60) ? 'timer-warning' : ''
                } ${timeRemaining === 0 ? 'timer-expired' : ''}`}
              >
                {formatTime(timeRemaining)}
              </span>
            </div>
            <div className="progress-bar-container">
              <div 
                className="progress-bar-fill" 
                style={{ width: `${progressPercentage}%` }}
              />
            </div>
          </div>
          <BuyerTrustLine />

          {isLocalDev ? (
            <button
              type="button"
              className="checkout-mock-payment-btn checkout-mock-payment-btn--prominent"
              onClick={handleMockPayment}
              disabled={paymentSubmitDisabled}
              aria-busy={loading}
            >
              {loading
                ? (
                  <>
                    {paymentPhase === 'confirming_payment' ? 'מדמה תשלום…' : 'יוצר הזמנה…'}{' '}
                    <span className="button-spinner" aria-hidden />
                  </>
                )
                : 'סימולציית תשלום (פיתוח)'}
            </button>
          ) : null}

          <div className="ticket-summary">
            <h3>{ticket.event_name}</h3>
            <p>מיקום: {ticket.event_venue || ticket.venue}</p>
            
            {/* PDF Verified Badge */}
            {(ticket.has_pdf_file || ticket.pdf_file_url) && (
              <div className="pdf-verified-badge">
                <svg width="16" height="16" viewBox="0 0 20 20" fill="none" xmlns="http://www.w3.org/2000/svg">
                  <path d="M10 1L3 4V9C3 13.55 6.16 17.74 10 19C13.84 17.74 17 13.55 17 9V4L10 1Z" fill="currentColor"/>
                  <path d="M8 9L9 10L12 7" stroke="white" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"/>
                </svg>
                <span>PDF מאומת - הקובץ מוכן למסירה</span>
              </div>
            )}
            
            {/* Quantity Selector */}
            <div className="quantity-selector-group">
              <label htmlFor="quantity-select-payment">כמות כרטיסים:</label>
              {lockedQuantity ? (
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', flexDirection: 'row-reverse' }}>
                  <span style={{ 
                    padding: '0.875rem 1rem', 
                    border: '2px solid #e2e8f0', 
                    borderRadius: '8px', 
                    background: '#f8fafc',
                    fontWeight: '600',
                    color: '#475569'
                  }}>
                    {lockedQuantity} {lockedQuantity === 1 ? 'כרטיס' : 'כרטיסים'}
                  </span>
                  <span style={{ fontSize: '0.875rem', color: '#64748b', fontStyle: 'italic' }}>
                    (כמות נעולה לפי ההצעה)
                  </span>
                </div>
              ) : splitType === 'all' ? (
                <div className="locked-quantity-display">
                  <span>{availableQuantity} כרטיסים (חובה לקנות הכל יחד)</span>
                </div>
              ) : (
                <select
                  id="quantity-select-payment"
                  className="quantity-select"
                  value={quantity}
                  onChange={handleQuantityChange}
                  dir="rtl"
                >
                  {quantityOptions.map((num) => (
                    <option key={num} value={num}>
                      {num} {num === 1 ? 'כרטיס' : 'כרטיסים'}
                    </option>
                  ))}
                </select>
              )}
            </div>

            {allocatedSeatsText && (
              <div className="allocated-seats-display">
                מושבים מוקצים: {allocatedSeatsText}
              </div>
            )}

            <div className="price-breakdown">
              {isNegotiatedPrice && (
                <div className="negotiated-price-badge" style={{
                  padding: '0.75rem',
                  background: '#d1fae5',
                  borderRadius: '8px',
                  marginBottom: '1rem',
                  textAlign: 'center',
                  color: '#065f46',
                  fontSize: '0.9rem'
                }}>
                  ✓ מחיר מוסכם: {curSym}{formatAmountForCurrency(offerBaseAmountStr ?? effectivePrice, checkoutCurrency)} סה"כ ל-{quantity} כרטיסים (במקום {curSym}{getTicketPrice(ticket)} ליחידה)
                </div>
              )}
              {isNegotiatedPrice ? (
                <>
                  <div className="price-row">
                    <span>מחיר ליחידה:</span>
                    <span>{curSym}{negotiatedUnitBase != null ? formatAmountForCurrency(negotiatedUnitBase, checkoutCurrency) : formatAmountForCurrency(unitPriceForDisplay, checkoutCurrency)}</span>
                  </div>
                  <div className="price-row">
                    <span>כמות:</span>
                    <span>{quantity}</span>
                  </div>
                  {allocatedSeatsText && (
                    <div className="price-row allocated-seats-row">
                      <span>מושבים מוקצים:</span>
                      <span>{allocatedSeatsText}</span>
                    </div>
                  )}
                  <div className="price-row">
                    <span>מחיר הכרטיס:</span>
                    <span>{curSym}{negotiatedBundleBreakdown ? formatAmountForCurrency(negotiatedBundleBreakdown.baseAmount, checkoutCurrency) : formatAmountForCurrency(0, checkoutCurrency)}</span>
                  </div>
                  <div className="price-row">
                    <span>דמי ניהול ותפעול האתר ({feePercentLabel}%):</span>
                    <span>{curSym}{formatAmountForCurrency(grossServiceFee, checkoutCurrency)}</span>
                  </div>
                  {appliedCoupon ? (
                    <div className="price-row coupon-applied-row">
                      <span>הנחת קופון ({appliedCoupon.code})</span>
                      <span>−{curSym}{formatAmountForCurrency(negotiatedBundleBreakdown?.buyerDiscount ?? 0, checkoutCurrency)}</span>
                    </div>
                  ) : null}
                  <div className="price-row total-row">
                    <span>סך הכל לתשלום:</span>
                    <span>{curSym}{negotiatedBundleBreakdown ? formatAmountForCurrency(negotiatedBundleBreakdown.totalAmount, checkoutCurrency) : formatAmountForCurrency(0, checkoutCurrency)}</span>
                  </div>
                </>
              ) : (
                <>
                  <div className="price-row">
                    <span>מחיר הכרטיס:</span>
                    <span>{curSym}{formatAmountForCurrency(standardReceiptBaseTotal, checkoutCurrency)}</span>
                  </div>
                  <div className="price-row">
                    <span>כמות:</span>
                    <span>{quantity}</span>
                  </div>
                  {allocatedSeatsText && (
                    <div className="price-row allocated-seats-row">
                      <span>מושבים מוקצים:</span>
                      <span>{allocatedSeatsText}</span>
                    </div>
                  )}
                  <div className="price-row">
                    <span>דמי ניהול ותפעול האתר ({feePercentLabel}%):</span>
                    <span>{curSym}{formatAmountForCurrency(grossServiceFee, checkoutCurrency)}</span>
                  </div>
                  {appliedCoupon ? (
                    <div className="price-row coupon-applied-row">
                      <span>הנחת קופון ({appliedCoupon.code})</span>
                      <span>−{curSym}{formatAmountForCurrency(listBreakdown?.buyerDiscount ?? 0, checkoutCurrency)}</span>
                    </div>
                  ) : null}
                  <div className="price-row total-row">
                    <span>סך הכל לתשלום:</span>
                    <span>{curSym}{formatAmountForCurrency(standardReceiptTotalPay, checkoutCurrency)}</span>
                  </div>
                </>
              )}
              <CheckoutEscrowNote />
            </div>

            <CheckoutCouponField inputId="checkout-coupon-input" {...couponFieldProps} />
          </div>
          
          <form onSubmit={handlePaymentSubmit} className="payment-form">
            {!usePayme ? (
              <>
                <div className="form-group">
                  <label htmlFor="cardholderName">שם בעל הכרטיס *</label>
                  <input
                    type="text"
                    id="cardholderName"
                    name="cardholderName"
                    value={paymentForm.cardholderName}
                    onChange={handlePaymentChange}
                    required
                    placeholder="שם פרטי ומשפחה"
                    dir="rtl"
                  />
                </div>

                <div className="form-group">
                  <label htmlFor="cardNumber">מספר כרטיס *</label>
                  <input
                    type="text"
                    id="cardNumber"
                    name="cardNumber"
                    value={paymentForm.cardNumber}
                    onChange={handlePaymentChange}
                    required
                    placeholder="1234 5678 9012 3456"
                    maxLength="19"
                    dir="ltr"
                  inputMode="numeric"
                  autoComplete="cc-number"
                  />
                </div>

                <div className="form-row">
                  <div className="form-group">
                    <label htmlFor="expiryDate">תאריך תפוגה *</label>
                    <input
                      type="text"
                      id="expiryDate"
                      name="expiryDate"
                      value={paymentForm.expiryDate}
                      onChange={handlePaymentChange}
                      required
                      placeholder="MM/YY"
                      maxLength="5"
                      dir="ltr"
                      inputMode="numeric"
                      autoComplete="cc-exp"
                    />
                  </div>

                  <div className="form-group">
                    <label htmlFor="cvv">CVV *</label>
                    <input
                      type="text"
                      id="cvv"
                      name="cvv"
                      value={paymentForm.cvv}
                      onChange={handlePaymentChange}
                      required
                      placeholder="123"
                      maxLength="4"
                      dir="ltr"
                      inputMode="numeric"
                      autoComplete="cc-csc"
                    />
                  </div>
                </div>

                <p className="payment-note">
                  <small>מצב פיתוח פנימי בלבד. בסביבת production התשלום מתבצע בעמוד התשלום המאובטח.</small>
                </p>
              </>
            ) : null}
            
            {error && (
              <div className="error-message" role="alert">
                {error || 'שגיאה לא ידועה'}
              </div>
            )}

            {showIdentityForm ? (
              <BuyerIdentityInlineForm
                user={user}
                initialFirstName={identityOverride?.firstName || (user ? user.first_name : guestForm.firstName)}
                initialLastName={identityOverride?.lastName || (user ? user.last_name : guestForm.lastName)}
                initialPhone={identityOverride?.phone || (user ? user.phone_number : guestForm.phone)}
                missingFields={
                  user
                    ? buyerMissingPaymeFields({
                        ...user,
                        first_name: identityOverride?.firstName ?? user.first_name,
                        last_name: identityOverride?.lastName ?? user.last_name,
                        phone_number: identityOverride?.phone ?? user.phone_number,
                      })
                    : ['phone']
                }
                onCancel={() => {
                  setShowIdentityForm(false);
                  setRetryPayAfterIdentity(false);
                }}
                onSaved={async ({ firstName, lastName, phone }) => {
                  const next = { firstName, lastName, phone };
                  identityOverrideRef.current = next;
                  setIdentityOverride(next);
                  if (!user) {
                    setGuestForm((prev) => ({
                      ...prev,
                      firstName,
                      lastName,
                      phone,
                    }));
                  } else {
                    try {
                      await refreshProfile?.();
                    } catch {
                      /* ignore */
                    }
                  }
                  setShowIdentityForm(false);
                  setError('');
                  if (retryPayAfterIdentity) {
                    setRetryPayAfterIdentity(false);
                    await executeCheckout(false);
                  }
                }}
              />
            ) : null}

            <div className="button-group checkout-buttons-row modal-actions">
              <button
                type="button"
                onClick={() => setStep('info')}
                className="back-button checkout-row-btn modal-action-secondary"
                disabled={loading || reservationInitializing || timeRemaining === 0}
              >
                חזרה
              </button>
              <button
                type="submit"
                disabled={paymentSubmitDisabled}
                aria-busy={loading}
                className="checkout-button checkout-row-btn modal-action-primary"
              >
                {loading
                  ? paymentPhase === 'creating_order'
                    ? (
                      <>
                        יוצר הזמנה… <span className="button-spinner" aria-hidden />
                      </>
                    )
                    : paymentPhase === 'redirecting'
                      ? (
                        <>
                          מעבירים לעמוד התשלום… <span className="button-spinner" aria-hidden />
                        </>
                      )
                      : paymentPhase === 'confirming_payment'
                        ? (
                          <>
                            מעבד תשלום… <span className="button-spinner" aria-hidden />
                          </>
                        )
                        : (
                          <>
                            מעבד… <span className="button-spinner" aria-hidden />
                          </>
                        )
                  : reservationInitializing || waitingForReservation
                    ? 'שומר כרטיס…'
                    : timeRemaining === 0
                    ? 'זמן פג'
                    : usePayme
                      ? 'המשך לתשלום'
                      : 'השלמת תשלום'}
              </button>
            </div>
            <CheckoutBuyerProtection />
            <CheckoutSecureBadges />
          </form>
        </div>
      </div>
    ));
  }

  // Info screen (initial)
  return renderWithShabbatModal(portalCheckoutRoot(
      <div
        className="modal-overlay checkout-modal-overlay"
        onPointerDown={handleOverlayPointerDown}
        onMouseDown={handleOverlayPointerDown}
        onClick={handleOverlayClick}
      >
        <div
          className="modal-content checkout-modal-shell checkout-modal-shell--info"
          onPointerDown={stopCheckoutModalEvent}
          onMouseDown={stopCheckoutModalEvent}
          onClick={stopCheckoutModalEvent}
        >
        <button type="button" className="close-button" onClick={handleClose} aria-label="סגירה">×</button>
        <p className="checkout-modal-brand">TradeTix</p>
        <div className="checkout-stepper" role="list" aria-label="שלבי קופה">
          <span className="checkout-step checkout-step--active" role="listitem" aria-current="step">שלב 1 מתוך 2 · פרטים</span>
          <span className="checkout-step-sep" aria-hidden>›</span>
          <span className="checkout-step" role="listitem">שלב 2 · תשלום</span>
        </div>
        <div className="secure-checkout-header">
          <svg width="20" height="20" viewBox="0 0 20 20" fill="none" xmlns="http://www.w3.org/2000/svg">
            <path d="M10 1L3 4V9C3 13.55 6.16 17.74 10 19C13.84 17.74 17 13.55 17 9V4L10 1Z" fill="currentColor"/>
            <path d="M8 9L9 10L12 7" stroke="white" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"/>
          </svg>
          <h2>סיכום והמשך לתשלום</h2>
        </div>
        <BuyerTrustLine />
        
        
          <div className="ticket-summary">
            <h3>{ticket.event_name}</h3>
            <p>מיקום: {ticket.event_venue || ticket.venue}</p>
            
            {/* Quantity Selector */}
            <div className="quantity-selector-group">
              <label htmlFor="quantity-select-info">כמות כרטיסים:</label>
              {lockedQuantity ? (
                <div style={{ display: 'flex', justifyContent: 'center', alignItems: 'center' }}>
                  <span style={{ 
                    padding: '0.875rem 1rem', 
                    border: '2px solid #e2e8f0', 
                    borderRadius: '8px', 
                    background: '#f8fafc',
                    fontWeight: '600',
                    color: '#475569'
                  }}>
                    {lockedQuantity} {lockedQuantity === 1 ? 'כרטיס' : 'כרטיסים'}
                  </span>
                </div>
              ) : splitType === 'all' ? (
                <div className="locked-quantity-display">
                  <span>{availableQuantity} כרטיסים (חובה לקנות הכל יחד)</span>
                </div>
              ) : (
                <select
                  id="quantity-select-info"
                  className="quantity-select"
                  value={quantity}
                  onChange={handleQuantityChange}
                  dir="rtl"
                >
                  {quantityOptions.map((num) => (
                    <option key={num} value={num}>
                      {num} {num === 1 ? 'כרטיס' : 'כרטיסים'}
                    </option>
                  ))}
                </select>
              )}
            </div>

            <div className="price-breakdown">
              {isNegotiatedPrice && (
                <div className="negotiated-price-badge" style={{
                  padding: '0.75rem',
                  background: '#d1fae5',
                  borderRadius: '8px',
                  marginBottom: '1rem',
                  textAlign: 'center',
                  color: '#065f46',
                  fontSize: '0.9rem'
                }}>
                  ✓ מחיר מוסכם: {curSym}{formatAmountForCurrency(effectivePrice, checkoutCurrency)} סה"כ ל-{quantity} כרטיסים (במקום {curSym}{getTicketPrice(ticket)} ליחידה)
                </div>
              )}
              {isNegotiatedPrice ? (
                <>
                  <div className="price-row">
                    <span>מחיר ליחידה:</span>
                    <span>{curSym}{negotiatedUnitBase != null ? formatAmountForCurrency(negotiatedUnitBase, checkoutCurrency) : formatAmountForCurrency(unitPriceForDisplay, checkoutCurrency)}</span>
                  </div>
                  <div className="price-row">
                    <span>כמות:</span>
                    <span>{quantity}</span>
                  </div>
                  {allocatedSeatsText && (
                    <div className="price-row allocated-seats-row">
                      <span>מושבים מוקצים:</span>
                      <span>{allocatedSeatsText}</span>
                    </div>
                  )}
                  <div className="price-row">
                    <span>מחיר הכרטיס:</span>
                    <span>{curSym}{negotiatedBundleBreakdown ? formatAmountForCurrency(negotiatedBundleBreakdown.baseAmount, checkoutCurrency) : formatAmountForCurrency(0, checkoutCurrency)}</span>
                  </div>
                  <div className="price-row">
                    <span>דמי ניהול ותפעול האתר ({feePercentLabel}%):</span>
                    <span>{curSym}{formatAmountForCurrency(grossServiceFee, checkoutCurrency)}</span>
                  </div>
                  {appliedCoupon ? (
                    <div className="price-row coupon-applied-row">
                      <span>הנחת קופון ({appliedCoupon.code})</span>
                      <span>−{curSym}{formatAmountForCurrency(negotiatedBundleBreakdown?.buyerDiscount ?? 0, checkoutCurrency)}</span>
                    </div>
                  ) : null}
                  <div className="price-row total-row">
                    <span>סך הכל לתשלום:</span>
                    <span>{curSym}{negotiatedBundleBreakdown ? formatAmountForCurrency(negotiatedBundleBreakdown.totalAmount, checkoutCurrency) : formatAmountForCurrency(0, checkoutCurrency)}</span>
                  </div>
                </>
              ) : (
                <>
                  <div className="price-row">
                    <span>מחיר הכרטיס:</span>
                    <span>{curSym}{formatAmountForCurrency(standardReceiptBaseTotal, checkoutCurrency)}</span>
                  </div>
                  <div className="price-row">
                    <span>כמות:</span>
                    <span>{quantity}</span>
                  </div>
                  {allocatedSeatsText && (
                    <div className="price-row allocated-seats-row">
                      <span>מושבים מוקצים:</span>
                      <span>{allocatedSeatsText}</span>
                    </div>
                  )}
                  <div className="price-row">
                    <span>דמי ניהול ותפעול האתר ({feePercentLabel}%):</span>
                    <span>{curSym}{formatAmountForCurrency(grossServiceFee, checkoutCurrency)}</span>
                  </div>
                  {appliedCoupon ? (
                    <div className="price-row coupon-applied-row">
                      <span>הנחת קופון ({appliedCoupon.code})</span>
                      <span>−{curSym}{formatAmountForCurrency(listBreakdown?.buyerDiscount ?? 0, checkoutCurrency)}</span>
                    </div>
                  ) : null}
                  <div className="price-row total-row">
                    <span>סך הכל לתשלום:</span>
                    <span>{curSym}{formatAmountForCurrency(standardReceiptTotalPay, checkoutCurrency)}</span>
                  </div>
                </>
              )}
              <CheckoutEscrowNote />
            </div>

            <CheckoutCouponField inputId="checkout-coupon-input-info" {...couponFieldProps} />
          </div>

        {user ? (
          <div className="user-checkout">
            <p>מחובר כ: <strong>{user.username}</strong></p>
            <p>אימייל: <strong>{user.email}</strong></p>
            <CheckoutLegalAcceptance
              id="checkout-legal-acceptance-info"
              checked={legalAccepted}
              onChange={(next) => {
                setLegalAccepted(next);
                if (next) {
                  setLegalError('');
                  setError('');
                }
              }}
              error={legalError}
            />
            <MarketingConsentCheckbox
              id="checkout-marketing-consent"
              checked={agreedToMarketing}
              onChange={setAgreedToMarketing}
            />
            {error && (
              <div className="error-message" role="alert">
                {error || 'שגיאה לא ידועה'}
              </div>
            )}
            <CheckoutBuyerProtection />
            <div className="button-group checkout-buttons-row modal-actions">
              <CheckoutDecisionStrip
                total={`${curSym}${infoTotalDisplay}`}
                timerText={holdTimerLabel(timeRemaining)}
                hint={infoDisabledHint}
                hintId="checkout-info-hint"
              />
              <button
                type="button"
                onClick={handleClose}
                className="back-button checkout-row-btn modal-action-secondary"
                disabled={loading || infoStepBusy}
              >
                ביטול
              </button>
              <button
                type="button"
                onClick={handleInfoSubmit}
                disabled={infoSubmitDisabled}
                aria-busy={loading || infoStepBusy}
                aria-describedby={infoDisabledHint ? 'checkout-info-hint' : undefined}
                className="checkout-button checkout-row-btn modal-action-primary"
              >
              {loading || infoStepBusy ? (
                <>
                  מעבירים לעמוד התשלום… <span className="button-spinner" aria-hidden />
                </>
              ) : reservationInitializing || (!skipCartReserveForNegotiatedOffer && !reservationActive) ? (
                'שומר כרטיס…'
              ) : timeRemaining === 0 ? (
                'זמן פג'
              ) : (
                'המשך לתשלום'
              )}
            </button>
            </div>
          </div>
        ) : (
          <div className="guest-checkout">
            <p>
              המשך כאורח או{' '}
              <button type="button" className="auth-text-link" onClick={openLogin}>
                התחבר
              </button>{' '}
              לחשבון שלך
            </p>
            <form onSubmit={handleInfoSubmit}>
              <div className="form-group">
                <label htmlFor="firstName">שם פרטי</label>
                <input
                  type="text"
                  id="firstName"
                  name="firstName"
                  value={guestForm.firstName}
                  onChange={handleGuestChange}
                  placeholder="ישראל"
                  autoComplete="given-name"
                />
              </div>
              <div className="form-group">
                <label htmlFor="lastName">שם משפחה</label>
                <input
                  type="text"
                  id="lastName"
                  name="lastName"
                  value={guestForm.lastName}
                  onChange={handleGuestChange}
                  placeholder="ישראלי"
                  autoComplete="family-name"
                />
              </div>
              <div className="form-group">
                <label htmlFor="email">אימייל *</label>
                <input
                  type="email"
                  id="email"
                  name="email"
                  value={guestForm.email}
                  onChange={handleGuestChange}
                  required
                  placeholder="your.email@example.com"
                  inputMode="email"
                  autoComplete="email"
                  autoCapitalize="none"
                  autoCorrect="off"
                  spellCheck="false"
                />
              </div>
              <div className="form-group">
                <label htmlFor="phone">מספר טלפון *</label>
                <input
                  type="tel"
                  id="phone"
                  name="phone"
                  value={guestForm.phone}
                  onChange={handleGuestChange}
                  required
                  placeholder="050-1234567"
                  inputMode="tel"
                  autoComplete="tel"
                />
              </div>
              <CheckoutLegalAcceptance
                id="checkout-legal-acceptance-info-guest"
                checked={legalAccepted}
                onChange={(next) => {
                  setLegalAccepted(next);
                  if (next) {
                    setLegalError('');
                    setError('');
                  }
                }}
                error={legalError}
              />
              <MarketingConsentCheckbox
                id="checkout-marketing-consent-guest"
                checked={agreedToMarketing}
                onChange={setAgreedToMarketing}
              />
              {error && (
              <div className="error-message" role="alert">
                {error || 'שגיאה לא ידועה'}
              </div>
            )}
              <CheckoutBuyerProtection />
              <div className="button-group checkout-buttons-row modal-actions">
                <CheckoutDecisionStrip
                  total={`${curSym}${infoTotalDisplay}`}
                  timerText={holdTimerLabel(timeRemaining)}
                  hint={infoDisabledHint}
                  hintId="checkout-info-hint"
                />
                <button
                  type="button"
                  onClick={handleClose}
                  className="back-button checkout-row-btn modal-action-secondary"
                  disabled={loading || infoStepBusy}
                >
                  ביטול
                </button>
                <button
                  type="submit"
                  disabled={infoSubmitDisabled}
                  aria-busy={loading || infoStepBusy}
                aria-describedby={infoDisabledHint ? 'checkout-info-hint' : undefined}
                  className="checkout-button checkout-row-btn modal-action-primary"
                >
                {loading || infoStepBusy ? (
                  <>
                    מעבירים לעמוד התשלום… <span className="button-spinner" aria-hidden />
                  </>
                ) : reservationInitializing || (!skipCartReserveForNegotiatedOffer && !reservationActive) ? (
                  'שומר כרטיס…'
                ) : timeRemaining === 0 ? (
                  'זמן פג'
                ) : (
                  'המשך לתשלום'
                )}
              </button>
              </div>
            </form>
          </div>
        )}
      </div>
    </div>
  ));
};

export default CheckoutModal;
