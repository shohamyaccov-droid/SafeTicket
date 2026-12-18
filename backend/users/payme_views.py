"""
Payme HTTP handlers: hosted-checkout init + PSP webhooks.
Payme webhook lives at /api/payments/webhook/payme/ (see safeticket.urls).
"""
from __future__ import annotations

import logging
import time
from typing import Any

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.utils import OperationalError
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes, permission_classes, throttle_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from services.payme_service import (
    PayMeError,
    PayMeSettings,
    confirm_payme_sale_status,
    fallback_buyer_name_from_email,
    generate_payme_sale_for_order,
    normalize_payme_buyer_phone,
    resolve_buyer_details_for_order,
)

from .models import Order, PayMeWebhookLog
from .payments import (
    order_payme_sale_ids,
    build_payme_webhook_idempotency_key,
    _extract_payme_status_raw,
    _record_late_payment_needs_refund,
    _sanitize_payme_log_payload,
    extract_payme_raw_sign_fields,
    finalize_payme_webhook_once,
    log_payme,
    log_payme_dev,
    normalize_payme_webhook_status,
    handle_payme_refund_or_chargeback,
    parse_payme_raw_body_fields,
    payme_api_amount_matches_order,
    payme_webhook_already_completed,
    verify_payme_webhook_request,
    webhook_should_finalize_success,
    webhook_success_requires_reclaim,
)
from .shabbat import shabbat_forbidden_response
from .throttles import CheckoutMutationScopedThrottle, PaymeWebhookScopedThrottle

logger = logging.getLogger(__name__)

_PAYME_WEBHOOK_PARSERS = (FormParser, MultiPartParser, JSONParser)


def _headers_to_jsonable(request) -> dict[str, str]:
    try:
        return {str(k): str(v) for k, v in request.headers.items()}
    except Exception:
        return {}


def _capture_payme_webhook_log(request) -> PayMeWebhookLog | None:
    """
    Persist exact wire bytes + headers before any business parsing / HMAC.
    Must be the first side-effect in payme_webhook.
    """
    try:
        raw_bytes = getattr(request, 'body', None) or b''
        if isinstance(raw_bytes, memoryview):
            raw_bytes = raw_bytes.tobytes()
        raw_text = raw_bytes.decode('utf-8', errors='replace') if isinstance(raw_bytes, (bytes, bytearray)) else str(raw_bytes)
        return PayMeWebhookLog.objects.create(
            raw_body=raw_text,
            headers=_headers_to_jsonable(request),
            is_valid=False,
            error_message='unprocessed',
        )
    except Exception:
        logger.exception('PayMe webhook: failed to persist PayMeWebhookLog (continuing without log)')
        return None


def _finalize_payme_webhook_log(
    webhook_log: PayMeWebhookLog | None,
    *,
    is_valid: bool,
    error_message: str | None,
) -> None:
    if webhook_log is None:
        return
    try:
        webhook_log.is_valid = bool(is_valid)
        webhook_log.error_message = error_message
        webhook_log.save(update_fields=['is_valid', 'error_message'])
    except Exception:
        logger.exception('PayMe webhook: failed to update PayMeWebhookLog id=%s', getattr(webhook_log, 'pk', None))


def _coerce_payme_payload_dict(data: Any) -> dict[str, Any]:
    """Normalize DRF request.data / Django POST into a flat string-keyed dict."""
    if data is None:
        return {}
    raw: dict[str, Any]
    if hasattr(data, 'dict'):
        try:
            raw = data.dict()
        except Exception:
            raw = {str(k): data.get(k) for k in data.keys()} if hasattr(data, 'keys') else {}
    elif isinstance(data, dict):
        raw = dict(data)
    elif hasattr(data, 'keys'):
        raw = {str(k): data.get(k) for k in data.keys()}
    else:
        return {}

    # Bit / wallet notifies include empty card fields in the HMAC string. Keep keys
    # with empty-string values so signature verification still matches PayMe.
    out: dict[str, Any] = {}
    for key, value in raw.items():
        key_s = str(key)
        if value in (None, 'null', 'None'):
            out[key_s] = ''
        else:
            out[key_s] = value
    return out


def _parse_payme_webhook_payload(request, *, raw_body: bytes | None = None) -> dict[str, Any]:
    """
    Business payload from the raw body only (parse_qsl / JSON), not request.POST.
    Falls back to DRF data only when the body is empty.
    """
    try:
        body = raw_body if raw_body is not None else (getattr(request, 'body', None) or b'')
        fields = parse_payme_raw_body_fields(body)
        if fields:
            return dict(fields)
        if hasattr(request, 'data') and request.data:
            return _coerce_payme_payload_dict(request.data)
    except Exception as exc:
        logger.warning('payme_webhook payload parse failed: %s', exc)
        return {}
    return {}


def _payload_sources(payload: dict[str, Any]):
    for source in (
        payload,
        payload.get('metadata') if isinstance(payload.get('metadata'), dict) else {},
        payload.get('data') if isinstance(payload.get('data'), dict) else {},
        payload.get('result') if isinstance(payload.get('result'), dict) else {},
        payload.get('payment') if isinstance(payload.get('payment'), dict) else {},
        payload.get('transaction') if isinstance(payload.get('transaction'), dict) else {},
        payload.get('sale') if isinstance(payload.get('sale'), dict) else {},
    ):
        yield source


def _extract_payme_value(payload: dict[str, Any], keys: tuple[str, ...]) -> tuple[Any, str | None]:
    for source in _payload_sources(payload):
        for key in keys:
            value = source.get(key)
            if value not in (None, ''):
                return value, key
    return None, None


def _extract_payme_order_reference(payload: dict[str, Any]) -> tuple[Any, str | None]:
    """Legacy merchant order fields, if PayMe sends them."""
    return _extract_payme_value(payload, ('merchant_order_id', 'merchantOrderId', 'order_id', 'orderId'))


def _extract_explicit_merchant_order_id(payload: dict[str, Any]) -> tuple[Any, str | None]:
    """Prefer TradeTix merchant fields; avoid PayMe-internal order_id when possible."""
    return _extract_payme_value(payload, ('merchant_order_id', 'merchantOrderId'))


def _extract_payme_transaction_reference(payload: dict[str, Any]) -> tuple[Any, str | None]:
    """PayMe sale/transaction id stored on Order.payme_transaction_id during init."""
    return _extract_payme_value(
        payload,
        ('payme_sale_code', 'payme_sale_id', 'sale_id', 'payme_transaction_id', 'transaction_id', 'transactionId'),
    )


def _extract_payme_transaction_references(payload: dict[str, Any]) -> tuple[list[str], dict[str, str]]:
    """Collect all PayMe sale/transaction identifiers sent in the callback."""
    keys = ('payme_sale_code', 'payme_sale_id', 'sale_id', 'payme_transaction_id', 'transaction_id', 'transactionId')
    refs: list[str] = []
    sources: dict[str, str] = {}
    for source in _payload_sources(payload):
        for key in keys:
            value = source.get(key)
            if value in (None, ''):
                continue
            ref = str(value).strip()
            if not ref or ref in sources:
                continue
            refs.append(ref)
            sources[ref] = key
    return refs, sources


def _resolve_order_from_payme_webhook(
    payload: dict[str, Any],
    *,
    possible_payme_refs: list[str],
    oid_raw: Any,
) -> tuple[Order | None, str | None]:
    """
    Resolve Order for a PayMe callback.

    Primary: match any sale/transaction ref to Order.payme_transaction_id (set at init).
    Fallback: merchant_order_id / order_id — Apple Pay often posts a new TRAN id without
    the original payme_sale_id, so sale-id lookup alone would 404 a paid wallet charge.
    """
    if possible_payme_refs:
        order = Order.objects.filter(payme_transaction_id__in=possible_payme_refs).first()
        if order:
            return order, 'payme_transaction_id'
        # Earlier sale of an order that was re-initialised (small set; exact match in Python).
        wanted = set(possible_payme_refs)
        for cand in Order.objects.filter(payme_previous_sale_ids__isnull=False).order_by('-id')[:500]:
            if wanted & set(order_payme_sale_ids(cand)):
                return cand, 'payme_previous_sale_id'

    # Explicit TradeTix merchant id first, then generic order_id (wallet notifies).
    candidates: list[tuple[Any, str]] = []
    explicit_raw, explicit_src = _extract_explicit_merchant_order_id(payload)
    if explicit_raw not in (None, ''):
        candidates.append((explicit_raw, explicit_src or 'merchant_order_id'))
    if oid_raw not in (None, '') and (explicit_raw in (None, '') or str(oid_raw) != str(explicit_raw)):
        candidates.append((oid_raw, 'order_id_fallback'))

    for raw, source in candidates:
        try:
            oid = int(raw)
        except (TypeError, ValueError):
            continue
        order = Order.objects.filter(
            pk=oid,
            status__in=(
                'pending_payment',
                'paid',
                'cancelled',
                'canceled',
                'expired',
                'pending',
            ),
        ).first()
        if order:
            logger.warning(
                'PayMe webhook resolved order_id=%s via %s (sale refs did not match stored payme_transaction_id)',
                oid,
                source,
            )
            return order, source
    return None, None


def _canonicalize_webhook_payload_for_order(payload: dict[str, Any], order: Order) -> dict[str, Any]:
    """
    Align Apple Pay / wallet payloads with verification expectations.

    - Fill merchant_order_id with Order.pk only when PayMe omitted our merchant field
      (wallet notifies often send a PayMe-internal order_id instead). Never overwrite an
      explicit merchant_order_id — verify must still reject mismatches.
    - If the notify has no sale/transaction refs at all, inject the init-time sale id.
      Never inject over a conflicting TRAN — that would let a forged merchant_order_id
      + wrong transaction_id finalize an order.
    """
    out = dict(payload)
    if out.get('merchant_order_id') in (None, '') and out.get('merchantOrderId') in (None, ''):
        out['merchant_order_id'] = str(order.pk)
        logger.warning(
            'PayMe webhook filled merchant_order_id=%s after order lookup (PayMe omitted merchant field)',
            order.pk,
        )
    stored = str(order.payme_transaction_id or '').strip()
    if stored:
        refs, _ = _extract_payme_transaction_references(out)
        if not refs:
            out['payme_sale_id'] = stored
            out['transaction_id'] = stored
            logger.warning(
                'PayMe webhook injected stored payme_sale_id for order_id=%s (payload had no sale/transaction refs)',
                order.pk,
            )
        elif stored not in refs:
            logger.warning(
                'PayMe webhook payload refs=%s do not include stored payme_sale_id for order_id=%s '
                '(will fail verify unless a matching ref is present)',
                refs,
                order.pk,
            )
    return out


def _payme_ids_for_api_confirm(payload: dict[str, Any], order: Order) -> tuple[str | None, str | None]:
    """
    Ids for the live PayMe lookup: a sale id already bound to THIS order (current, or an
    earlier one from re-init) — the one the payload names, else the stored current id.

    The payload only SELECTS among the order's own ids; an id that is not already on the
    order is never used, so another order's paid sale can't confirm this order.
    """
    from .payments import matched_order_sale_id

    stored = str(getattr(order, 'payme_transaction_id', None) or '').strip()
    chosen = matched_order_sale_id(order, payload) or stored
    return (chosen or None, None)


def _log_payme_webhook_rejection(reason: str, *, order_id: int | None = None, payload: dict[str, Any] | None = None):
    logger.warning(
        'PayMe webhook rejection reason: %s order_id=%s payload=%s',
        reason,
        order_id,
        _sanitize_payme_log_payload(payload),
    )
    log_payme('webhook_rejected', order_id=order_id, payload={'reason': reason, 'payload': payload or {}})


_PAYME_WEBHOOK_MAX_BODY_BYTES = 256 * 1024


@csrf_exempt
@api_view(['POST'])
@parser_classes(_PAYME_WEBHOOK_PARSERS)
@permission_classes([AllowAny])
@throttle_classes([PaymeWebhookScopedThrottle])
def payme_webhook(request):
    """
    Payme → TradeTix status updates. Configure Payme dashboard to POST here.

    Handles card and Apple Pay / wallet notifies. Apple Pay often differs by:
    PayMe-internal order_id, nested sale.status, alternate TRAN vs init payme_sale_id,
    and sometimes omitted amount fields.

    Every notify is persisted to PayMeWebhookLog (raw body + headers) before parsing
    so unpaid / fake callbacks can be replayed offline. Fulfillment is gated on a
    direct PayMe get-sales / get-transactions lookup — not the webhook body.
    """
    # Body size cap BEFORE anything is persisted / logged (unauthenticated endpoint).
    try:
        declared_len = int(request.META.get('CONTENT_LENGTH') or 0)
    except (TypeError, ValueError):
        declared_len = 0
    too_big = declared_len > _PAYME_WEBHOOK_MAX_BODY_BYTES
    if not too_big:
        try:
            too_big = len(request.body or b'') > _PAYME_WEBHOOK_MAX_BODY_BYTES
        except Exception:  # RequestDataTooBig / broken stream
            too_big = True
    if too_big:
        logger.warning(
            'PayMe webhook rejected: body too large remote_addr=%s', request.META.get('REMOTE_ADDR')
        )
        return Response({'error': 'payload too large'}, status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE)

    # First side-effect after the size cap: capture exact wire bytes before any business logic.
    webhook_log = _capture_payme_webhook_log(request)
    outcome: dict[str, Any] = {'is_valid': False, 'error_message': 'unprocessed'}

    payload: dict[str, Any] | None = None
    order_id: int | None = None
    try:
        try:
            raw_body = getattr(request, 'body', None) or b''
            if isinstance(raw_body, memoryview):
                raw_body = raw_body.tobytes()
        except Exception as exc:
            logger.warning('PayMe webhook body read error: %s', exc)
            outcome['error_message'] = 'payload_parse_error'
            _log_payme_webhook_rejection('payload_parse_error', payload={'error': str(exc)})
            return Response({'error': 'empty payload', 'reason': 'payload_parse_error'}, status=status.HTTP_400_BAD_REQUEST)

        incoming_for_log = parse_payme_raw_body_fields(raw_body)

        logger.info(
            'PayMe webhook incoming content_type=%s remote_addr=%s log_id=%s',
            request.content_type,
            request.META.get('REMOTE_ADDR'),
            getattr(webhook_log, 'pk', None),
        )
        log_payme(
            'webhook_incoming',
            payload={
                'content_type': request.content_type,
                'webhook_log_id': getattr(webhook_log, 'pk', None),
                'raw': incoming_for_log,
            },
        )

        payload = _parse_payme_webhook_payload(request, raw_body=raw_body)
        if not payload:
            outcome['error_message'] = 'empty_payload'
            _log_payme_webhook_rejection('empty_payload', payload={'content_type': request.content_type})
            return Response({'error': 'empty payload', 'reason': 'empty_payload'}, status=status.HTTP_400_BAD_REQUEST)

        if not isinstance(payload, dict):
            reason = f'invalid_payload_type:{type(payload).__name__}'
            outcome['error_message'] = reason
            _log_payme_webhook_rejection(reason)
            return Response({'error': 'expected object', 'reason': reason}, status=status.HTTP_400_BAD_REQUEST)

        # Always capture a sanitized snapshot of the exact callback for support/debug.
        try:
            log_payme('webhook_full_payload', payload=payload)
            log_payme_dev('webhook_full_payload', payload=payload)
        except Exception as log_exc:
            logger.warning('PayMe webhook payload logging failed: %s', log_exc)

        payme_ref_raw, payme_ref_source = _extract_payme_transaction_reference(payload)
        possible_payme_refs, payme_ref_sources = _extract_payme_transaction_references(payload)
        oid_raw, oid_source = _extract_payme_order_reference(payload)
        logger.warning(
            'PayMe webhook extracted payme reference=%s source=%s possible_payme_refs=%s '
            'merchant_order_reference=%s merchant_source=%s payload_keys=%s',
            payme_ref_raw,
            payme_ref_source,
            possible_payme_refs,
            oid_raw,
            oid_source,
            list(payload.keys()),
        )

        log_payme(
            'webhook_incoming',
            payload={
                'keys': list(payload.keys()),
                'merchant_order_id': oid_raw,
                'merchant_order_id_source': oid_source,
                'payme_reference': payme_ref_raw,
                'payme_reference_source': payme_ref_source,
                'possible_payme_references': possible_payme_refs,
                'status': payload.get('status') or payload.get('payment_status'),
                'payment_method': payload.get('payment_method')
                or payload.get('paymentMethod')
                or payload.get('payme_transaction_card_brand'),
            },
        )
        log_payme_dev(
            'webhook_raw_payload',
            order_id=None,
            content_type=request.content_type,
            merchant_order_id=oid_raw,
            merchant_order_id_source=oid_source,
            payme_reference=payme_ref_raw,
            payme_reference_source=payme_ref_source,
            possible_payme_references=possible_payme_refs,
            payload=payload,
        )

        if not possible_payme_refs and oid_raw in (None, ''):
            outcome['error_message'] = 'payme_transaction_reference_required'
            _log_payme_webhook_rejection('payme_transaction_reference_required', payload=payload)
            return Response(
                {'error': 'payme transaction reference required', 'reason': 'payme_transaction_reference_required'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        logger.warning(
            'PayMe webhook looking up Order by payme_transaction_id__in=%s sources=%s merchant_order=%s',
            possible_payme_refs,
            payme_ref_sources,
            oid_raw,
        )
        order, lookup_via = _resolve_order_from_payme_webhook(
            payload,
            possible_payme_refs=possible_payme_refs,
            oid_raw=oid_raw,
        )
        if not order:
            outcome['error_message'] = 'order_not_found_for_payme_transaction_id'
            _log_payme_webhook_rejection(
                'order_not_found_for_payme_transaction_id',
                payload={
                    'possible_payme_transaction_ids': possible_payme_refs,
                    'payme_reference_sources': payme_ref_sources,
                    'merchant_order_id': oid_raw,
                    'merchant_order_id_source': oid_source,
                },
            )
            return Response(
                {'error': 'order not found', 'reason': 'order_not_found_for_payme_transaction_id'},
                status=status.HTTP_404_NOT_FOUND,
            )

        order_id = int(order.pk)
        payme_ref = str(order.payme_transaction_id or '').strip()
        payme_ref_source = payme_ref_sources.get(payme_ref) or payme_ref_source or lookup_via

        # HMAC must use the original PayMe fields from raw body only (parse_qsl).
        raw_sign_fields = extract_payme_raw_sign_fields(request, raw_body=raw_body)
        signature_payload = raw_sign_fields if raw_sign_fields else dict(payload)

        try:
            payload = _canonicalize_webhook_payload_for_order(payload, order)
        except Exception as canon_exc:
            logger.exception(
                'PayMe webhook canonicalize failed order_id=%s: %s',
                order_id,
                canon_exc,
            )
            outcome['error_message'] = 'canonicalize_failed'
            _log_payme_webhook_rejection(
                'canonicalize_failed',
                order_id=order_id,
                payload={'error': str(canon_exc), 'raw_keys': list(signature_payload.keys())},
            )
            return Response(
                {'error': 'webhook failed', 'reason': 'canonicalize_failed'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            tid, norm = normalize_payme_webhook_status(payload)
            verified, verify_reason = verify_payme_webhook_request(
                request,
                payload=payload,
                order=order,
                raw_body=raw_body,
                signature_payload=signature_payload,
                check_amount=norm not in ('refunded', 'partial_refunded'),
            )
        except Exception as verify_exc:
            logger.exception(
                'PayMe webhook verify/normalize crashed order_id=%s: %s payload=%s',
                order_id,
                verify_exc,
                _sanitize_payme_log_payload(payload),
            )
            outcome['error_message'] = 'verify_exception'
            _log_payme_webhook_rejection(
                'verify_exception',
                order_id=order_id,
                payload={'error': str(verify_exc), 'payload': payload},
            )
            return Response(
                {'error': 'webhook failed', 'reason': 'verify_exception'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not verified:
            outcome['error_message'] = verify_reason or 'order_binding_failed'
            _log_payme_webhook_rejection(
                verify_reason,
                order_id=order_id,
                payload={
                    'lookup_via': lookup_via,
                    'merchant_order_id': oid_raw,
                    'merchant_order_id_source': oid_source,
                    'payme_reference': payme_ref,
                    'payme_reference_source': payme_ref_source,
                    'possible_payme_references': possible_payme_refs,
                    'transaction_id': tid,
                    'normalized_status': norm,
                    'stored_transaction_id': order.payme_transaction_id,
                    'order_currency': order.currency,
                    'order_total_paid_by_buyer': str(order.total_paid_by_buyer),
                    'order_total_amount': str(order.total_amount),
                    'signature_payload_keys': list(signature_payload.keys()),
                    'canonical_payload_keys': list(payload.keys()),
                    'webhook_log_id': getattr(webhook_log, 'pk', None),
                },
            )
            return Response({'error': 'invalid webhook', 'reason': verify_reason}, status=status.HTTP_403_FORBIDDEN)

        if norm in ('refunded', 'partial_refunded'):
            # The payload only binds ids/amount (no signature), so it is never trusted for a refund:
            # act ONLY when the PayMe API itself reports the sale as refunded / charged back.
            from .payments import handle_payme_partial_refund, verify_payme_refund_via_api

            check = verify_payme_refund_via_api(order, payload)
            if check['state'] == 'unavailable':
                outcome['error_message'] = f'payme_api_unavailable error={check.get("error")}'[:2000]
                logger.error('PayMe refund notify: API unavailable order_id=%s error=%s', order_id, check.get('error'))
                return Response(
                    {'received': True, 'finalized': False, 'reason': 'payme_api_unavailable'},
                    status=status.HTTP_503_SERVICE_UNAVAILABLE,
                )
            if check['state'] not in ('refunded', 'partial'):
                outcome['error_message'] = f'refund_not_confirmed_by_api state={check["state"]}'
                logger.error(
                    'PayMe refund notify NOT confirmed by API order_id=%s state=%s (ignored)',
                    order_id,
                    check['state'],
                )
                return Response(
                    {'received': True, 'finalized': False, 'reason': 'refund_not_confirmed'},
                    status=status.HTTP_200_OK,
                )
            kind = check['kind']
            try:
                if check['state'] == 'partial':
                    refund_result = handle_payme_partial_refund(
                        order_id, source='payme_webhook', refunded_amount=check['refunded_amount']
                    )
                    kind = 'partial_refund'
                else:
                    refund_result = handle_payme_refund_or_chargeback(
                        order_id,
                        source='payme_webhook',
                        kind=kind,
                        refunded_amount=check['refunded_amount'],
                    )
            except Exception:
                logger.exception('PayMe %s handling failed order_id=%s', kind, order_id)
                outcome['error_message'] = 'refund_handling_failed'
                return Response(
                    {'received': True, 'finalized': False, 'reason': 'refund_handling_failed'},
                    status=status.HTTP_409_CONFLICT,
                )
            outcome['is_valid'] = True
            outcome['error_message'] = None
            return Response(
                {'received': True, 'finalized': False, 'reason': kind, 'result': refund_result},
                status=status.HTTP_200_OK,
            )

        sale_for_confirm, txn_for_confirm = _payme_ids_for_api_confirm(payload, order)
        sale_for_log = sale_for_confirm
        try:
            confirmed = confirm_payme_sale_status(
                payme_sale_id=sale_for_confirm,
                payme_transaction_id=txn_for_confirm,
                order_id=order.pk,
            )
        except Exception as confirm_exc:
            logger.warning(
                'PayMe webhook API confirm crashed order_id=%s: %s',
                order_id,
                confirm_exc,
            )
            confirmed = {'ok': False, 'found': False, 'status': None, 'error': str(confirm_exc)}

        if not isinstance(confirmed, dict):
            confirmed = {'ok': False, 'found': False, 'status': None, 'error': 'confirm_failed'}
        api_status = confirmed.get('status')
        confirm_error = confirmed.get('error') or 'confirm_failed'
        confirm_http = confirmed.get('http_status')
        confirm_url = confirmed.get('url')
        confirm_body = (confirmed.get('response_text') or '')[:800]
        if not confirmed.get('ok'):
            outcome['error_message'] = (
                f'payme_api_unavailable http={confirm_http} url={confirm_url} '
                f'error={confirm_error} body={confirm_body}'
            )[:2000]
            logger.error(
                'PayMe webhook API unavailable order_id=%s http=%s url=%s error=%s body=%s',
                order_id,
                confirm_http,
                confirm_url,
                confirm_error,
                confirm_body,
            )
            _log_payme_webhook_rejection(
                'payme_api_unavailable',
                order_id=order_id,
                payload={
                    'error': confirm_error,
                    'http_status': confirm_http,
                    'url': confirm_url,
                    'response_text': confirm_body,
                    'sale': sale_for_log,
                    'txn': txn_for_confirm,
                    'attempts': confirmed.get('attempts'),
                },
            )
            return Response(
                {
                    'received': True,
                    'finalized': False,
                    'reason': 'payme_api_unavailable',
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        if not confirmed.get('found'):
            outcome['error_message'] = (
                f'payme_sale_not_found http={confirmed.get("http_status")} '
                f'url={confirmed.get("url")} body={(confirmed.get("response_text") or "")[:400]}'
            )[:2000]
            _log_payme_webhook_rejection(
                'payme_sale_not_found',
                order_id=order_id,
                payload={'sale': sale_for_log, 'txn': txn_for_confirm},
            )
            if order.status == 'paid':
                return Response(
                    {'received': True, 'finalized': True, 'reason': 'already_paid', 'order_status': 'paid'},
                    status=status.HTTP_200_OK,
                )
            return Response(
                {'received': True, 'finalized': False, 'reason': 'payme_sale_not_found'},
                status=status.HTTP_200_OK,
            )

        if api_status != 'success':
            reason = f'api_status_{api_status or "unknown"}'
            outcome['error_message'] = reason
            _log_payme_webhook_rejection(
                reason,
                order_id=order_id,
                payload={
                    'api_status': api_status,
                    'sale': sale_for_log,
                    'txn': txn_for_confirm,
                },
            )
            if order.status == 'paid':
                return Response(
                    {'received': True, 'finalized': True, 'reason': 'already_paid', 'order_status': 'paid'},
                    status=status.HTTP_200_OK,
                )
            return Response(
                {'received': True, 'finalized': False, 'reason': reason},
                status=status.HTTP_200_OK,
            )

        if order.status not in ('paid', 'completed'):
            amount_ok, amount_reason = payme_api_amount_matches_order(
                order, confirmed.get('raw') if isinstance(confirmed.get('raw'), dict) else {}
            )
        else:
            amount_ok, amount_reason = True, ''
        if not amount_ok:
            outcome['error_message'] = amount_reason
            logger.error(
                'PayMe webhook amount rejected order_id=%s reason=%s total_amount=%s',
                order_id,
                amount_reason,
                getattr(order, 'total_amount', None),
            )
            _log_payme_webhook_rejection(
                amount_reason,
                order_id=order_id,
                payload={'reason': amount_reason},
            )
            if amount_reason == 'payme_amount_mismatch':
                # PayMe says the sale succeeded but for a different amount: buyer paid, so
                # flag for manual refund and alert staff instead of failing silently.
                _record_late_payment_needs_refund(
                    int(order.pk), f'amount_mismatch: {amount_reason}', source='payme_webhook'
                )
            return Response(
                {'received': True, 'finalized': False, 'reason': amount_reason},
                status=status.HTTP_200_OK,
            )

        if order.status == 'needs_refund':
            # Late success already recorded (staff + buyer notified once). ACK so PayMe stops retrying.
            return Response(
                {
                    'received': True,
                    'finalized': False,
                    'reason': 'needs_refund',
                    'order_status': 'needs_refund',
                },
                status=status.HTTP_200_OK,
            )

        # Direct PayMe API confirmed completed/paid and the captured amount matches.
        norm = 'success'
        outcome['is_valid'] = True
        outcome['error_message'] = None

        idem_key = build_payme_webhook_idempotency_key(order, payload)
        sale_for_key = str(sale_for_confirm or txn_for_confirm or order.payme_transaction_id or '')[:128]
        # Never stamp 'success' over a refunded / needs_refund order (it would hide the refund).
        write_status = (
            order.status in ('pending_payment', 'paid', 'completed')
            or webhook_success_requires_reclaim(order.status)
        )
        for attempt in range(8 if write_status else 0):
            try:
                order.payme_status = norm
                order.save(update_fields=['payme_status', 'updated_at'])
                break
            except OperationalError as lock_exc:
                if 'locked' not in str(lock_exc).lower() or attempt == 7:
                    raise
                time.sleep(0.05 * (attempt + 1))
                order.refresh_from_db()

        if order.status == 'paid' and payme_webhook_already_completed(idem_key):
            return Response(
                {
                    'received': True,
                    'finalized': True,
                    'reason': 'already_processed',
                    'order_status': 'paid',
                    'idempotency_key': idem_key,
                }
            )

        if webhook_should_finalize_success(order.status) and (order.status == 'paid' or norm == 'success'):
            reclaim = webhook_success_requires_reclaim(order.status)
            try:
                last_lock = None
                ok = err = claim = None
                for attempt in range(8):
                    try:
                        ok, err, claim = finalize_payme_webhook_once(
                            order_id,
                            idempotency_key=idem_key,
                            sale_id=sale_for_key,
                            source=(
                                'payme_webhook_cancelled_recover'
                                if reclaim
                                else (
                                    'payme_webhook'
                                    if order.status == 'pending_payment'
                                    else 'payme_webhook_idempotent_reconcile'
                                )
                            ),
                            force_reclaim=reclaim,
                        )
                        last_lock = None
                        break
                    except OperationalError as lock_exc:
                        if 'locked' not in str(lock_exc).lower() or attempt == 7:
                            raise
                        last_lock = lock_exc
                        time.sleep(0.05 * (attempt + 1))
                        order.refresh_from_db()
                if last_lock is not None:
                    raise last_lock
            except Exception as fin_exc:
                logger.exception('PayMe webhook finalize crashed order_id=%s: %s', order_id, fin_exc)
                return Response(
                    {'received': True, 'finalized': False, 'reason': 'finalize_exception'},
                    status=status.HTTP_409_CONFLICT,
                )
            if not ok and err == 'needs_refund':
                # PayMe confirmed money after the hold expired and the tickets are gone.
                # 200 so PayMe does not retry forever; staff/buyer were notified and the
                # order is flagged needs_refund (no automatic refund).
                logger.error(
                    'PayMe webhook late payment without tickets order_id=%s -> needs_refund', order_id
                )
                return Response(
                    {
                        'received': True,
                        'finalized': False,
                        'reason': 'needs_refund',
                        'order_status': 'needs_refund',
                    },
                    status=status.HTTP_200_OK,
                )
            if not ok:
                logger.warning('PayMe webhook rejection reason: finalize_failed:%s order_id=%s', err, order_id)
                return Response(
                    {'received': True, 'finalized': False, 'reason': err or 'finalize_failed'},
                    status=status.HTTP_409_CONFLICT,
                )
            order.refresh_from_db()
            log_payme_dev(
                'webhook_finalize_success',
                order_id=order_id,
                order_status_after=order.status,
                ticket_status=getattr(order.ticket, 'status', None) if order.ticket_id else None,
                idempotency_claim=claim,
            )
            return Response(
                {
                    'received': True,
                    'finalized': True,
                    'order_status': order.status,
                    'idempotency_claim': claim,
                }
            )

        update_fields = ['payme_status', 'updated_at']
        if write_status:
            order.payme_status = norm or payload.get('status') or 'unknown'
        # Keep the init-time sale id stable; Apple Pay may send a different TRAN first.
        if tid and tid != payme_ref and payme_ref and tid in possible_payme_refs:
            logger.info(
                'PayMe webhook alternate transaction_id=%s retained stored payme_sale_id=%s order_id=%s',
                tid,
                payme_ref,
                order_id,
            )
        order.save(update_fields=list(dict.fromkeys(update_fields)))

        log_payme(
            'webhook_received',
            order_id=order_id,
            payload={'normalized': norm, 'transaction_id': tid, 'lookup_via': lookup_via},
        )
        log_payme_dev(
            'webhook_verified',
            order_id=order_id,
            normalized_status=norm,
            transaction_id=tid,
            order_status_before=order.status,
            payme_status_saved=order.payme_status,
            verified=verified,
            lookup_via=lookup_via,
        )

        if norm == 'failed':
            return Response({'received': True, 'finalized': False, 'order_status': order.status})

        # Bit often sends Authorisation before Capture. If we cannot finalize yet,
        # ACK 200 so PayMe still delivers the sale/capture notify (409 aborts the chain).
        logger.info(
            'PayMe webhook non-final status acknowledged order_id=%s normalized=%s raw_status=%s',
            order_id,
            norm,
            payload.get('notify_type')
            or payload.get('payme_sale_status')
            or payload.get('status'),
        )
        return Response(
            {
                'received': True,
                'finalized': False,
                'reason': 'webhook_status_not_finalizable',
                'order_status': order.status,
                'normalized_status': norm,
            },
            status=status.HTTP_200_OK,
        )
    except OperationalError as exc:
        if 'locked' not in str(exc).lower():
            raise
        logger.warning(
            'PayMe webhook hit a database write lock order_id=%s; waiting for the winning worker',
            order_id,
        )
        if order_id:
            for _ in range(20):
                time.sleep(0.1)
                locked_order = Order.objects.filter(pk=order_id).first()
                if locked_order is not None and locked_order.status == 'paid':
                    outcome['is_valid'] = True
                    outcome['error_message'] = None
                    return Response(
                        {
                            'received': True,
                            'finalized': True,
                            'reason': 'lock_wait_already_paid',
                            'order_status': 'paid',
                        }
                    )
        outcome['error_message'] = 'db_write_lock'
        return Response(
            {'received': True, 'finalized': False, 'reason': 'db_write_lock'},
            status=status.HTTP_409_CONFLICT,
        )
    except Exception as exc:
        logger.exception(
            'PayMe webhook failed unexpectedly: %s order_id=%s payload=%s',
            exc,
            order_id,
            _sanitize_payme_log_payload(payload),
        )
        _log_payme_webhook_rejection(
            'unexpected_exception',
            order_id=order_id,
            payload={'error': str(exc), 'payload': payload or {}},
        )
        outcome['error_message'] = str(exc) if settings.DEBUG else 'internal_error'
        return Response({'error': 'webhook failed', 'reason': 'internal_error'}, status=status.HTTP_400_BAD_REQUEST)
    finally:
        _finalize_payme_webhook_log(
            webhook_log,
            is_valid=bool(outcome.get('is_valid')),
            error_message=outcome.get('error_message'),
        )


def _return_url_host(url: str) -> str:
    """Hostname of ``url`` for logs (never the path or query, which may carry tokens)."""
    from urllib.parse import urlsplit

    try:
        return (urlsplit(url).hostname or '')[:100]
    except ValueError:
        return ''


def _allowed_return_url(url: str) -> str:
    """Return ``url`` only if it is https (http for localhost in DEBUG) on an allowed frontend origin."""
    from urllib.parse import urlsplit

    url = (url or '').strip()
    if not url:
        return ''
    try:
        parts = urlsplit(url)
        host = parts.hostname
        port = parts.port
    except ValueError:
        return ''
    if not host or parts.username or parts.password:
        return ''
    allowed = {str(o).strip().rstrip('/').lower() for o in getattr(settings, 'CORS_ALLOWED_ORIGINS', []) or []}
    fe = (getattr(settings, 'FRONTEND_ORIGIN', '') or '').strip().rstrip('/').lower()
    if fe:
        allowed.add(fe)
    origin = f'{parts.scheme}://{host}' + (f':{port}' if port else '')
    if parts.scheme == 'https' or (settings.DEBUG and parts.scheme == 'http' and host in ('localhost', '127.0.0.1')):
        if origin.lower() in allowed:
            return url
    return ''


@csrf_exempt
@api_view(['POST'])
@permission_classes([AllowAny])
@throttle_classes([CheckoutMutationScopedThrottle])
def payme_init_checkout(request):
    """
    Create Payme hosted session for an existing pending_payment order.
    Auth: logged-in owner OR guest_email matching order.
    """
    blocked = shabbat_forbidden_response()
    if blocked is not None:
        return blocked

    if not PayMeSettings.from_django().is_configured:
        return Response(
            {'error': 'Payme is not configured (set PAYME_SELLER_ID).'},
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )

    order_id = request.data.get('order_id')
    try:
        oid = int(order_id)
    except (TypeError, ValueError):
        return Response({'error': 'order_id required'}, status=status.HTTP_400_BAD_REQUEST)

    order = Order.objects.select_related('user').filter(pk=oid, status='pending_payment').first()
    if not order:
        return Response({'error': 'Order not found or not awaiting payment.'}, status=status.HTTP_404_NOT_FOUND)

    if order.user_id:
        if not request.user.is_authenticated or request.user.id != order.user_id:
            return Response({'error': 'Forbidden.'}, status=status.HTTP_403_FORBIDDEN)
    else:
        body_email = (request.data.get('guest_email') or '').strip().lower()
        order_email = (order.guest_email or '').strip().lower()
        if not body_email or body_email != order_email:
            return Response({'error': 'guest_email must match this order.'}, status=status.HTTP_403_FORBIDDEN)
        # Email alone is not a secret: also require the guest_order_token / payment_confirm_token
        # issued in the checkout response (same proof cancel_pending_payment uses).
        from .views import _guest_proves_pending_order_ownership

        if not _guest_proves_pending_order_ownership(request, order):
            return Response({'error': 'guest_email must match this order.'}, status=status.HTTP_403_FORBIDDEN)

    # Server-authoritative window: set once at checkout, never extended by re-init.
    from .views import ensure_order_payment_deadline, payment_deadline_payload

    deadline = ensure_order_payment_deadline(order)
    if timezone.now() >= deadline:
        return Response(
            {
                'error': 'חלון התשלום להזמנה הסתיים. יש להתחיל את הרכישה מחדש.',
                'code': 'payment_deadline_passed',
                **payment_deadline_payload(order),
            },
            status=status.HTTP_409_CONFLICT,
        )

    # Re-init guard: if an earlier sale of this order is already paid, finish THAT instead
    # of opening a second sale (lookup errors fall through; earlier ids stay bound).
    if order_payme_sale_ids(order):
        from .payments import reconcile_pending_payme_order_via_api

        try:
            order = reconcile_pending_payme_order_via_api(order) or order
        except Exception:
            logger.exception('PayMe init: pre-init reconcile failed order_id=%s', oid)
        if order.status != 'pending_payment':
            return Response(
                {
                    'order_id': order.id,
                    'order_status': order.status,
                    'already_paid': order.status in ('paid', 'completed'),
                    **payment_deadline_payload(order),
                },
                status=status.HTTP_200_OK,
            )

    buyer_email = ''
    if order.user_id and order.user:
        buyer_email = (order.user.email or '').strip()
    if not buyer_email:
        buyer_email = (order.guest_email or '').strip()
    if not buyer_email:
        return Response({'error': 'No buyer email on order.'}, status=status.HTTP_400_BAD_REQUEST)

    # Allow checkout to supply / refresh identity (dashboard negotiation path often needs this).
    body_first = (request.data.get('buyer_first_name') or request.data.get('first_name') or '').strip()
    body_last = (request.data.get('buyer_last_name') or request.data.get('last_name') or '').strip()
    body_name = (
        (request.data.get('buyer_full_name') or request.data.get('buyer_name') or '')
        .strip()
    )
    if not body_name and (body_first or body_last):
        body_name = f'{body_first} {body_last}'.strip()
    body_phone = (
        (request.data.get('buyer_phone_number') or request.data.get('buyer_phone') or '')
        .strip()
    )
    if order.user_id and (body_name or body_first or body_last or body_phone):
        user = order.user
        fields = []
        if body_first or body_last:
            if body_first:
                user.first_name = body_first[:150]
                fields.append('first_name')
            if body_last:
                user.last_name = body_last[:150]
                fields.append('last_name')
        elif body_name:
            parts = body_name.split(None, 1)
            user.first_name = parts[0][:150]
            user.last_name = (parts[1] if len(parts) > 1 else '')[:150]
            fields.extend(['first_name', 'last_name'])
        if body_phone:
            user.phone_number = body_phone
            fields.append('phone_number')
        if fields:
            user.save(update_fields=list(dict.fromkeys(fields)))
            order.user = user

    buyer_details = resolve_buyer_details_for_order(order)
    if body_first or body_last:
        buyer_details['buyer_first_name'] = body_first or buyer_details.get('buyer_first_name', '')
        buyer_details['buyer_last_name'] = body_last or buyer_details.get('buyer_last_name', '')
        composed = f"{buyer_details['buyer_first_name']} {buyer_details['buyer_last_name']}".strip()
        if composed:
            buyer_details['buyer_name'] = composed
            buyer_details['buyer_full_name'] = composed
    elif body_name:
        buyer_details['buyer_name'] = body_name
        buyer_details['buyer_full_name'] = body_name
        from services.payme_service import split_buyer_name

        bf, bl = split_buyer_name(body_name)
        buyer_details['buyer_first_name'] = bf
        buyer_details['buyer_last_name'] = bl
    if body_phone:
        phone_norm = normalize_payme_buyer_phone(body_phone)
        buyer_details['buyer_phone'] = phone_norm
        buyer_details['buyer_phone_number'] = phone_norm

    if not buyer_details.get('buyer_name'):
        fallback = fallback_buyer_name_from_email(buyer_email)
        if fallback:
            buyer_details['buyer_name'] = fallback
            buyer_details['buyer_full_name'] = fallback
            buyer_details['buyer_first_name'] = buyer_details.get('buyer_first_name') or fallback
    if not buyer_details.get('buyer_phone'):
        return Response(
            {
                'error': 'Buyer phone is required for PayMe checkout. Complete guest details or update your profile.',
                'code': 'missing_buyer_phone',
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    success_url = (request.data.get('success_url') or '').strip()
    failure_url = (request.data.get('failure_url') or '').strip()
    if not success_url or not failure_url:
        return Response({'error': 'success_url and failure_url required'}, status=status.HTTP_400_BAD_REQUEST)

    # Only same-origin (frontend) redirect targets; anything else falls back to defaults.
    # The payment service substitutes the default /checkout/success and /checkout/failure
    # pages when a URL is empty, so a rejected URL never reaches PayMe.
    raw_urls = (success_url, failure_url)
    success_url = _allowed_return_url(success_url)
    failure_url = _allowed_return_url(failure_url)
    if not success_url or not failure_url:
        rejected = [u for u, ok in zip(raw_urls, (success_url, failure_url)) if not ok]
        logger.warning(
            'PayMe init: rejected return URL host(s) for order_id=%s: %s',
            order.id,
            ', '.join(sorted({(_return_url_host(u) or '?') for u in rejected})),
        )

    try:
        result = generate_payme_sale_for_order(
            order,
            buyer_email=buyer_email,
            success_url=success_url,
            failure_url=failure_url,
            buyer_name=buyer_details.get('buyer_full_name') or buyer_details.get('buyer_name'),
            buyer_phone=buyer_details.get('buyer_phone_number') or buyer_details.get('buyer_phone'),
            buyer_first_name=buyer_details.get('buyer_first_name'),
            buyer_last_name=buyer_details.get('buyer_last_name'),
        )
    except PayMeError as exc:
        log_payme(
            'init_payme_error',
            order_id=oid,
            response={'error': str(exc), 'http': exc.http_status},
        )
        # Never expose PayMe upstream payloads or exception text to clients in production.
        if settings.DEBUG:
            return Response(
                {
                    'error': str(exc),
                    'payme_http_status': exc.http_status,
                    'payme_response': exc.payload,
                },
                status=status.HTTP_502_BAD_GATEWAY,
            )
        return Response(
            {
                'error': 'Payment provider is temporarily unavailable. Please try again later.',
            },
            status=status.HTTP_502_BAD_GATEWAY,
        )

    # Store the PayMe SALE id (what get-sales filters on); transaction_id only as a fallback.
    p_tid = (str(result.get('payme_sale_id') or '').strip()) or str(result.get('transaction_id') or '').strip()
    payme_sale_url = result['payme_sale_url']

    if not p_tid:
        log_payme('init_missing_transaction_id', order_id=oid, response=result.get('raw'))
        if settings.DEBUG:
            return Response(
                {'error': 'Payme did not return a transaction ID', 'payme_response': result.get('raw')},
                status=status.HTTP_502_BAD_GATEWAY,
            )
        return Response(
            {'error': 'Payment provider did not start checkout. Please try again later.'},
            status=status.HTTP_502_BAD_GATEWAY,
        )

    # Re-init creates a NEW sale; keep the old one on this order so paying the first
    # PayMe tab still matches (exact id, this order only) instead of being dropped.
    # Merge against the locked row so a concurrent init cannot lose a sale id.
    try:
        with transaction.atomic():
            locked = Order.objects.select_for_update().get(pk=order.pk)
            previous_ids = list(locked.payme_previous_sale_ids or [])
            old_sale = (locked.payme_transaction_id or '').strip()
            if old_sale and old_sale != p_tid and old_sale not in previous_ids:
                previous_ids.append(old_sale)
            locked.payme_transaction_id = p_tid
            locked.payme_previous_sale_ids = previous_ids or None
            locked.payme_status = 'initialized'
            locked.save(
                update_fields=[
                    'payme_transaction_id',
                    'payme_previous_sale_ids',
                    'payme_status',
                    'updated_at',
                ]
            )
        order.payme_transaction_id = locked.payme_transaction_id
        order.payme_previous_sale_ids = locked.payme_previous_sale_ids
        order.payme_status = locked.payme_status
    except IntegrityError:
        # The sale id is already bound to a different order (unique constraint): never share it.
        log_payme('init_duplicate_transaction_id', order_id=oid, response={'transaction_id': p_tid})
        logger.error('PayMe init returned a sale id already bound to another order order_id=%s', oid)
        return Response(
            {'error': 'Payment provider did not start checkout. Please try again later.'},
            status=status.HTTP_502_BAD_GATEWAY,
        )

    log_payme_dev(
        'init_checkout_ready',
        order_id=oid,
        transaction_id=p_tid,
        redirect_host=(payme_sale_url or '').split('/')[2] if payme_sale_url else None,
        sandbox=PayMeSettings.from_django().api_url,
    )

    body = {
        'order_id': order.id,
        'redirect_url': payme_sale_url,
        'payme_sale_url': payme_sale_url,
        'payme_transaction_id': p_tid,
        **payment_deadline_payload(order),
    }
    if settings.DEBUG:
        body['payme_raw'] = result.get('raw')
    return Response(body, status=status.HTTP_200_OK)
