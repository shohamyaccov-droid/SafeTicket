/**
 * Money: buyer total = base + buyer service fee, quantized like backend (agorot/cents).
 * Currency follows Event.country → ISO 4217 (same mapping as backend users/currency.py).
 */

import {
  AFFILIATE_BUYER_DISCOUNT_PERCENT,
  AFFILIATE_COMMISSION_PERCENT,
  AFFILIATE_PLATFORM_NET_PERCENT,
  BUYER_FEE_PERCENT_WITH_COUPON,
  BUYER_SERVICE_FEE_PERCENT,
} from '../constants/pricing';

/** @param {string|null|undefined} countryCode */
export function iso4217FromCountry(countryCode) {
  const c = String(countryCode ?? 'IL').trim().toUpperCase();
  const code = c || 'IL';
  if (code === 'IL') return 'ILS';
  if (code === 'US') return 'USD';
  if (code === 'GB') return 'GBP';
  if (['DE', 'FR', 'ES', 'IT', 'GR', 'CY'].includes(code)) return 'EUR';
  if (code === 'AE') return 'USD';
  return 'ILS';
}

/** @param {string|null|undefined} iso */
export function currencySymbol(iso) {
  const u = String(iso || 'ILS').toUpperCase();
  const map = { ILS: '₪', USD: '$', GBP: '£', EUR: '€' };
  return map[u] || u;
}

/**
 * Ticket / nested event from API — prefer explicit `currency`, else event.country.
 * @param {Record<string, unknown>|null|undefined} ticket
 */
export function resolveTicketCurrency(ticket) {
  if (!ticket || typeof ticket !== 'object') return 'ILS';
  const cur = ticket.currency;
  if (cur && typeof cur === 'string') return cur.toUpperCase();
  const ev = ticket.event;
  if (ev && typeof ev === 'object') {
    if (ev.currency && typeof ev.currency === 'string') return String(ev.currency).toUpperCase();
    if (ev.country) return iso4217FromCountry(ev.country);
  }
  return 'ILS';
}

/**
 * @param {number|string} price
 * @param {string} [iso='ILS']
 */
export function formatAmountForCurrency(price, iso = 'ILS') {
  const u = String(iso || 'ILS').toUpperCase();
  const numPrice = typeof price === 'string' ? parseFloat(price) : Number(price);
  if (!Number.isFinite(numPrice)) return u === 'ILS' ? '0' : '0.00';

  const rounded = Math.round(numPrice * 100) / 100;
  if (u === 'ILS') {
    if (Number.isInteger(rounded) || Math.abs(rounded - Math.round(rounded)) < 1e-9) {
      return String(Math.round(rounded));
    }
    return rounded.toFixed(2);
  }
  if (Number.isInteger(rounded) || Math.abs(rounded - Math.round(rounded)) < 1e-9) {
    return String(Math.round(rounded));
  }
  return rounded.toFixed(2);
}

/**
 * Public listing display only: hide agorot/cents (₪266 not ₪266.43).
 * Do not use this for checkout, cart, or payment payloads — those keep exact totals.
 */
export function formatListingAmountForCurrency(price, iso = 'ILS') {
  const numPrice = typeof price === 'string' ? parseFloat(price) : Number(price);
  if (!Number.isFinite(numPrice)) return '0';
  const locale = String(iso || 'ILS').toUpperCase() === 'ILS' ? 'he-IL' : 'en-US';
  return new Intl.NumberFormat(locale, {
    maximumFractionDigits: 0,
    useGrouping: false,
  }).format(numPrice);
}

/** Whole units when the amount is whole, otherwise exactly 2 decimals (e.g. 96.30). */
export function formatExactAmountForCurrency(price, iso = 'ILS') {
  const numPrice = typeof price === 'string' ? parseFloat(price) : Number(price);
  if (!Number.isFinite(numPrice)) return '0';
  const cents = Math.round(numPrice * 100);
  const whole = cents % 100 === 0;
  const locale = String(iso || 'ILS').toUpperCase() === 'ILS' ? 'he-IL' : 'en-US';
  return new Intl.NumberFormat(locale, {
    minimumFractionDigits: whole ? 0 : 2,
    maximumFractionDigits: whole ? 0 : 2,
    useGrouping: false,
  }).format(cents / 100);
}

/** Symbol + listing amount (whole units). */
export function formatListingMoney(amount, iso = 'ILS') {
  return `${currencySymbol(iso)}${formatListingAmountForCurrency(amount, iso)}`;
}

/** Symbol + amount (no separate ISO code — use alongside labels when needed). */
export function formatMoney(amount, iso = 'ILS') {
  return `${currencySymbol(iso)}${formatAmountForCurrency(amount, iso)}`;
}

/**
 * Raw listing base from API fields (before display formatting).
 * @param {Record<string, unknown>|null|undefined} ticket
 */
export function getTicketBaseNumeric(ticket) {
  if (!ticket) return 0;
  const raw = ticket.asking_price ?? ticket.original_price ?? ticket.price ?? 0;
  const n = parseFloat(String(raw));
  return Number.isFinite(n) ? n : 0;
}

/**
 * @param {Record<string, unknown>|null|undefined} ticket
 */
export function getTicketPrice(ticket) {
  if (!ticket) return '0';
  const cur = resolveTicketCurrency(ticket);
  return formatAmountForCurrency(getTicketBaseNumeric(ticket), cur);
}

/**
 * Buyer checkout total (face value + service fee). Used in CheckoutModal, not browse listings.
 */
export function buyerAllInFromTicket(ticket, serviceFeePercent = BUYER_SERVICE_FEE_PERCENT) {
  const cur = resolveTicketCurrency(ticket);
  const charge = buyerChargeFromBase(getTicketBaseNumeric(ticket), serviceFeePercent);
  return {
    ...charge,
    currency: cur,
    // Exact amount the buyer is charged: never round a fee-inclusive price down.
    formattedTotal: formatExactAmountForCurrency(charge.totalAmount, cur),
  };
}

/**
 * Negotiation / offer row from API (amount + currency).
 * @param {Record<string, unknown>|null|undefined} offer
 * @param {string} [fallbackCurrency='ILS']
 */
export function formatOfferAmount(offer, fallbackCurrency = 'ILS') {
  const cur = (offer && typeof offer.currency === 'string' && offer.currency) || fallbackCurrency;
  const n = parseFloat(String(offer?.amount ?? 0));
  return formatAmountForCurrency(Number.isFinite(n) ? n : 0, cur);
}

/**
 * @param {number|string} baseInput - Seller-facing base (per unit or bundle) in listing currency
 * @param {number} [serviceFeePercent=BUYER_SERVICE_FEE_PERCENT]
 * @returns {{ baseAmount: number, serviceFee: number, totalAmount: number }}
 */
export function buyerChargeFromBase(baseInput, serviceFeePercent = BUYER_SERVICE_FEE_PERCENT) {
  const raw = parseFloat(String(baseInput ?? 0));
  if (!Number.isFinite(raw) || raw <= 0) {
    return { baseAmount: 0, serviceFee: 0, totalAmount: 0 };
  }
  const feePct = Number.isFinite(Number(serviceFeePercent))
    ? Number(serviceFeePercent)
    : BUYER_SERVICE_FEE_PERCENT;
  const base = Math.round(raw * 100) / 100;
  const baseAg = Math.round(base * 100);
  const feeAg = Math.round((baseAg * feePct) / 100);
  const totalAg = baseAg + feeAg;
  return {
    baseAmount: baseAg / 100,
    serviceFee: feeAg / 100,
    totalAmount: totalAg / 100,
  };
}

/**
 * Deduct a fixed coupon amount from the normal buyer total. The server remains
 * authoritative; this mirrors its calculation for immediate checkout feedback.
 * @param {number|string} baseInput
 * @param {number|string} discountInput
 * @param {number} [serviceFeePercent=BUYER_SERVICE_FEE_PERCENT]
 */
export function buyerChargeFromBaseWithFixedCoupon(
  baseInput,
  discountInput,
  serviceFeePercent = BUYER_SERVICE_FEE_PERCENT,
) {
  const standard = buyerChargeFromBase(baseInput, serviceFeePercent);
  const rawDiscount = parseFloat(String(discountInput ?? 0));
  const configured = Number.isFinite(rawDiscount) ? Math.max(rawDiscount, 0) : 0;
  const discountAg = Math.min(
    Math.round(configured * 100),
    Math.round(standard.totalAmount * 100)
  );
  return {
    ...standard,
    buyerDiscount: discountAg / 100,
    totalAmount: Math.max(0, Math.round(standard.totalAmount * 100) - discountAg) / 100,
  };
}

/**
 * Coupon checkout using GlobalFeeSettings client defaults
 * (buyer pays base + BUYER_FEE_PERCENT_WITH_COUPON).
 * @param {number|string} baseInput
 * @param {{
 *   feeWithCouponPercent?: number,
 *   discountPercent?: number,
 *   affiliatePercent?: number,
 *   platformNetPercent?: number,
 * }} [rates]
 * @returns {{
 *   baseAmount: number,
 *   serviceFee: number,
 *   buyerDiscount: number,
 *   affiliateCommission: number,
 *   platformNetFee: number,
 *   totalAmount: number,
 * }}
 */
export function buyerChargeFromBaseWithAffiliateCoupon(baseInput, rates = {}) {
  const raw = parseFloat(String(baseInput ?? 0));
  if (!Number.isFinite(raw) || raw <= 0) {
    return {
      baseAmount: 0,
      serviceFee: 0,
      buyerDiscount: 0,
      affiliateCommission: 0,
      platformNetFee: 0,
      totalAmount: 0,
    };
  }
  const feeWithCoupon =
    Number.isFinite(Number(rates.feeWithCouponPercent))
      ? Number(rates.feeWithCouponPercent)
      : BUYER_FEE_PERCENT_WITH_COUPON;
  const discountPct =
    Number.isFinite(Number(rates.discountPercent))
      ? Number(rates.discountPercent)
      : AFFILIATE_BUYER_DISCOUNT_PERCENT;
  const affiliatePct =
    Number.isFinite(Number(rates.affiliatePercent))
      ? Number(rates.affiliatePercent)
      : AFFILIATE_COMMISSION_PERCENT;
  const platformPct =
    Number.isFinite(Number(rates.platformNetPercent))
      ? Number(rates.platformNetPercent)
      : AFFILIATE_PLATFORM_NET_PERCENT;
  const base = Math.round(raw * 100) / 100;
  const baseAg = Math.round(base * 100);
  const feeAg = Math.round((baseAg * feeWithCoupon) / 100);
  const discountAg = Math.round((baseAg * discountPct) / 100);
  const affiliateAg = Math.round((baseAg * affiliatePct) / 100);
  const platformAg = Math.round((baseAg * platformPct) / 100);
  return {
    baseAmount: baseAg / 100,
    serviceFee: feeAg / 100,
    buyerDiscount: discountAg / 100,
    affiliateCommission: affiliateAg / 100,
    platformNetFee: platformAg / 100,
    totalAmount: (baseAg + feeAg) / 100,
  };
}

/**
 * Format numeric price for display: whole units when integer-like; else 2 decimals.
 * @deprecated Prefer formatAmountForCurrency(price, resolveTicketCurrency(ticket)) for locale-aware display.
 */
export const formatPrice = (price) => {
  if (price === null || price === undefined || price === '') {
    return '0';
  }

  const priceStr = typeof price === 'string' ? price : String(price);
  const numPrice = parseFloat(priceStr);

  if (isNaN(numPrice)) {
    return '0';
  }

  const rounded = Math.round(numPrice * 100) / 100;
  if (Number.isInteger(rounded) || Math.abs(rounded - Math.round(rounded)) < 1e-9) {
    return String(Math.round(rounded));
  }
  return rounded.toFixed(2);
};

/**
 * Single listing unit: total buyer pays for one ticket at list/negotiated unit base.
 */
export const getUnitPriceWithFee = (basePrice) => {
  const { totalAmount } = buyerChargeFromBase(basePrice);
  return totalAmount;
};

/**
 * Buyer service fee for one unit (total − base).
 */
export const getBuyerServiceFeeShekels = (basePrice) => {
  const { serviceFee } = buyerChargeFromBase(basePrice);
  return serviceFee;
};

/**
 * Total for quantity: buyer service fee on (unit base × qty) subtotal.
 */
export const getTotalWithFee = (basePrice, quantity, serviceFeePercent = BUYER_SERVICE_FEE_PERCENT) => {
  const qty = typeof quantity === 'string' ? parseInt(quantity, 10) : Number(quantity);
  if (isNaN(qty) || qty <= 0) return 0;
  const unit = parseFloat(String(basePrice ?? 0));
  if (isNaN(unit) || unit <= 0) return 0;
  const baseSubtotal = Math.round(unit * qty * 100) / 100;
  const { totalAmount } = buyerChargeFromBase(baseSubtotal, serviceFeePercent);
  return totalAmount;
};

export const calculateBaseAmount = (unitPrice, quantity) => {
  const priceStr = typeof unitPrice === 'string' ? unitPrice : String(unitPrice);
  const price = parseFloat(priceStr);
  const qty = typeof quantity === 'string' ? parseInt(quantity, 10) : Number(quantity);

  if (isNaN(price) || isNaN(qty) || price <= 0 || qty <= 0) {
    return '0.00';
  }

  const baseAmount = price * qty;
  return parseFloat(baseAmount.toFixed(2)).toFixed(2);
};

export const calculateServiceFee = (baseAmount, serviceFeePercent = BUYER_SERVICE_FEE_PERCENT) => {
  const amountStr = typeof baseAmount === 'string' ? baseAmount : String(baseAmount);
  const amount = parseFloat(amountStr);

  if (isNaN(amount) || amount <= 0) {
    return '0.00';
  }

  const { serviceFee } = buyerChargeFromBase(amount);
  return serviceFee.toFixed(2);
};

export const calculateTotalWithFee = (unitPrice, quantity, serviceFeePercent = BUYER_SERVICE_FEE_PERCENT) => {
  const baseAmount = calculateBaseAmount(unitPrice, quantity);
  const { totalAmount } = buyerChargeFromBase(parseFloat(baseAmount));
  return totalAmount.toFixed(2);
};
