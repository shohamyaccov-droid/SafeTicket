"""
Payme (Payme.io) marketplace / platform integration — test/sandbox first.

Docs vary by merchant onboarding; we POST JSON to PAYME_GENERATE_SALE_URL (default test host)
and merge PAYME_EXTRA_BODY_JSON so ops can align with Payme support without redeploying.

Escrow: prefer authorize / non-capture flow (see PAYME_EXTRA_BODY_JSON defaults in settings).
"""
from __future__ import annotations

import json
import logging
import hashlib
import time
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

import requests
from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.utils import OperationalError
from django.utils import timezone

logger = logging.getLogger(__name__)

QUANT = Decimal('0.01')


def _short_hash(value: Any) -> str:
    raw = str(value or '').encode('utf-8', errors='ignore')
    return hashlib.sha256(raw).hexdigest()[:12]


def _sanitize_payme_log_value(key: str, value: Any) -> Any:
    key_l = str(key).lower()
    if any(part in key_l for part in ('secret', 'token', 'key', 'authorization', 'signature')):
        return '***'
    if any(part in key_l for part in ('email', 'phone', 'buyer', 'payee')):
        return '***'
    if 'url' in key_l:
        return '<url>'
    if any(part in key_l for part in ('transaction', 'sale_id', 'tid')) or key_l == 'id':
        return f'hash:{_short_hash(value)}' if value else ''
    if any(part in key_l for part in ('amount', 'price', 'commission', 'total')):
        return '<amount>'
    if isinstance(value, dict):
        return _sanitize_payme_log_payload(value)
    if isinstance(value, list):
        return f'<list:{len(value)}>'
    if isinstance(value, (str, int, float, bool)) or value is None:
        if key_l in ('status', 'normalized', 'currency', 'reason', 'http', 'merchant_order_id'):
            return value
        return '<present>' if value not in (None, '', False) else value
    return f'<{value.__class__.__name__}>'


def _sanitize_payme_log_payload(payload: Any) -> Any:
    if isinstance(payload, dict):
        return {str(k): _sanitize_payme_log_value(str(k), v) for k, v in payload.items()}
    if isinstance(payload, list):
        return f'<list:{len(payload)}>'
    if payload is None:
        return None
    return f'<{payload.__class__.__name__}>'


def _money_to_agorot(amount: Decimal | str | float | int) -> int:
    d = Decimal(str(amount)).quantize(QUANT, rounding=ROUND_HALF_UP)
    return int(d * 100)


def _dev_payme_payload(payload: Any) -> Any:
    """Sandbox-friendly payload view: keep status/ids, mask secrets and PII."""
    if isinstance(payload, dict):
        out: dict[str, Any] = {}
        for k, v in payload.items():
            kl = str(k).lower()
            if any(part in kl for part in ('secret', 'signature', 'api_key', 'authorization', 'password')):
                out[str(k)] = '***'
            elif any(part in kl for part in ('email', 'phone', 'buyer_name')):
                out[str(k)] = '***'
            elif isinstance(v, dict):
                out[str(k)] = _dev_payme_payload(v)
            elif isinstance(v, list):
                out[str(k)] = [_dev_payme_payload(x) if isinstance(x, dict) else x for x in v[:20]]
            else:
                out[str(k)] = v
        return out
    return payload


def log_payme_dev(stage: str, *, order_id: int | None = None, **fields: Any) -> None:
    """
    Verbose Payme trace when DEBUG=True (logger + stdout) for sandbox E2E QA.
    Never logs API secrets; emails are masked.
    """
    if not getattr(settings, 'DEBUG', False):
        return
    safe = {k: _dev_payme_payload(v) for k, v in fields.items()}
    msg = f'[PayMe SANDBOX DEBUG] {stage} order_id={order_id} fields={safe}'
    logger.info(msg)
    print(msg, flush=True)


def log_payme(stage: str, *, order_id: int | None = None, payload: Any = None, response: Any = None, exc: BaseException | None = None) -> None:
    """Structured Payme logging (never log raw API secrets)."""
    extra = {'payme_stage': stage, 'order_id': order_id}
    if exc is not None:
        logger.exception('Payme [%s] order_id=%s failed: %s', stage, order_id, exc.__class__.__name__, extra=extra)
        return
    logger.info(
        'Payme [%s] order_id=%s payload=%s response=%s',
        stage,
        order_id,
        _sanitize_payme_log_payload(payload),
        _sanitize_payme_log_payload(response),
        extra=extra,
    )


def _payme_api_password() -> str:
    """Merchant password for PayMe API + IPN signature (PAYME_API_PASSWORD or PAYME_API_SECRET)."""
    return (
        (getattr(settings, 'PAYME_API_PASSWORD', '') or '').strip()
        or (getattr(settings, 'PAYME_API_SECRET', '') or '').strip()
    )


def get_payme_config() -> dict[str, Any]:
    seller_id = (
        getattr(settings, 'PAYME_SELLER_ID', '')
        or getattr(settings, 'PAYME_MERCHANT_ID', '')
        or getattr(settings, 'PAYME_API_KEY', '')
        or ''
    )
    api_key = (getattr(settings, 'PAYME_API_KEY', '') or seller_id or '').strip()
    return {
        'seller_id': (seller_id or '').strip(),
        'merchant_id': (getattr(settings, 'PAYME_MERCHANT_ID', '') or seller_id or '').strip(),
        'api_key': api_key,
        'api_secret': getattr(settings, 'PAYME_API_SECRET', '') or '',
        'api_password': _payme_api_password(),
        'api_url': getattr(settings, 'PAYME_API_URL', 'https://testpay.payme.io/api'),
        'generate_sale_url': getattr(settings, 'PAYME_GENERATE_SALE_URL', 'https://testpay.payme.io/api/generate-sale'),
        'webhook_secret': getattr(settings, 'PAYME_WEBHOOK_SECRET', '') or '',
        'sub_seller_payee_id': getattr(settings, 'PAYME_SUB_SELLER_PAYEE_ID', '') or '',
        'extra_body': getattr(settings, 'PAYME_EXTRA_BODY_JSON', None) or {},
    }


def build_marketplace_generate_sale_body(
    order,
    *,
    buyer_email: str,
    success_url: str,
    failure_url: str,
    seller_payee_id: str | None = None,
) -> dict[str, Any]:
    """
    Marketplace split: seller receives listing proceeds; platform keeps buyer service fee (10% default).
    seller_pay_full_sum=False per Payme marketplace pattern.
    """
    cfg = get_payme_config()
    total = order.total_paid_by_buyer if order.total_paid_by_buyer is not None else order.total_amount
    buyer_fee = order.buyer_service_fee if order.buyer_service_fee is not None else Decimal('0')
    if buyer_fee is None or buyer_fee < 0:
        buyer_fee = Decimal('0')

    sale_price_agorot = _money_to_agorot(total)
    commission_agorot = _money_to_agorot(buyer_fee)

    payee = (seller_payee_id or cfg['sub_seller_payee_id'] or '').strip()
    if not payee and order.ticket and order.ticket.seller_id:
        payee = (getattr(order.ticket.seller, 'email', None) or str(order.ticket.seller_id)).strip()

    body: dict[str, Any] = {
        'seller_pay_full_sum': False,
        'sale_price': sale_price_agorot,
        'currency': (order.currency or 'ILS').upper(),
        'product_name': f'TradeTix Order {order.id}',
        'merchant_order_id': str(order.id),
        'buyer_email': buyer_email,
        'success_url': success_url,
        'failure_url': failure_url,
        'transaction_type': 'authorize',
        'capture': False,
    }
    if payee:
        body['sub_seller'] = {'payee_id': payee}
    if commission_agorot > 0:
        body['commission'] = {'amount': commission_agorot}
    extra = cfg['extra_body']
    if isinstance(extra, dict) and extra:
        body = {**body, **extra}
    return body


def post_generate_sale(body: dict[str, Any]) -> tuple[int, Any]:
    """POST to Payme generate-sale; returns (http_status, parsed_json_or_text)."""
    cfg = get_payme_config()
    url = cfg['generate_sale_url']
    headers = {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
    }
    mid = cfg['merchant_id']
    key = cfg['api_key']
    if mid:
        headers['X-Payme-Merchant-Id'] = mid
    if key:
        headers['X-Api-Key'] = key
        headers['Authorization'] = f'Bearer {key}'

    log_payme('generate_sale_request', order_id=int(body.get('merchant_order_id') or 0) or None, payload=body)
    try:
        r = requests.post(url, json=body, headers=headers, timeout=45)
    except requests.RequestException as e:
        log_payme('generate_sale_http_error', order_id=int(body.get('merchant_order_id') or 0) or None, exc=e)
        raise

    try:
        data = r.json()
    except ValueError:
        data = {'raw': r.text[:2000]}

    log_payme('generate_sale_response', order_id=int(body.get('merchant_order_id') or 0) or None, response={'status': r.status_code, 'body': data})
    return r.status_code, data


def extract_redirect_url(payme_response: Any) -> str | None:
    """Best-effort keys used across Payme / hosted-checkout responses."""
    if not isinstance(payme_response, dict):
        return None
    for key in (
        'payme_sale_url',
        'redirect_url',
        'sale_url',
        'payment_url',
        'payme_url',
        'url',
        'hosted_page_url',
        'checkout_url',
    ):
        v = payme_response.get(key)
        if isinstance(v, str) and v.startswith('http'):
            return v
    nested = payme_response.get('data') or payme_response.get('result')
    if isinstance(nested, dict):
        return extract_redirect_url(nested)
    return None


def extract_transaction_id(payme_response: Any) -> str | None:
    if not isinstance(payme_response, dict):
        return None
    for key in ('transaction_id', 'transactionId', 'payme_transaction_id', 'sale_id', 'id'):
        v = payme_response.get(key)
        if v is not None and str(v).strip():
            return str(v).strip()
    nested = payme_response.get('data') or payme_response.get('result')
    if isinstance(nested, dict):
        return extract_transaction_id(nested)
    return None


def _nested_dicts(payload: dict[str, Any]):
    """PayMe payloads vary by account/API version; inspect common top-level wrappers only."""
    yield payload
    for key in ('data', 'result', 'payment', 'transaction', 'sale', 'metadata'):
        nested = payload.get(key)
        if isinstance(nested, dict):
            yield nested


def _first_payload_value(payload: dict[str, Any], *keys: str) -> Any:
    wanted = {k.lower() for k in keys}
    for source in _nested_dicts(payload):
        for k, v in source.items():
            if str(k).lower() in wanted:
                return v
    return None


def _extract_merchant_order_id(payload: dict[str, Any]) -> int | None:
    raw = _first_payload_value(
        payload,
        'merchant_order_id',
        'merchantOrderId',
        'order_id',
        'orderId',
    )
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _extract_currency(payload: dict[str, Any]) -> str:
    raw = _first_payload_value(payload, 'currency', 'currency_code', 'currencyCode')
    return str(raw or '').strip().upper()


def _payload_amount_candidates_agorot(payload: dict[str, Any]) -> set[int]:
    """
    Return possible webhook amount interpretations in agorot/cents.

    PayMe docs/responses can use `sale_price` or `price` in minor units, while
    some gateway payloads use decimal major units. We accept only values that
    exactly match the order total after converting either plausible interpretation.
    """
    candidates: set[int] = set()
    minor_keys = {
        'sale_price',
        'saleprice',
        'amount_agorot',
        'amount_cents',
        'amount_minor',
        'price',
        'payme_transaction_total',
        'paymetransactiontotal',
        'transaction_total',
        'transactiontotal',
        'buyer_total',
        'buyertotal',
    }
    all_keys = minor_keys | {
        'amount',
        'total',
        'total_amount',
        'totalamount',
        'transaction_amount',
        'transactionamount',
    }
    for source in _nested_dicts(payload):
        for key, value in source.items():
            key_norm = str(key).lower().replace('-', '').replace('_', '')
            # Compare against underscore-stripped forms for Bit/wallet field aliases.
            minor_compact = {k.replace('_', '') for k in minor_keys}
            all_compact = {k.replace('_', '') for k in all_keys}
            if key_norm not in all_compact:
                continue
            if value in (None, ''):
                continue
            try:
                dec = Decimal(str(value)).quantize(QUANT, rounding=ROUND_HALF_UP)
            except Exception:
                continue
            if key_norm in minor_compact:
                candidates.add(int(dec))
            # Also allow decimal major-unit fields; exact comparison below still protects the order.
            candidates.add(int((dec * 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP)))
    return candidates


def _expected_order_total_agorot(order) -> int:
    total = order.total_paid_by_buyer if order.total_paid_by_buyer is not None else order.total_amount
    return _money_to_agorot(total)


def payme_api_amount_matches_order(order, raw) -> tuple[bool, str]:
    """True only when a PayMe lookup item includes the amount we charged.

    The sale is created from total_paid_by_buyer when set, otherwise total_amount.
    PayMe ``sale_price`` / ``price`` are agorot. Decimal fields (``amount``, ``total``)
    are ILS. A value is not accepted under both readings, so 110 agorot cannot
    satisfy a 110.00 ILS order.
    """
    payload = raw if isinstance(raw, dict) else {}
    expected = _expected_order_total_agorot(order)
    minor_keys = {
        'sale_price',
        'saleprice',
        'amount_agorot',
        'amount_cents',
        'amount_minor',
        'price',
        'payme_transaction_total',
        'paymetransactiontotal',
        'transaction_total',
        'transactiontotal',
        'buyer_total',
        'buyertotal',
    }
    major_keys = {
        'amount',
        'total',
        'total_amount',
        'totalamount',
        'transaction_amount',
        'transactionamount',
    }
    minor_compact = {key.replace('_', '') for key in minor_keys}
    major_compact = {key.replace('_', '') for key in major_keys}
    saw_amount = False
    for source in _nested_dicts(payload):
        for key, value in source.items():
            key_norm = str(key).lower().replace('-', '').replace('_', '')
            if value in (None, ''):
                continue
            try:
                dec = Decimal(str(value)).quantize(QUANT, rounding=ROUND_HALF_UP)
            except Exception:
                continue
            if key_norm in minor_compact:
                saw_amount = True
                if int(dec) == expected:
                    return True, ''
            elif key_norm in major_compact:
                saw_amount = True
                if int((dec * 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP)) == expected:
                    return True, ''
    if not saw_amount:
        logger.error(
            'PayMe amount missing order_id=%s total_amount=%s',
            getattr(order, 'pk', None),
            getattr(order, 'total_amount', None),
        )
        return False, 'payme_amount_missing'
    logger.error(
        'PayMe amount mismatch order_id=%s expected_agorot=%s total_amount=%s',
        getattr(order, 'pk', None),
        expected,
        getattr(order, 'total_amount', None),
    )
    return False, 'payme_amount_mismatch'


def _payload_transaction_refs(payload: dict[str, Any]) -> set[str]:
    """
    Sale/transaction identifiers sent at the TOP LEVEL of a PayMe webhook.

    Nested dicts and the generic ``id`` key are intentionally ignored: ``id`` is not
    a stable sale reference (it can be any nested object's id) and accepting nested
    ids let one order's webhook smuggle another order's sale id past binding.
    """
    keys = {
        'transaction_id',
        'transactionid',
        'payme_transaction_id',
        'paymetransactionid',
        'payme_sale_id',
        'paymesaleid',
        'payme_sale_code',
        'paymesalecode',
        'sale_id',
        'saleid',
        'sale_code',
        'salecode',
    }
    refs: set[str] = set()
    if not isinstance(payload, dict):
        return refs
    for key, value in payload.items():
        kl = str(key).lower().replace('-', '_')
        compact = kl.replace('_', '')
        if kl not in keys and compact not in keys:
            continue
        if value in (None, ''):
            continue
        ref = str(value).strip()
        if ref:
            refs.add(ref)
    return refs


# Explicit success vocabulary, compared as the whole status with '_' / '-' / ' ' removed.
# Whole-value equality (not substring/segment) so 'not_completed', 'incomplete',
# 'sale_pending', 'initial', 'created' can never read as paid.
_SUCCESS_STATUS_TOKENS_COMPACT = frozenset(
    {
        'success',
        'succeeded',
        'completed',
        'complete',
        'paid',
        'captured',
        'capture',
        'sale',
        'ok',
        'approved',
        'sold',
        'salecomplete',
        'salecompleted',
        'chargesucceeded',
        'paymentcompleted',
    }
)


def order_payme_sale_ids(order) -> list[str]:
    """The order's OWN sale ids: current stored id first, then earlier ids from re-init."""
    ids: list[str] = []
    stored = str(getattr(order, 'payme_transaction_id', None) or '').strip()
    if stored:
        ids.append(stored)
    prev = getattr(order, 'payme_previous_sale_ids', None)
    if isinstance(prev, (list, tuple)):
        for value in prev:
            sid = str(value or '').strip()
            if sid and sid not in ids:
                ids.append(sid)
    return ids


def matched_order_sale_id(order, payload: dict[str, Any] | None) -> str | None:
    """
    The order's own sale id that the payload names (top-level refs). Never returns an id
    that is not already bound to this order, so payload-only ids can't be introduced.
    """
    refs = _payload_transaction_refs(payload or {})
    for sid in order_payme_sale_ids(order):
        if sid in refs:
            return sid
    return None


# Closed allowlists (normalized: lowercase, "-" -> "_"). Anything else that merely contains a
# "refund" segment (refund_failed, refund_pending, ...) is NOT a completed refund.
_FULL_REFUND_STATUSES = frozenset({'refund', 'refunded', 'sale_refund', 'chargeback', 'sale_chargeback'})
_PARTIAL_REFUND_STATUSES = frozenset({'partial_refund', 'partial_refunded'})
_REFUND_WORD_TOKENS = ('refund', 'refunded', 'chargeback', 'chargedback', 'charge_back', 'charged_back')


def _status_token_match(normalized: str, tokens: tuple[str, ...]) -> bool:
    """Match status tokens as whole segments (avoids 'complete' matching 'incomplete')."""
    if not normalized:
        return False
    if normalized in tokens:
        return True
    parts = set(normalized.split('_'))
    return any(token in parts for token in tokens)


def _normalize_status_text(raw: Any) -> str:
    s = str(raw or '').strip().lower()
    # Hebrew PayMe dashboard labels arrive URL-encoded / as UTF-8 in Bit notifies.
    hebrew_map = {
        'תפיסת מסגרת': 'authorized',
        'תפיסת_מסגרת': 'authorized',
        'מסגרת': 'authorized',
        'מכירה': 'sale',
        'הושלם': 'completed',
        'שולם': 'paid',
        'בוצע': 'completed',
        'נכשל': 'failed',
        'נדחה': 'declined',
        'בוטל': 'cancelled',
    }
    stripped = str(raw or '').strip()
    if stripped in hebrew_map:
        s = hebrew_map[stripped]
    return s.replace(' ', '_').replace('-', '_')


def _extract_payme_status_raw(payload: dict[str, Any]) -> Any:
    """
    Prefer PayMe notify / sale status fields over a generic `status` / numeric code.

    Bit (and some wallet) IPNs often send status=1 alongside notify_type=sale-complete;
    reading the first matching key in dict order used to treat that as pending and skip
    finalization.
    """
    priority_groups = (
        ('notify_type', 'notifyType', 'event', 'event_type', 'eventType'),
        ('payme_sale_status', 'sale_status', 'saleStatus', 'transaction_status', 'transactionStatus'),
        ('payme_status', 'payment_status', 'paymentStatus'),
        ('status', 'state'),
        # Numeric codes are the weakest signal: only used when no status word exists.
        ('status_code', 'payme_status_code', 'statusCode'),
    )
    for keys in priority_groups:
        value = _first_payload_value(payload, *keys)
        if value not in (None, ''):
            return value
    return None


def normalize_payme_webhook_status(payload: dict[str, Any]) -> tuple[str | None, str | None]:
    """Return (transaction_id, normalized_status) where normalized is success|authorized|failed|refunded|pending."""
    tid = None
    for k in (
        'transaction_id',
        'transactionId',
        'payme_transaction_id',
        'payme_sale_id',
        'payme_sale_code',
        'sale_id',
        'sale_code',
    ):
        v = _first_payload_value(payload, k)
        if v is not None and str(v).strip():
            tid = str(v).strip()
            break

    raw = _extract_payme_status_raw(payload)
    s = _normalize_status_text(raw)

    # Numeric codes (0/00 included) are never proof of payment.
    if s in ('1', '01'):
        # Numeric pending only when no richer notify/sale status was preferred above.
        return tid, 'pending'

    auth_tokens = (
        'authorized',
        'authorised',
        'authorization',
        'authorisation',
        'auth',
        'preauth',
        'hold',
        'saleauthorized',
        'saleauthorised',
    )
    fail_tokens = ('fail', 'failed', 'declined', 'error', 'cancel', 'cancelled', 'void', 'rejected')

    # Compact form catches sale_complete / charge_succeeded without false positives.
    # Auth BEFORE success: sale_authorized contains both "sale" and "authorized".
    compact = s.replace('_', '')
    # Refund / chargeback notifications must never fall through to success/failed handling.
    if s in _PARTIAL_REFUND_STATUSES:
        return tid, 'partial_refunded'
    if s in _FULL_REFUND_STATUSES:
        return tid, 'refunded'
    if _status_token_match(s, _REFUND_WORD_TOKENS):
        # refund_failed / refund_pending / unknown refund variants: never a completed refund.
        return tid, 'pending'
    if _status_token_match(s, fail_tokens) or compact in {t.replace('_', '') for t in fail_tokens}:
        return tid, 'failed'
    if _status_token_match(s, auth_tokens) or compact in {t.replace('_', '') for t in auth_tokens}:
        return tid, 'authorized'
    if compact in _SUCCESS_STATUS_TOKENS_COMPACT:
        return tid, 'success'
    return tid, 'pending' if s else None


def _payme_webhook_hmac_bypassed() -> bool:
    """Skip IPN signature check only in DEBUG dev/sandbox. Production (DEBUG=False) never bypasses."""
    if not getattr(settings, 'DEBUG', False):
        return False
    cfg = get_payme_config()
    has_creds = bool((cfg['api_key'] or '').strip() and (cfg['api_password'] or '').strip())
    is_sandbox = bool(getattr(settings, 'PAYME_IS_SANDBOX', False))
    return is_sandbox or not has_creds


def compute_payme_ipn_md5_signature(
    *,
    merchant_key: str,
    merchant_password: str,
    payme_transaction_id: str,
    payme_sale_id: str,
) -> str:
    """
    Official PayMe IPN ``payme_signature`` for one-time sales (PayMe support):

    MD5(merchant_key + merchant_password + payme_transaction_id + payme_sale_id)

    Values are concatenated with no separators. Digest is lowercase hex.
    """
    material = (
        f'{merchant_key or ""}'
        f'{merchant_password or ""}'
        f'{payme_transaction_id or ""}'
        f'{payme_sale_id or ""}'
    )
    return hashlib.md5(material.encode('utf-8')).hexdigest()


_PAYME_SIGNATURE_BODY_KEYS = ('payme_signature', 'paymeSignature', 'signature')


def _payme_signable_value(value: Any) -> str:
    """
    Normalize a field for PayMe IPN HMAC material.

    Prefer values that are already strings (raw POST). Never emit Python's
    ``str(True)`` / ``str(False)`` (``'True'``/``'False'``) — PayMe uses lowercase.
    ``None`` becomes ``''`` (empty card fields on Apple Pay / Bit).
    """
    if value is None:
        return ''
    if isinstance(value, bool):
        # JSON booleans only — form POST keeps the literal 'true'/'false' string.
        return 'true' if value else 'false'
    if isinstance(value, (list, tuple)):
        if not value:
            return ''
        return _payme_signable_value(value[-1])
    if isinstance(value, str):
        return value
    # Last resort for leftover parsed numbers — avoid float repr surprises when possible.
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    if isinstance(value, float):
        # Decimal-ish: prefer non-scientific repr; still inferior to raw POST strings.
        text = format(value, 'f')
        if '.' in text:
            text = text.rstrip('0').rstrip('.')
        return text or '0'
    return str(value)


def _payme_signable_items(payload: dict[str, Any]) -> dict[str, str]:
    """
    Flatten webhook fields for HMAC: drop signature keys, keep empty strings.
    """
    items: dict[str, str] = {}
    if not isinstance(payload, dict):
        return items
    for key, value in payload.items():
        key_s = str(key)
        if key_s in _PAYME_SIGNATURE_BODY_KEYS:
            continue
        items[key_s] = _payme_signable_value(value)
    return items


def build_payme_sorted_values_sign_string(payload: dict[str, Any]) -> str:
    """
    PayMe Bit/IPN HMAC material: all POST keys except payme_signature, sorted
    alphabetically, then exact string values concatenated (empty string for nulls).
    """
    items = _payme_signable_items(payload)
    return ''.join(items[k] for k in sorted(items.keys()))


def compute_payme_md5_signature(string_to_hash: str, secret: str) -> str:
    """
    Production PayMe notify signature: MD5(string_to_hash + secret) as lowercase hex.

    ``string_to_hash`` is the alphabetical concatenation of POST field values
    (excluding payme_signature), using form-decoded strings (``parse_qsl`` /
    ``unquote_plus`` so ``+`` → space and ``%XX`` are decoded).
    """
    material = f'{string_to_hash or ""}{secret or ""}'
    return hashlib.md5(material.encode('utf-8')).hexdigest()


def _payme_md5_signature_candidates(
    *,
    string_to_hash: str,
    secret: str,
    sign_source: dict[str, Any],
    raw_body: bytes,
) -> list[tuple[str, str]]:
    """
    Build (label, hex_digest) candidates for PayMe MD5 verification.

    Primary (PayMe docs / production Apple Pay): md5(string_to_hash + secret).
    Also try alternate decode / hyperswitch-style txn+sale digests.
    """
    from urllib.parse import parse_qsl, unquote

    out: list[tuple[str, str]] = []
    seen: set[str] = set()

    def add(label: str, digest: str) -> None:
        if digest and digest not in seen:
            seen.add(digest)
            out.append((label, digest))

    add('md5_sth_plus_secret', compute_payme_md5_signature(string_to_hash, secret))
    add('md5_secret_plus_sth', compute_payme_md5_signature(secret, string_to_hash))

    # Alternate: unquote (keep literal '+') instead of unquote_plus.
    try:
        text = raw_body.decode('utf-8', errors='replace') if isinstance(raw_body, (bytes, bytearray)) else str(raw_body or '')
        alt: dict[str, str] = {}
        for part in text.split('&'):
            if '=' not in part:
                continue
            key, _, val = part.partition('=')
            key_s = str(key)
            if key_s in _PAYME_SIGNATURE_BODY_KEYS:
                continue
            alt[key_s] = unquote(val)
        if alt:
            alt_sth = ''.join(alt[k] for k in sorted(alt.keys()))
            add('md5_unquote_sth_plus_secret', compute_payme_md5_signature(alt_sth, secret))
    except Exception:
        pass

    txn = ''
    sale = ''
    if isinstance(sign_source, dict):
        txn = str(sign_source.get('payme_transaction_id') or '').strip()
        sale = str(sign_source.get('payme_sale_id') or '').strip()
    if txn and sale:
        # Hyperswitch PayMe connector: MD5(secret + txn + sale)
        add('md5_secret_txn_sale', compute_payme_md5_signature(secret + txn + sale, ''))
        add('md5_txn_sale_secret', compute_payme_md5_signature(txn + sale, secret))

    return out


def parse_payme_raw_body_fields(raw_body: bytes | str | None) -> dict[str, str]:
    """
    Parse PayMe notify body with zero Django/DRF interference.

    Form-urlencoded (PayMe IPN / Apple Pay default): ``urllib.parse.parse_qsl``
    with ``keep_blank_values=True`` so empty card fields stay in the dict.
    JSON: ``parse_int=str`` / ``parse_float=str`` so decimals stay textual.

    Never uses ``request.POST`` / ``request.data`` (QueryDict drops blanks / casts).
    """
    out: dict[str, str] = {}
    if raw_body is None:
        return out
    try:
        if isinstance(raw_body, bytes):
            text = raw_body.decode('utf-8', errors='replace')
        else:
            text = str(raw_body)
        if not text:
            return out
        stripped = text.lstrip()
        # Form body (PayMe IPN / Apple Pay notify default)
        if stripped and not stripped.startswith('{') and not stripped.startswith('[') and '=' in stripped:
            from urllib.parse import parse_qsl

            for key, val in parse_qsl(text, keep_blank_values=True):
                out[str(key)] = '' if val is None else str(val)
            return out
        # JSON: preserve number tokens as strings (avoid float 110.5 vs "110.50")
        if stripped.startswith('{'):
            data = json.loads(text, parse_int=str, parse_float=str)
            if isinstance(data, dict):
                for key, val in data.items():
                    key_s = str(key)
                    if isinstance(val, bool):
                        out[key_s] = 'true' if val else 'false'
                    elif val is None:
                        out[key_s] = ''
                    elif isinstance(val, (dict, list)):
                        continue
                    else:
                        out[key_s] = str(val)
    except Exception as exc:
        logger.warning('PayMe raw body parse failed: %s', exc)
    return out


def extract_payme_raw_sign_fields(request=None, *, raw_body: bytes | None = None) -> dict[str, str]:
    """
    Exact PayMe POST fields as strings for HMAC — never DRF/Django QueryDict.

    Source of truth is the raw request body via ``parse_payme_raw_body_fields``
    (``parse_qsl(keep_blank_values=True)``). Signature keys are excluded.
    """
    try:
        body = raw_body if raw_body is not None else (getattr(request, 'body', None) or b'')
    except Exception as exc:
        logger.warning('PayMe raw sign fields: request.body read failed: %s', exc)
        body = b''
    fields = parse_payme_raw_body_fields(body)
    return {k: v for k, v in fields.items() if k not in _PAYME_SIGNATURE_BODY_KEYS}


def _extract_payme_webhook_signature(
    request,
    payload: dict[str, Any],
    *,
    raw_body: bytes | None = None,
) -> str:
    """
    PayMe may send the HMAC in headers (X-Payme-Signature) or inside the POST body
    as payme_signature (production IPN / form callbacks). Prefer header, then raw body,
    then payload dict — never request.POST / request.data.
    """
    header_sig = (
        request.headers.get('X-Payme-Signature')
        or request.headers.get('X-Webhook-Signature')
        or request.META.get('HTTP_X_PAYME_SIGNATURE')
        or request.META.get('HTTP_X_WEBHOOK_SIGNATURE')
        or ''
    )
    if str(header_sig).strip():
        return str(header_sig).strip()

    try:
        body = raw_body if raw_body is not None else (getattr(request, 'body', None) or b'')
    except Exception:
        body = b''
    raw_fields = parse_payme_raw_body_fields(body)
    for key in _PAYME_SIGNATURE_BODY_KEYS:
        value = raw_fields.get(key)
        if value not in (None, ''):
            return str(value).strip()

    if isinstance(payload, dict):
        for key in _PAYME_SIGNATURE_BODY_KEYS:
            value = payload.get(key)
            if value not in (None, ''):
                return str(value).strip()
        # Nested envelopes occasionally used by PayMe/Grow-style notifies
        for nest_key in ('data', 'metadata', 'payment', 'sale', 'result'):
            nested = payload.get(nest_key)
            if not isinstance(nested, dict):
                continue
            for key in _PAYME_SIGNATURE_BODY_KEYS:
                value = nested.get(key)
                if value not in (None, ''):
                    return str(value).strip()
    return ''


def _payme_hmac_body_candidates(
    raw_body: bytes,
    payload: dict[str, Any],
    *,
    signature_payload: dict[str, Any] | None = None,
) -> list[bytes]:
    """
    Bodies / strings PayMe may have signed.

    Primary (Bit / body payme_signature): alphabetical keys → concatenate values.
    Also try key+value concat and form-urlencoded, plus raw body for header signatures.

    Prefer signature_payload (pre-canonicalize / raw POST strings). Always also try a
    variant that drops merchant_order_id / merchantOrderId so backend-injected merchant
    ids never poison HMAC.
    """
    from urllib.parse import urlencode

    candidates: list[bytes] = []
    primary_string_to_hash = ''
    sign_src = signature_payload if isinstance(signature_payload, dict) else payload
    if not isinstance(sign_src, dict):
        sign_src = {}
    else:
        # Shallow copy so callers cannot mutate HMAC input via the business payload.
        sign_src = dict(sign_src)

    # Never hash PayMe signature fields; also prepare a merchant-id-free variant.
    base_sources: list[dict[str, Any]] = [sign_src]
    stripped_merchant = {
        k: v
        for k, v in sign_src.items()
        if str(k) not in ('merchant_order_id', 'merchantOrderId')
    }
    if stripped_merchant.keys() != sign_src.keys():
        base_sources.append(stripped_merchant)

    for src in base_sources:
        items = _payme_signable_items(src)
        sorted_keys = sorted(items.keys())
        if not sorted_keys:
            continue
        # 1) PayMe IPN: sorted keys, join values only
        string_to_hash = ''.join(items[k] for k in sorted_keys)
        if not primary_string_to_hash:
            primary_string_to_hash = string_to_hash
        candidates.append(string_to_hash.encode('utf-8'))
        # 2) key+value concat (some PSP variants)
        candidates.append(''.join(f'{k}{items[k]}' for k in sorted_keys).encode('utf-8'))
        # 3) application/x-www-form-urlencoded in sorted key order
        candidates.append(urlencode([(k, items[k]) for k in sorted_keys]).encode('utf-8'))

        # Legacy: JSON without signature field (previous TradeTix behavior)
        cleaned = {k: v for k, v in src.items() if k not in _PAYME_SIGNATURE_BODY_KEYS}
        try:
            candidates.append(json.dumps(cleaned, separators=(',', ':'), ensure_ascii=False).encode('utf-8'))
            candidates.append(json.dumps(cleaned, separators=(',', ':'), sort_keys=True).encode('utf-8'))
        except (TypeError, ValueError):
            pass

    if raw_body:
        candidates.append(raw_body)

    seen: set[bytes] = set()
    out: list[bytes] = []
    for item in candidates:
        if not item or item in seen:
            continue
        seen.add(item)
        out.append(item)
    return out, primary_string_to_hash


def verify_payme_webhook_request(
    request,
    *,
    payload: dict[str, Any],
    order,
    raw_body: bytes | None = None,
    signature_payload: dict[str, Any] | None = None,
    check_amount: bool = True,
) -> tuple[bool, str]:
    """
    Bind a PayMe webhook payload to this exact TradeTix order.

    Standard Seller accounts do not receive ``merchant_password``, so PayMe IPN
    MD5 / HMAC signatures are not used as a security control. Authenticity is
    established later by a server-to-server ``get-transactions``
    call. This function only rejects payloads that do not match the stored order
    (merchant order id, PayMe sale/transaction id, amount, currency).

    Apple Pay / wallet callbacks often send PayMe-internal `order_id` and a TRAN id
    that differs from the `payme_sale_id` stored at init — verification accepts any
    matching sale/transaction reference and prefers explicit merchant_order_id fields.

    ``request``, ``raw_body``, and ``signature_payload`` are kept for call-site
    compatibility; they are not used for cryptographic verification.
    """
    _ = (request, raw_body, signature_payload)

    # Prefer explicit merchant order fields. Generic order_id is often PayMe-internal
    # (especially Apple Pay / Bit notify) and must not reject a sale-id match.
    explicit_merchant = _first_payload_value(payload, 'merchant_order_id', 'merchantOrderId')
    if explicit_merchant not in (None, ''):
        try:
            if int(explicit_merchant) != int(order.pk):
                return False, 'merchant_order_id_mismatch'
        except (TypeError, ValueError):
            return False, 'merchant_order_id_mismatch'
    else:
        generic_oid = _first_payload_value(payload, 'order_id', 'orderId')
        if generic_oid not in (None, ''):
            try:
                if int(generic_oid) == int(order.pk):
                    pass  # matches our order
                else:
                    logger.warning(
                        'PayMe webhook: ignoring non-matching generic order_id=%s for order_id=%s '
                        '(common on Apple Pay / wallet notifies)',
                        generic_oid,
                        getattr(order, 'pk', None),
                    )
            except (TypeError, ValueError):
                logger.warning(
                    'PayMe webhook: ignoring non-int generic order_id=%s for order_id=%s',
                    generic_oid,
                    getattr(order, 'pk', None),
                )

    stored_tid = (order.payme_transaction_id or '').strip()
    if not stored_tid:
        return False, 'missing_stored_transaction_id'

    if matched_order_sale_id(order, payload) is None:
        return False, 'transaction_id_mismatch'

    currency = _extract_currency(payload)
    expected_currency = (order.currency or 'ILS').strip().upper()
    if currency and currency != expected_currency:
        return False, 'currency_mismatch'
    if not currency:
        logger.warning(
            'PayMe webhook: currency missing in payload; continuing with order currency=%s order_id=%s',
            expected_currency,
            getattr(order, 'pk', None),
        )

    if not check_amount:
        # Refund / chargeback path: the amount is taken from the PayMe API, not the payload.
        return True, 'ok'

    expected_amount = _expected_order_total_agorot(order)
    amount_candidates = _payload_amount_candidates_agorot(payload)
    if amount_candidates:
        if expected_amount not in amount_candidates:
            return False, 'amount_mismatch'
    else:
        # Apple Pay / some wallet notifies omit price; sale id match is still required above.
        logger.warning(
            'PayMe webhook: no amount fields in payload; skipping amount check order_id=%s stored_tid_hash=%s',
            getattr(order, 'pk', None),
            _short_hash(stored_tid),
        )

    return True, 'ok'


def _order_ticket_id_set(order) -> set[int]:
    ids: set[int] = set()
    for tid in order.ticket_ids or []:
        try:
            ids.add(int(tid))
        except (TypeError, ValueError):
            continue
    if order.ticket_id:
        ids.add(int(order.ticket_id))
    if getattr(order, 'held_ticket_id', None):
        ids.add(int(order.held_ticket_id))
    return ids


def _tickets_claimed_by_other_paid_order(order) -> int | None:
    """
    Return conflicting paid/completed order id if any ticket is already owned elsewhere.

    Indexed FK lookups first; the ``ticket_ids`` JSON list can't be queried portably, so it
    is only scanned among paid orders of the SAME event(s), not every paid order.
    """
    from django.db.models import Q

    from users.models import Order, Ticket

    wanted = _order_ticket_id_set(order)
    if not wanted:
        return None
    paid = Order.objects.filter(status__in=('paid', 'completed')).exclude(pk=order.pk)
    hit = paid.filter(Q(ticket_id__in=wanted) | Q(held_ticket_id__in=wanted)).values_list('pk', flat=True).first()
    if hit is not None:
        return int(hit)
    event_ids = set(Ticket.objects.filter(pk__in=wanted).values_list('event_id', flat=True))
    if not event_ids:
        return None
    for other in paid.filter(ticket__event_id__in=event_ids).only('id', 'ticket_ids', 'ticket_id', 'held_ticket_id'):
        if wanted & _order_ticket_id_set(other):
            return int(other.pk)
    return None


def lock_and_mark_tickets_sold(ticket_ids) -> list:
    """
    Row-lock ticket rows in pk order and mark them sold.

    Must run inside ``transaction.atomic()``. Locking in sorted pk order avoids
    deadlocks when two checkouts touch overlapping listings.
    """
    from users.models import Ticket

    ids: list[int] = []
    for tid in ticket_ids or []:
        try:
            ids.append(int(tid))
        except (TypeError, ValueError):
            continue
    ids = sorted(set(ids))
    if not ids:
        return []

    locked = list(Ticket.objects.select_for_update().filter(pk__in=ids).order_by('pk'))
    found = {t.pk for t in locked}
    missing = [i for i in ids if i not in found]
    if missing:
        raise Ticket.DoesNotExist(f'tickets missing for sale: {missing}')

    for t in locked:
        t.status = 'sold'
        t.available_quantity = 0
        t.reserved_at = None
        t.locked_until = None
        t.reserved_by = None
        t.reservation_email = None
        t.save(
            update_fields=[
                'status',
                'available_quantity',
                'reserved_at',
                'locked_until',
                'reserved_by',
                'reservation_email',
                'updated_at',
            ]
        )
    return locked


def _reclaim_sale_ticket_rows(order, ticket_ids) -> list:
    """
    Reclaim path (cancelled/expired order paid late). A multi-quantity single-row listing
    (one ticket id, quantity > 1) loses only this order's quantity; the row is marked sold
    only when nothing is left. Group / single-unit orders keep the full-row sold behaviour.
    """
    from users.models import Ticket

    ids = sorted({int(t) for t in ticket_ids or []})
    qty = int(order.quantity or 1)
    if len(ids) == 1 and qty > 1:
        t = Ticket.objects.select_for_update().get(pk=ids[0])
        t.available_quantity = max(0, int(t.available_quantity or 0) - qty)
        if t.available_quantity <= 0:
            t.status = 'sold'
        elif t.status == 'reserved':
            t.status = 'active'
        t.reserved_at = None
        t.locked_until = None
        t.reserved_by = None
        t.reservation_email = None
        t.save(
            update_fields=[
                'status',
                'available_quantity',
                'reserved_at',
                'locked_until',
                'reserved_by',
                'reservation_email',
                'updated_at',
            ]
        )
        return [t]
    return lock_and_mark_tickets_sold(ids)


def _fulfill_paid_order_ticket_rows(order) -> None:
    """Ensure paid/completed orders leave fully purchased ticket rows unavailable."""
    from users.models import Ticket

    if order.held_ticket_id and order.held_quantity:
        t = Ticket.objects.select_for_update().get(pk=order.held_ticket_id)
        if (t.available_quantity or 0) <= 0:
            t.status = 'sold'
        t.reserved_at = None
        t.locked_until = None
        t.reserved_by = None
        t.reservation_email = None
        t.save(
            update_fields=[
                'status',
                'available_quantity',
                'reserved_at',
                'locked_until',
                'reserved_by',
                'reservation_email',
                'updated_at',
            ]
        )
        return

    ticket_ids = list(order.ticket_ids or [])
    if not ticket_ids and order.ticket_id:
        ticket_ids = [order.ticket_id]
    if ticket_ids:
        lock_and_mark_tickets_sold(ticket_ids)


def build_payme_webhook_idempotency_key(order, payload: dict[str, Any] | None = None) -> str:
    """
    Stable key for a PayMe success: the STORED sale id only.

    Keyed by sale (not order + payload ids) so one PayMe sale can be finalized at
    most once overall, whatever order or payload shape it arrives with.
    ``payload`` only selects WHICH of this order's own sale ids (current or earlier) was paid.
    """
    stored = matched_order_sale_id(order, payload) or str(
        getattr(order, 'payme_transaction_id', None) or ''
    ).strip()
    if stored:
        return f'payme:sale:{stored}:success'[:191]
    return f'payme:order:{int(order.pk)}:success'


def payme_webhook_already_completed(idempotency_key: str) -> bool:
    from users.models import PayMeWebhookIdempotency

    return PayMeWebhookIdempotency.objects.filter(
        idempotency_key=idempotency_key,
        status=PayMeWebhookIdempotency.STATUS_COMPLETED,
    ).exists()


def _mark_payme_idempotency_completed(row) -> None:
    from users.models import PayMeWebhookIdempotency

    if row is None:
        return
    row.status = PayMeWebhookIdempotency.STATUS_COMPLETED
    row.completed_at = timezone.now()
    row.save(update_fields=['status', 'completed_at'])


def claim_payme_webhook_idempotency(*, key: str, order, sale_id: str = ''):
    """
    Insert-or-lock the unique webhook key.

    Returns ``('claimed', row)`` for the first worker, ``('duplicate', row)`` when
    fulfillment already finished, or ``('in_flight', row)`` while another worker
    still holds the claim.
    """
    from users.models import PayMeWebhookIdempotency

    try:
        with transaction.atomic():
            row = PayMeWebhookIdempotency.objects.create(
                idempotency_key=key,
                order=order,
                payme_sale_id=(sale_id or '')[:128],
                status=PayMeWebhookIdempotency.STATUS_PROCESSING,
            )
            return 'claimed', row
    except IntegrityError:
        pass

    with transaction.atomic():
        row = (
            PayMeWebhookIdempotency.objects.select_for_update()
            .filter(idempotency_key=key)
            .first()
        )
    if row is None:
        return 'missing', None
    if row.status == PayMeWebhookIdempotency.STATUS_COMPLETED:
        return 'duplicate', row
    return 'in_flight', row


def _retry_on_sqlite_lock(fn, *, attempts: int = 8, delay: float = 0.05):
    """SQLite serializes writers; brief retries keep concurrent IPN retries safe."""
    last: Exception | None = None
    for attempt in range(attempts):
        try:
            return fn()
        except OperationalError as exc:
            last = exc
            if 'locked' not in str(exc).lower():
                raise
            time.sleep(delay * (attempt + 1))
    raise last


def finalize_payme_webhook_once(
    order_id: int,
    *,
    idempotency_key: str,
    sale_id: str = '',
    source: str = 'payme_webhook',
    force_reclaim: bool = False,
) -> tuple[bool, str | None, str]:
    """
    Fulfill a PayMe success notify at most once for ``idempotency_key``.

    Concurrent retries share the unique key: the winner runs inventory + ledger;
    losers wait (or take the paid reconcile path) so tickets and balances move once.
    """
    from users.models import Order, PayMeWebhookIdempotency

    sale_id = (sale_id or '')[:128]

    def _run():
        order = Order.objects.filter(pk=order_id).first()
        if not order:
            return False, 'order_missing', 'missing'

        claim, row = claim_payme_webhook_idempotency(
            key=idempotency_key,
            order=order,
            sale_id=sale_id,
        )
        if row is not None and int(row.order_id) != int(order_id):
            # The key is per sale: this sale was already claimed by a different order.
            logger.error(
                'PayMe sale already claimed by order_id=%s; refusing finalize of order_id=%s key=%s',
                row.order_id,
                order_id,
                idempotency_key,
            )
            return False, 'payme_sale_already_bound_to_other_order', 'conflict'

        if claim == 'claimed' and order.status in ('paid', 'completed') and sale_id:
            paying = (
                PayMeWebhookIdempotency.objects.filter(
                    order_id=order_id, status=PayMeWebhookIdempotency.STATUS_COMPLETED
                )
                .exclude(payme_sale_id='')
                .exclude(payme_sale_id=sale_id)
                .exists()
            )
            if paying:
                _record_duplicate_charge(order_id, sale_id)
                _mark_payme_idempotency_completed(row)
                return True, None, 'duplicate_charge'

        if claim == 'duplicate':
            ok, err = finalize_pending_order_to_paid(
                order_id, source=f'{source}_replay', force_reclaim=force_reclaim, psp_confirmed=True
            )
            return ok, err, 'duplicate'

        if claim == 'in_flight':
            for _ in range(40):
                time.sleep(0.05)
                if row is None:
                    break
                row.refresh_from_db()
                if row.status == PayMeWebhookIdempotency.STATUS_COMPLETED:
                    ok, err = finalize_pending_order_to_paid(
                        order_id, source=f'{source}_replay', force_reclaim=force_reclaim, psp_confirmed=True
                    )
                    return ok, err, 'duplicate'
            ok, err = finalize_pending_order_to_paid(
                order_id, source=f'{source}_recover', force_reclaim=force_reclaim, psp_confirmed=True
            )
            if ok:
                fresh = PayMeWebhookIdempotency.objects.filter(idempotency_key=idempotency_key).first()
                _mark_payme_idempotency_completed(fresh or row)
            return ok, err, 'recovered'

        if claim != 'claimed' or row is None:
            return False, 'idempotency_claim_failed', claim

        ok, err = finalize_pending_order_to_paid(
            order_id, source=source, force_reclaim=force_reclaim, psp_confirmed=True
        )
        if ok:
            _mark_payme_idempotency_completed(row)
        return ok, err, 'claimed'

    return _retry_on_sqlite_lock(_run)


# Statuses the normal webhook/client path may finalize from.
_FINALIZE_DEFAULT_STATUSES = frozenset({'pending_payment'})
# PSP-confirmed success (or admin recovery) may resurrect orders the buyer/UI cancelled
# seconds before a delayed PayMe webhook, and reclaim released inventory.
_FINALIZE_ADMIN_FORCE_STATUSES = frozenset(
    {
        'pending_payment',
        'cancelled',
        'canceled',  # defensive alias if ever stored
        'pending',
        'expired',
    }
)
_WEBHOOK_SUCCESS_FINALIZE_STATUSES = frozenset({'paid'} | _FINALIZE_ADMIN_FORCE_STATUSES)
_WEBHOOK_RECLAIM_STATUSES = frozenset({'cancelled', 'canceled', 'pending', 'expired'})


def webhook_should_finalize_success(order_status: str | None) -> bool:
    return (order_status or '') in _WEBHOOK_SUCCESS_FINALIZE_STATUSES


def webhook_success_requires_reclaim(order_status: str | None) -> bool:
    return (order_status or '') in _WEBHOOK_RECLAIM_STATUSES


def reconcile_pending_payme_order_via_api(order):
    """
    Buyer success-page poll fail-safe: if PayMe already captured the sale but the
    IPN webhook is delayed/missing, finalize the order from a live API lookup.

    Recovers pending_payment and also cancelled/expired holds left by a frontend
    timeout, so a captured PayMe sale still becomes a paid TradeTix order.
    """
    if order is None:
        return order
    order_status = order.status or ''
    if order_status in ('paid', 'completed'):
        return order
    if not webhook_should_finalize_success(order_status):
        return order
    sale_ids = order_payme_sale_ids(order)
    if not sale_ids:
        return order
    txn = sale_ids[0]

    from services.payme_service import confirm_payme_sale_status

    # Exact lookup of each sale that belongs to THIS order (current first, then earlier
    # re-init sales). A paid earlier sale must not be lost when the buyer re-initialised.
    confirmed = None
    paid_sale_id = None
    for sid in sale_ids:
        try:
            # Stored sale id only, exact-match lookup; no get-transactions fallback.
            result = confirm_payme_sale_status(payme_sale_id=sid, order_id=order.pk)
        except Exception as exc:
            logger.warning(
                'PayMe status-poll reconcile lookup failed order_id=%s: %s',
                getattr(order, 'pk', None),
                exc,
            )
            continue
        if not isinstance(result, dict) or not result.get('ok') or not result.get('found'):
            continue
        if confirmed is None:
            confirmed = result
        if result.get('status') == 'success':
            confirmed, paid_sale_id = result, sid
            break
    if confirmed is None:
        return order
    if paid_sale_id is not None:
        txn = paid_sale_id

    raw_payload = confirmed.get('raw') if isinstance(confirmed.get('raw'), dict) else {}
    # The lookup already normalized the matched item; do not re-normalize the raw item.
    norm = confirmed.get('status')
    if norm and (order.payme_status or '') != norm:
        try:
            order.payme_status = str(norm)[:64]
            order.save(update_fields=['payme_status'])
        except Exception:
            logger.exception(
                'PayMe status-poll failed to persist payme_status order_id=%s',
                getattr(order, 'pk', None),
            )

    if norm != 'success':
        return order

    amount_ok, amount_reason = payme_api_amount_matches_order(order, raw_payload)
    if not amount_ok:
        logger.error(
            'PayMe status-poll amount rejected order_id=%s reason=%s total_amount=%s',
            getattr(order, 'pk', None),
            amount_reason,
            getattr(order, 'total_amount', None),
        )
        if amount_reason == 'payme_amount_mismatch':
            _record_late_payment_needs_refund(
                int(order.pk), f'amount_mismatch: {amount_reason}', source='payme_status_poll'
            )
            order.refresh_from_db()
        return order

    idem_key = build_payme_webhook_idempotency_key(order, {'payme_sale_id': txn})
    try:
        reclaim = webhook_success_requires_reclaim(order_status)
        ok, err, _claim = finalize_payme_webhook_once(
            int(order.pk),
            idempotency_key=idem_key,
            sale_id=txn,
            source='payme_status_poll_cancelled_recover' if reclaim else 'payme_status_poll',
            force_reclaim=reclaim,
        )
    except Exception as exc:
        logger.warning(
            'PayMe status-poll finalize crashed order_id=%s: %s',
            getattr(order, 'pk', None),
            exc,
        )
        return order

    if not ok:
        logger.info(
            'PayMe status-poll finalize skipped order_id=%s err=%s',
            getattr(order, 'pk', None),
            err,
        )
        if err == 'needs_refund':
            try:
                order.refresh_from_db()
            except Exception:
                pass
        return order

    try:
        order.refresh_from_db()
    except Exception:
        pass
    return order


class _LateNeedsRefund(Exception):
    """PayMe confirmed payment but the tickets can no longer be given to this order."""


def _late_payment_tickets_claimable(order, ticket_ids) -> tuple[bool, str]:
    """
    Row-locks ``ticket_ids`` (call inside ``transaction.atomic``) and says whether a
    late PSP-confirmed payment may still take them: free ('active' with enough
    quantity) or held by THIS buyer / an expired hold. Sold, taken, rejected or
    live-reserved-by-someone-else rows are not claimable.
    """
    from users.models import Ticket
    from users.ticket_status import ticket_is_cart_locked
    from users.cart_identity import anonymous_reservation_matches

    ids = sorted({int(t) for t in ticket_ids or []})
    if not ids:
        return False, 'no_tickets'
    rows = list(Ticket.objects.select_for_update().filter(pk__in=ids).order_by('pk'))
    if len(rows) != len(ids):
        return False, 'ticket_missing'
    need = int(order.quantity or 1) if len(ids) == 1 else 1
    now = timezone.now()
    guest_email = (order.guest_email or '').strip()
    for t in rows:
        if t.status == 'active':
            if int(t.available_quantity or 0) < need:
                return False, f'ticket_{t.pk}_insufficient_quantity'
            continue
        if t.status == 'reserved':
            mine = bool(order.user_id and t.reserved_by_id == order.user_id) or (
                bool(guest_email)
                and anonymous_reservation_matches(t.reservation_email, guest_email=guest_email, cart_token='')
            )
            if mine or not ticket_is_cart_locked(t, now=now):
                continue
            return False, f'ticket_{t.pk}_reserved_by_other'
        return False, f'ticket_{t.pk}_status_{t.status}'
    return True, ''


def _record_late_payment_needs_refund(order_id: int, reason: str, *, source: str) -> bool:
    """
    Policy D: PayMe confirmed money but the tickets are gone. Mark the order
    ``needs_refund`` (idempotent), keep sale id/amount on the row, tell staff and the
    buyer. NO refund call is made — staff refund manually after owner approval.
    Returns True only on the first transition (when notifications were sent).
    """
    from users.models import Order

    with transaction.atomic():
        order = Order.objects.select_for_update().filter(pk=order_id).first()
        if order is None or order.status in ('paid', 'completed', 'needs_refund'):
            return False
        amount = order.total_paid_by_buyer if order.total_paid_by_buyer is not None else order.total_amount
        sale_id = (order.payme_transaction_id or '').strip()
        order.status = 'needs_refund'
        order.needs_refund_at = timezone.now()
        order.needs_refund_reason = (
            f'late_payment sale={sale_id} amount={amount} {order.currency or "ILS"} '
            f'source={source}: {reason}'
        )[:255]
        order.payment_confirm_token = None
        order.save(
            update_fields=[
                'status',
                'needs_refund_at',
                'needs_refund_reason',
                'payment_confirm_token',
                'updated_at',
            ]
        )
        try:
            from users.coupons import release_coupon_redemption

            release_coupon_redemption(order)
        except Exception:
            logger.exception('needs_refund coupon release failed order_id=%s', order_id)

    logger.error(
        'PayMe LATE PAYMENT needs_refund order_id=%s sale_id=%s amount=%s reason=%s source=%s',
        order_id,
        sale_id,
        amount,
        reason,
        source,
    )
    try:
        from users.notifications import notify_late_payment_needs_refund

        notify_late_payment_needs_refund(Order.objects.get(pk=order_id))
    except Exception:
        logger.error('needs_refund notification failed order_id=%s', order_id, exc_info=True)
    return True


def _record_duplicate_charge(order_id: int, sale_id: str) -> bool:
    """
    A different sale of an ALREADY PAID order was confirmed (buyer paid in two tabs).
    Append it to ``needs_refund_reason`` (no status change on the paid order) and email
    staff once per sale so the duplicate charge is refunded manually.
    """
    from users.models import Order

    sale_id = (sale_id or '').strip()
    if not sale_id:
        return False
    marker = f'duplicate_charge sale={sale_id}'
    with transaction.atomic():
        order = Order.objects.select_for_update().filter(pk=order_id).first()
        if order is None or order.status not in ('paid', 'completed'):
            return False
        if marker in (order.needs_refund_reason or ''):
            return False
        note = f'{order.needs_refund_reason}; {marker}' if order.needs_refund_reason else marker
        order.needs_refund_reason = note[-255:]
        order.save(update_fields=['needs_refund_reason', 'updated_at'])
    logger.error('PayMe DUPLICATE CHARGE order_id=%s extra_sale_id=%s', order_id, sale_id)
    try:
        from users.notifications import notify_duplicate_charge

        notify_duplicate_charge(Order.objects.get(pk=order_id), sale_id)
    except Exception:
        logger.error('duplicate charge notification failed order_id=%s', order_id, exc_info=True)
    return True


def _sale_bound_to_other_paid_order(order) -> bool:
    """True when any of this order's PayMe sale ids (current or earlier) belongs to a different paid order."""
    from users.models import Order

    ids = set(order_payme_sale_ids(order))
    if not ids:
        return False
    paid = Order.objects.filter(status__in=('paid', 'completed')).exclude(pk=order.pk)
    if paid.filter(payme_transaction_id__in=ids).exists():
        return True
    for other in paid.filter(payme_previous_sale_ids__isnull=False).only('id', 'payme_previous_sale_ids'):
        if ids & set(order_payme_sale_ids(other)):
            return True
    return False


def _alert_payout_failure(order_id, detail: str) -> None:
    """A paid order has no (or a broken) SellerPayout: error log + staff alert. Never raises."""
    logger.error('PAID ORDER WITHOUT PAYOUT order_id=%s: %s', order_id, detail)
    try:
        from users.notifications import notify_staff_payment_alert

        notify_staff_payment_alert(
            f'הזמנה ששולמה ללא רשומת תשלום למוכר (#{order_id})', detail, order_id=order_id
        )
    except Exception:
        logger.error('payout failure staff alert failed order_id=%s', order_id, exc_info=True)


CLAWBACK_MARKER = 'clawback_required'
PARTIAL_REFUND_MARKER = 'partial_refund_review'
BONUS_SLOT_RELEASED_MARKER = 'bonus_slot_released'
# Appended by the admin action; markers before it count as handled on the owner dashboard.
STAFF_RESOLVED_MARKER = 'staff_resolved'
_PAYME_REFUNDED_AMOUNT_KEYS = (
    'sale_refunded_amount',
    'refunded_amount',
    'refund_amount',
    'sale_refund_amount',
    'payme_refunded_amount',
)


def _payme_item_status_word(item: dict[str, Any]) -> str:
    raw = (
        item.get('sale_status')
        or item.get('payme_sale_status')
        or item.get('transaction_status')
        or item.get('payme_transaction_status')
        or item.get('status')
        or ''
    )
    return _normalize_status_text(raw)


def _payme_item_refunded_amount(item: dict[str, Any]) -> Decimal | None:
    """Refunded amount in ILS from a PayMe item. Plain integers are agorot, decimals are ILS."""
    for key in _PAYME_REFUNDED_AMOUNT_KEYS:
        raw = item.get(key)
        if raw in (None, ''):
            continue
        try:
            d = Decimal(str(raw).strip())
        except Exception:
            continue
        if d <= 0:
            continue
        if '.' not in str(raw):
            d = d / Decimal(100)
        return d.quantize(QUANT, rounding=ROUND_HALF_UP)
    return None


def verify_payme_refund_via_api(order, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    """
    Ask PayMe (server-to-server) what really happened to this order's sale.

    Only ids already stored on the order are sent. Returns ``state``:
    ``refunded`` | ``partial`` | ``not_refunded`` | ``not_found`` | ``unavailable``, plus
    ``kind`` (refund|chargeback) and ``refunded_amount`` (Decimal ILS or None) taken from PayMe.
    """
    from services.payme_service import confirm_payme_sale_status

    stored = str(getattr(order, 'payme_transaction_id', None) or '').strip()
    sale_id = (matched_order_sale_id(order, payload or {}) if payload else None) or stored
    if not sale_id:
        return {'state': 'unavailable', 'error': 'missing_ids', 'kind': 'refund', 'refunded_amount': None}
    try:
        confirmed = confirm_payme_sale_status(
            payme_sale_id=sale_id, payme_transaction_id=None, order_id=order.pk
        )
    except Exception as exc:
        logger.warning('PayMe refund verify crashed order_id=%s: %s', getattr(order, 'pk', None), exc)
        return {'state': 'unavailable', 'error': str(exc), 'kind': 'refund', 'refunded_amount': None}
    if not isinstance(confirmed, dict) or not confirmed.get('ok'):
        err = (confirmed or {}).get('error') if isinstance(confirmed, dict) else 'confirm_failed'
        return {'state': 'unavailable', 'error': err or 'confirm_failed', 'kind': 'refund', 'refunded_amount': None}
    if not confirmed.get('found'):
        return {'state': 'not_found', 'error': None, 'kind': 'refund', 'refunded_amount': None}

    item = confirmed.get('raw') if isinstance(confirmed.get('raw'), dict) else {}
    word = _payme_item_status_word(item)
    amount = _payme_item_refunded_amount(item)
    kind = 'chargeback' if 'chargeback' in word else 'refund'
    if word in _PARTIAL_REFUND_STATUSES:
        return {'state': 'partial', 'error': None, 'kind': 'refund', 'refunded_amount': amount}
    if word in _FULL_REFUND_STATUSES:
        total = order.total_paid_by_buyer if order.total_paid_by_buyer is not None else order.total_amount
        if amount is not None and total is not None and amount < Decimal(str(total)):
            return {'state': 'partial', 'error': None, 'kind': kind, 'refunded_amount': amount}
        return {'state': 'refunded', 'error': None, 'kind': kind, 'refunded_amount': amount}
    return {'state': 'not_refunded', 'error': None, 'kind': 'refund', 'refunded_amount': None}


def _add_order_marker(order, marker: str, *, set_at: bool = False) -> list[str]:
    """Append an idempotent staff marker to ``needs_refund_reason`` (queryable). Caller saves."""
    current = order.needs_refund_reason or ''
    if marker not in current:
        note = f'{current}; {marker}' if current else marker
        order.needs_refund_reason = note[-255:]
    fields = ['needs_refund_reason']
    if set_at and not order.needs_refund_at:
        order.needs_refund_at = timezone.now()
        fields.append('needs_refund_at')
    return fields


def _release_refunded_order_promos(order, payout) -> str:
    """Free coupon slot and launch-bonus quota of a fully refunded order. Tickets stay sold."""
    from users.models import CouponRedemption, Coupon, SellerBonusCampaign, SellerPayout
    from users.coupons import release_coupon_redemption
    from django.db.models import F

    notes = []
    release_coupon_redemption(order)  # pending redemption (no-op otherwise)
    redemption = (
        CouponRedemption.objects.select_for_update()
        .filter(order=order, status=CouponRedemption.STATUS_REDEEMED)
        .first()
    )
    if redemption is not None:
        redemption.status = CouponRedemption.STATUS_RELEASED
        redemption.released_at = timezone.now()
        redemption.save(update_fields=['status', 'released_at', 'updated_at'])
        Coupon.objects.filter(pk=redemption.coupon_id, redemption_count__gt=0).update(
            redemption_count=F('redemption_count') - 1
        )
        notes.append('coupon released')
    if (
        payout is not None
        and payout.payout_status == SellerPayout.PayoutStatus.CANCELLED
        and Decimal(payout.seller_bonus_amount or 0) > 0
    ):
        # One-shot: admin cancel and the later PayMe refund webhook both reach here for the
        # same order; the persisted marker stops a second decrement of the campaign quota.
        already = BONUS_SLOT_RELEASED_MARKER in (order.needs_refund_reason or '')
        campaign = None if already else SellerBonusCampaign.objects.select_for_update().filter(pk=1).first()
        if campaign is not None and campaign.claimed_sales_count > 0:
            campaign.claimed_sales_count -= 1
            campaign.save(update_fields=['claimed_sales_count', 'updated_at'])
            fields = _add_order_marker(order, BONUS_SLOT_RELEASED_MARKER)
            order.save(update_fields=fields + ['updated_at'])
            notes.append('launch bonus slot released')
    return ', '.join(notes)


def _refund_staff_alert(headline: str, detail: str, *, order_id, order=None, payout_id=None) -> None:
    try:
        from users.notifications import notify_staff_payment_alert

        notify_staff_payment_alert(headline, detail, order=order, order_id=order_id, payout_id=payout_id)
    except Exception:
        logger.error('refund staff alert failed order_id=%s', order_id, exc_info=True)


def handle_payme_partial_refund(order_id: int, *, source: str, refunded_amount: Decimal | None = None) -> str:
    """
    PayMe-verified PARTIAL refund: no automatic reversal. Persist a marker on the order
    (``partial_refund_review``) and alert staff. Returns ``partial_flagged`` | ``already_flagged`` |
    ``already_refunded`` | ``ignored`` | ``order_missing``.
    """
    from users.models import Order

    amt = f'{refunded_amount}' if refunded_amount is not None else 'unknown'
    marker = f'{PARTIAL_REFUND_MARKER} amount={amt}'
    with transaction.atomic():
        order = Order.objects.select_for_update().filter(pk=order_id).first()
        if order is None:
            return 'order_missing'
        if order.status == 'refunded':
            return 'already_refunded'
        if order.status not in ('paid', 'completed', 'needs_refund'):
            result = 'ignored'
        else:
            if PARTIAL_REFUND_MARKER in (order.needs_refund_reason or ''):
                return 'already_flagged'
            fields = _add_order_marker(order, marker, set_at=True)
            order.save(update_fields=fields + ['updated_at'])
            result = 'partial_flagged'
    logger.error('PayMe PARTIAL refund order_id=%s amount=%s source=%s result=%s', order_id, amt, source, result)
    _refund_staff_alert(
        f'החזר חלקי התקבל מ-PayMe להזמנה #{order_id}',
        f'partial refund amount={amt} status={order.status}: NOT reversed automatically - staff review required',
        order_id=order_id,
        order=order,
    )
    return result


def handle_payme_refund_or_chargeback(
    order_id: int, *, source: str, kind: str = 'refund', refunded_amount: Decimal | None = None
) -> str:
    """
    PayMe-VERIFIED full refund / chargeback for an order (callers must confirm via the PayMe
    API first): mark it ``refunded``, cancel the seller's pending payout, reverse the wallet
    credit, release coupon / launch-bonus quota - all in ONE atomic block.

    Idempotent: a repeated notification finds the order already ``refunded`` and does nothing.
    If the payout was already transferred (or the seller already withdrew so the credit cannot
    be reversed) the order is still marked refunded with a persistent ``clawback_required``
    marker and staff are alerted. Tickets stay sold (PDF already delivered).
    Returns ``refunded`` | ``already_refunded`` | ``ignored`` | ``order_missing``.
    """
    from django.core.exceptions import ValidationError

    from users.models import Order, SellerPayout
    from wallets.services import cancel_seller_payout

    payout_note = 'no payout row'
    payout_id = None
    extra = ''
    order = None
    with transaction.atomic():
        order = Order.objects.select_for_update().filter(pk=order_id).first()
        if order is None:
            return 'order_missing'
        if order.status == 'refunded':
            return 'already_refunded'
        if order.status not in ('paid', 'completed', 'needs_refund'):
            logger.warning(
                'PayMe %s notify for order_id=%s in status=%s source=%s', kind, order_id, order.status, source
            )
            result_status = order.status
            order = None
        else:
            result_status = None
            order.status = 'refunded'
            order.payme_status = (kind or 'refund')[:64]
            order.save(update_fields=['status', 'payme_status', 'updated_at'])

            payout = SellerPayout.objects.select_for_update().filter(order_id=order.pk).first()
            clawback = None
            if payout is not None:
                payout_id = payout.pk
                if payout.payout_status == SellerPayout.PayoutStatus.TRANSFERRED:
                    payout_note = 'PAYOUT ALREADY TRANSFERRED to seller - manual clawback required (NOT reversed)'
                    clawback = f'{CLAWBACK_MARKER} payout={payout.pk} transferred'
                else:
                    try:
                        with transaction.atomic():  # savepoint: a failed reversal must not undo the refund
                            cancel_seller_payout(payout, reason=f'PayMe {kind} order #{order.pk}')
                        payout_note = 'payout cancelled and wallet credit reversed'
                        payout.refresh_from_db()
                    except ValidationError as exc:
                        payout_note = (
                            f'wallet reversal FAILED ({"; ".join(exc.messages)}) - '
                            'manual clawback required (order marked refunded)'
                        )
                        clawback = f'{CLAWBACK_MARKER} payout={payout.pk} reversal_failed'
            if clawback:
                fields = _add_order_marker(order, clawback, set_at=True)
                order.save(update_fields=fields + ['updated_at'])
            extra = _release_refunded_order_promos(order, payout)

    if order is None:
        # Verified refund for an order that was never paid (pending_payment / cancelled / expired ...).
        logger.error('PayMe VERIFIED %s on order_id=%s status=%s', kind, order_id, result_status)
        _refund_staff_alert(
            f'החזר מאומת מ-PayMe להזמנה שאינה בסטטוס שולם (#{order_id})',
            f'{kind} for order in status={result_status} source={source}: handle manually',
            order_id=order_id,
        )
        return 'ignored'

    amt = f' amount={refunded_amount}' if refunded_amount is not None else ''
    logger.error(
        'PayMe %s processed order_id=%s payout_id=%s source=%s result=%s',
        kind, order_id, payout_id, source, payout_note,
    )
    _refund_staff_alert(
        f'{"החזר" if kind == "refund" else "Chargeback"} התקבל מ-PayMe להזמנה #{order_id}',
        f'{kind}{amt}: {payout_note}. Tickets stay sold (PDF already delivered).'
        + (f' {extra}.' if extra else ''),
        order_id=order_id,
        order=order,
        payout_id=payout_id,
    )
    return 'refunded'


def finalize_pending_order_to_paid(
    order_id: int,
    source: str = 'payme',
    *,
    force_from_admin: bool = False,
    force_reclaim: bool = False,
    psp_confirmed: bool = False,
) -> tuple[bool, str | None]:
    """
    Run the same inventory + status transition as confirm_order_payment (without user session checks).
    Caller must verify webhook signature / PSP trust first.

    When force_from_admin or force_reclaim is True, also accepts cancelled/expired/pending
    stuck orders, skips reservation-expiry checks, and re-claims released inventory so the
    buyer gets the same paid order + sold tickets + payout ledger + receipt email.

    ``psp_confirmed`` marks a success that PayMe's own API confirmed (webhook / status
    poll). It may arrive after the payment deadline: the order is then finalized if its
    tickets are still free/claimable, otherwise it becomes ``needs_refund`` and this
    returns ``(False, 'needs_refund')`` (no refund is issued automatically).
    """
    from users.models import Order, Ticket
    from users.ticket_status import PAYMENT_HOLD_MINUTES
    from users.views import (
        _apply_order_pricing_fields,
        _finalize_group_sale_ticket_rows,
        _finalize_offers_after_sale,
        _verify_reservations_fresh,
        release_abandoned_carts,
    )
    from datetime import timedelta

    from rest_framework.exceptions import PermissionDenied

    reclaim = bool(force_from_admin or force_reclaim)
    late_refund_reason: str | None = None

    try:
        if not reclaim and not psp_confirmed:
            release_abandoned_carts()
        with transaction.atomic():
            order = Order.objects.select_for_update().filter(pk=order_id).first()
            if not order:
                return False, 'order_missing'
            if order.status == 'paid':
                _fulfill_paid_order_ticket_rows(order)
                try:
                    from users.payout_ledger import ensure_seller_payout_for_order

                    ensure_seller_payout_for_order(order)
                except Exception as payout_exc:
                    _alert_payout_failure(order_id, f'payout reconcile failed: {payout_exc}')
                return True, None

            allowed = _FINALIZE_ADMIN_FORCE_STATUSES if reclaim else _FINALIZE_DEFAULT_STATUSES
            if order.status not in allowed:
                return False, 'order_not_pending'

            if _sale_bound_to_other_paid_order(order):
                logger.error(
                    'finalize_pending_order_to_paid refused: sale already bound to another paid order '
                    'order_id=%s',
                    order_id,
                )
                return False, 'payme_sale_already_bound_to_paid_order'

            if reclaim:
                conflict = _tickets_claimed_by_other_paid_order(order)
                if conflict is not None and psp_confirmed and not force_from_admin:
                    raise _LateNeedsRefund(f'tickets already sold on order {conflict}')
                if conflict is not None:
                    logger.warning(
                        'finalize_pending_order_to_paid reclaim blocked order_id=%s '
                        'tickets already on paid order_id=%s',
                        order_id,
                        conflict,
                    )
                    return False, f'ticket_already_sold_on_order_{conflict}'

            negotiated_offer = order.pending_offer
            ticket_ref = order.ticket

            if reclaim:
                # Cancelled / expired holds often released inventory back to active — reclaim.
                ticket_ids = list(order.ticket_ids or [])
                if not ticket_ids and order.ticket_id:
                    ticket_ids = [order.ticket_id]
                if order.held_ticket_id and order.held_ticket_id not in ticket_ids:
                    ticket_ids.append(order.held_ticket_id)
                if not ticket_ids:
                    return False, 'ticket_mismatch'
                if psp_confirmed and not force_from_admin:
                    claimable, why = _late_payment_tickets_claimable(order, ticket_ids)
                    if not claimable:
                        raise _LateNeedsRefund(why)
                _reclaim_sale_ticket_rows(order, ticket_ids)
                ticket_ref = Ticket.objects.filter(pk=ticket_ids[0]).first() or ticket_ref
            elif order.held_ticket_id and order.held_quantity:
                t = Ticket.objects.select_for_update().get(pk=order.held_ticket_id)
                # A PSP-confirmed (possibly late) payment still owns the quantity this
                # pending order is holding; only the unconfirmed path enforces the age cap.
                if not psp_confirmed and timezone.now() - order.created_at > timedelta(
                    minutes=PAYMENT_HOLD_MINUTES + 5
                ):
                    raise ValueError('checkout_expired')
                if (t.available_quantity or 0) <= 0:
                    t.status = 'sold'
                t.reserved_at = None
                t.locked_until = None
                t.reserved_by = None
                t.reservation_email = None
                t.save(
                    update_fields=[
                        'status',
                        'available_quantity',
                        'reserved_at',
                        'locked_until',
                        'reserved_by',
                        'reservation_email',
                        'updated_at',
                    ]
                )
                ticket_ref = t
            else:
                tix = list(
                    Ticket.objects.select_for_update()
                    .filter(pk__in=(order.ticket_ids or []))
                    .order_by('pk')
                )
                if len(tix) != len(order.ticket_ids or []):
                    raise ValueError('ticket_mismatch')
                user_obj = order.user if order.user_id else None
                ge = (order.guest_email or '').strip()
                if psp_confirmed:
                    try:
                        _verify_reservations_fresh(tix, user=user_obj, guest_email=ge)
                    except (ValueError, PermissionDenied):
                        # Late success: the hold lapsed. Still ours if the rows are free/claimable.
                        claimable, why = _late_payment_tickets_claimable(order, order.ticket_ids)
                        if not claimable:
                            raise _LateNeedsRefund(why)
                else:
                    _verify_reservations_fresh(tix, user=user_obj, guest_email=ge)
                lock_and_mark_tickets_sold(order.ticket_ids)

            _finalize_offers_after_sale(
                ticket_ids=list(order.ticket_ids or []),
                winning_offer=negotiated_offer,
            )
            claimed = Order.objects.filter(pk=order.pk, status__in=tuple(allowed)).update(
                status='paid',
                payment_confirm_token=None,
                updated_at=timezone.now(),
            )
            if claimed != 1:
                order.refresh_from_db()
                if order.status == 'paid':
                    _fulfill_paid_order_ticket_rows(order)
                    try:
                        from users.payout_ledger import ensure_seller_payout_for_order

                        ensure_seller_payout_for_order(order)
                    except Exception as payout_exc:
                        _alert_payout_failure(order_id, f'CAS loser payout reconcile failed: {payout_exc}')
                    return True, None
                return False, 'order_not_pending'

            order.refresh_from_db()
            order.status = 'paid'
            order.payment_confirm_token = None
            update_fields = ['status', 'payment_confirm_token', 'updated_at']
            if reclaim:
                # Clear stale hold pointers left from abandoned-checkout / buyer cancel.
                order.held_ticket = None
                order.held_quantity = 0
                update_fields.extend(['held_ticket', 'held_quantity'])
                if force_from_admin and (
                    not (order.payme_status or '').strip()
                    or order.payme_status in (
                        'initialized',
                        'pending',
                        'unknown',
                    )
                ):
                    order.payme_status = 'admin_force_paid'
                    update_fields.append('payme_status')
            order.save(update_fields=list(dict.fromkeys(update_fields)))
            _apply_order_pricing_fields(
                order, negotiated_offer, ticket_ref, order.quantity, preserve_existing=True
            )
            from users.coupons import finalize_coupon_redemption

            finalize_coupon_redemption(order)

            from users.payout_ledger import ensure_seller_payout_for_order

            ensure_seller_payout_for_order(order)
            logger.warning(
                'finalize_pending_order_to_paid ok order_id=%s source=%s reclaim=%s',
                order_id,
                source,
                reclaim,
            )
    except _LateNeedsRefund as e:
        late_refund_reason = str(e) or 'tickets_unavailable'
    except ValueError as e:
        logger.warning('finalize_pending_order_to_paid order_id=%s: %s', order_id, e)
        return False, str(e)
    except Exception:
        logger.exception('finalize_pending_order_to_paid order_id=%s', order_id)
        return False, 'internal_error'

    if late_refund_reason is not None:
        _record_late_payment_needs_refund(order_id, late_refund_reason, source=source)
        return False, 'needs_refund'

    try:
        from users.utils.emails import queue_paid_order_receipt_email

        queue_paid_order_receipt_email(order_id, source=source)
    except Exception:
        logger.error(
            'payme finalize: receipt email dispatch crashed order_id=%s source=%s',
            order_id,
            source,
            exc_info=True,
        )

    try:
        from users.notifications import notify_seller_ticket_sold_escrow

        ord_row = Order.objects.filter(pk=order_id).first()
        if ord_row:
            notify_seller_ticket_sold_escrow(ord_row)
    except Exception:
        logger.error(
            'payme finalize: seller notification failed order_id=%s source=%s',
            order_id,
            source,
            exc_info=True,
        )

    logger.info('Order %s finalized to paid via %s', order_id, source)
    return True, None


def unresolved_money_markers(reason: str | None) -> set[str]:
    """Money-alert markers in ``needs_refund_reason`` added after the last staff_resolved note."""
    tail = (reason or '').rsplit(STAFF_RESOLVED_MARKER, 1)[-1]
    return {m for m in ('duplicate_charge', CLAWBACK_MARKER, PARTIAL_REFUND_MARKER) if m in tail}
