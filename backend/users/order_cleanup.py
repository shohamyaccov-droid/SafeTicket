from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from users.models import Order, Ticket

logger = logging.getLogger(__name__)

# Short cart hold (browse → reserve). Pending PayMe handoff uses a wider grace window.
DEFAULT_PENDING_PAYMENT_GRACE_MINUTES = 60

PAYME_COMPLETED_STATUS_TOKENS = (
    'success',
    'succeeded',
    'completed',
    'paid',
    'captured',
    'approved',
    'authorized',
    'authorised',
    'pre_auth',
    'preauth',
    'admin_force_paid',
)

# Explicit failure tokens from PayMe webhook / status fields — only then may we cancel a sale-id order.
PAYME_FAILED_STATUS_TOKENS = (
    'fail',
    'failure',
    'failed',
    'declined',
    'error',
    'reject',
    'rejected',
    'void',
    'cancelled',
    'canceled',
)


@dataclass(frozen=True)
class AbandonedOrderCleanupResult:
    inspected: int
    cancelled: int
    restored_quantity: int
    released_tickets: int
    skipped_payme_completed: int
    skipped_payme_sale_pending: int = 0


def _has_status_token(status: str, tokens: tuple[str, ...]) -> bool:
    """Whole-token match: 'unauthorized' must not match 'authorized', 'incomplete' not 'completed'."""
    return any(re.search(rf'(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])', status) for token in tokens)


def payme_status_looks_completed(raw_status: str | None) -> bool:
    status = (raw_status or '').strip().lower().replace('-', '_')
    if not status or payme_status_looks_failed(status):
        return False
    return _has_status_token(status, PAYME_COMPLETED_STATUS_TOKENS)


def payme_status_looks_failed(raw_status: str | None) -> bool:
    status = (raw_status or '').strip().lower().replace('-', '_')
    if not status:
        return False
    # Whole-segment match avoids 'authorized' containing nothing from fail list;
    # 'cancel' would false-positive inside unrelated strings — use explicit tokens.
    return _has_status_token(status, PAYME_FAILED_STATUS_TOKENS)


def payme_sale_explicitly_failed(order: Order) -> bool:
    """
    True only with positive evidence the PayMe sale failed.

    Primary signal: payme_status from webhook (failed/declined/…).
    Optional: settings.PAYME_CONFIRM_FAILURE_VIA_API + users.payments.query_payme_sale_failed.
    Never treat missing/initialized status as failure — that is the Apple Pay delay case.
    """
    if payme_status_looks_failed(order.payme_status):
        return True

    if not getattr(settings, 'PAYME_CONFIRM_FAILURE_VIA_API', False):
        return False

    try:
        from users import payments as payme_payments

        query_fn = getattr(payme_payments, 'query_payme_sale_failed', None)
        if not callable(query_fn):
            return False
        return bool(query_fn(order))
    except Exception:
        logger.exception(
            'PayMe failure confirmation failed for order %s; refusing abandoned cancel',
            getattr(order, 'pk', None),
        )
        return False


def _restore_held_ticket(order: Order) -> int:
    """Restore quantity held by a pending_payment order on a single ticket row."""
    if not order.held_ticket_id or not order.held_quantity:
        return 0

    ticket = Ticket.objects.select_for_update().filter(pk=order.held_ticket_id).first()
    if not ticket:
        return 0

    restored = int(order.held_quantity)
    ticket.available_quantity = (ticket.available_quantity or 0) + restored
    if (ticket.available_quantity or 0) > 0:
        ticket.status = 'active'
    ticket.reserved_at = None
    ticket.locked_until = None
    ticket.reserved_by = None
    ticket.reservation_email = None
    ticket.save(
        update_fields=[
            'available_quantity',
            'status',
            'reserved_at',
            'locked_until',
            'reserved_by',
            'reservation_email',
            'updated_at',
        ]
    )
    return restored


def _release_reserved_ticket_ids(ticket_ids) -> int:
    released = 0
    normalized_ids = []
    for tid in ticket_ids or []:
        try:
            normalized_ids.append(int(tid))
        except (TypeError, ValueError):
            continue

    for ticket in Ticket.objects.select_for_update().filter(pk__in=sorted(set(normalized_ids))):
        if ticket.status != 'reserved':
            continue
        ticket.status = 'active'
        ticket.reserved_at = None
        ticket.locked_until = None
        ticket.reserved_by = None
        ticket.reservation_email = None
        ticket.save(
            update_fields=[
                'status',
                'reserved_at',
                'locked_until',
                'reserved_by',
                'reservation_email',
                'updated_at',
            ]
        )
        released += 1
    return released


def ticket_ids_for_pending_order(order: Order) -> list[int]:
    ids = []
    seen = set()
    for raw in list(getattr(order, 'ticket_ids', None) or []):
        try:
            tid = int(raw)
        except (TypeError, ValueError):
            continue
        if tid not in seen:
            seen.add(tid)
            ids.append(tid)
    extra = getattr(order, 'ticket_id', None)
    if extra:
        tid = int(extra)
        if tid not in seen:
            ids.append(tid)
    return ids


def release_pending_payment_inventory(order: Order) -> tuple[int, int]:
    """Restore held quantity and flip reserved rows back to active. Caller holds the row lock."""
    restored = _restore_held_ticket(order)
    released = _release_reserved_ticket_ids(ticket_ids_for_pending_order(order))
    return restored, released


def mark_pending_payment_cancelled(order: Order, *, clear_confirm_token: bool = True) -> None:
    """Mark a locked pending_payment order cancelled and drop the PayMe confirm token."""
    order.status = 'cancelled'
    update_fields = ['status', 'held_ticket', 'held_quantity', 'updated_at']
    if clear_confirm_token:
        order.payment_confirm_token = None
        update_fields.append('payment_confirm_token')
    order.held_ticket = None
    order.held_quantity = 0
    order.save(update_fields=update_fields)
    from users.coupons import release_coupon_redemption

    release_coupon_redemption(order)


# Network lookups per cleanup run (cleanup is called lazily from request paths).
MAX_PAYME_LOOKUPS_PER_RUN = 10
# Separate budget for stuck-paid reconciles so permanently stuck orders cannot starve
# ordinary expired holds of their lookups.
MAX_STUCK_PAID_RECONCILES_PER_RUN = 3


def _payme_sale_payment_state(order: Order) -> str:
    """
    Exact-match PayMe lookup of EVERY sale id bound to the order (current + earlier re-init ids).

    Returns 'paid' if any is confirmed success, else 'authorized' if any is an
    authorized-only hold, else 'unknown' if any lookup errored, else 'unpaid'
    (every id missing / pending / failed). Only 'unpaid' may be cancelled.
    """
    from users.payments import order_payme_sale_ids

    sale_ids = order_payme_sale_ids(order)
    if not sale_ids:
        return 'unpaid'
    try:
        from services.payme_service import confirm_payme_sale_status
    except Exception:
        return 'unknown'
    states: list[str] = []
    for sale_id in sale_ids:
        try:
            confirmed = confirm_payme_sale_status(payme_sale_id=sale_id, order_id=order.pk)
        except Exception:
            logger.exception('PayMe expiry lookup crashed order_id=%s; leaving pending', order.pk)
            states.append('unknown')
            continue
        if not isinstance(confirmed, dict) or not confirmed.get('ok'):
            logger.warning('PayMe expiry lookup unavailable order_id=%s; leaving pending', order.pk)
            states.append('unknown')
        elif not confirmed.get('found'):
            states.append('unpaid')
        elif confirmed.get('status') == 'success':
            states.append('paid')
        elif confirmed.get('status') == 'authorized':
            states.append('authorized')
        else:
            states.append('unpaid')
    for state in ('paid', 'authorized', 'unknown'):
        if state in states:
            return state
    return 'unpaid'


def cancel_abandoned_pending_payment_orders(
    *,
    older_than_minutes: int | None = None,
    dry_run: bool = False,
) -> AbandonedOrderCleanupResult:
    """
    Cancel pending_payment orders whose payment window has closed and release inventory.

    - Orders with ``payment_deadline`` are cancelled once the deadline has passed.
      Legacy orders without a deadline use the ``older_than_minutes`` grace window.
    - An order with a stored PayMe sale id is cancelled ONLY after an exact-match
      PayMe lookup confirms the sale is not paid. If the lookup errors (or the sale is
      paid / merely authorized) the order stays pending and is retried on a later run.
    - A late success for a cancelled order is handled by the webhook (finalize or
      needs_refund), never by extending the hold.
    """
    if older_than_minutes is None:
        older_than_minutes = int(
            getattr(settings, 'PAYME_PENDING_PAYMENT_GRACE_MINUTES', DEFAULT_PENDING_PAYMENT_GRACE_MINUTES)
        )
    if older_than_minutes < 1:
        older_than_minutes = DEFAULT_PENDING_PAYMENT_GRACE_MINUTES

    now = timezone.now()
    cutoff = now - timedelta(minutes=older_than_minutes)
    candidate_ids = list(
        Order.objects.filter(
            Q(payment_deadline__lt=now) | Q(payment_deadline__isnull=True, created_at__lt=cutoff),
            status='pending_payment',
        )
        .order_by('id')
        .values_list('id', flat=True)
    )

    inspected = len(candidate_ids)
    cancelled = 0
    restored_quantity = 0
    released_tickets = 0
    skipped_payme_completed = 0
    skipped_payme_sale_pending = 0
    lookups = 0
    stuck_reconciles = 0

    for order_id in candidate_ids:
        # PayMe lookup happens OUTSIDE the row-locking transaction (network latency).
        snapshot = Order.objects.filter(pk=order_id, status='pending_payment').first()
        if not snapshot:
            continue

        if payme_status_looks_completed(snapshot.payme_status):
            # Stored status says PayMe completed, yet the order never became paid (a
            # finalize step failed after the status was saved). NEVER cancel it: try to
            # finish it through the single idempotent reconcile path (exact-match PayMe
            # lookup of this order's own sale ids), within the per-run lookup cap.
            skipped_payme_completed += 1
            from users.payments import order_payme_sale_ids, reconcile_pending_payme_order_via_api

            has_sale_id = bool(order_payme_sale_ids(snapshot))
            if has_sale_id and stuck_reconciles < MAX_STUCK_PAID_RECONCILES_PER_RUN and not dry_run:
                stuck_reconciles += 1
                try:

                    reconcile_pending_payme_order_via_api(snapshot)
                except Exception:
                    logger.exception('stuck-paid reconcile failed order_id=%s', snapshot.id)
            logger.warning(
                'Order %s is pending_payment with PayMe status %r (sale id %s): '
                'not cancelling; needs reconcile/admin review',
                snapshot.id,
                snapshot.payme_status,
                'present' if has_sale_id else 'MISSING',
            )
            continue

        if (snapshot.payme_transaction_id or '').strip():
            if lookups >= MAX_PAYME_LOOKUPS_PER_RUN:
                skipped_payme_sale_pending += 1
                continue
            lookups += 1
            state = _payme_sale_payment_state(snapshot)
            if state in ('paid', 'authorized'):
                # PayMe has the money (or a hold) but the webhook may have been lost/lagged:
                # finalize it (or flag needs_refund) instead of stranding a paid buyer.
                try:
                    from users.payments import reconcile_pending_payme_order_via_api

                    reconcile_pending_payme_order_via_api(snapshot)
                except Exception:
                    logger.exception('expiry reconcile failed order_id=%s', snapshot.id)
            if state != 'unpaid':
                skipped_payme_sale_pending += 1
                logger.warning(
                    'Skipping abandoned cleanup for order %s: PayMe sale state=%s (status=%r)',
                    snapshot.id,
                    state,
                    snapshot.payme_status,
                )
                continue

        with transaction.atomic():
            order = Order.objects.select_for_update().filter(pk=order_id, status='pending_payment').first()
            if not order:
                continue
            if order.payme_transaction_id != snapshot.payme_transaction_id:
                # Re-initialised (new sale) while we were looking up: re-evaluate next run.
                skipped_payme_sale_pending += 1
                continue
            if payme_status_looks_completed(order.payme_status):
                # A webhook stored a completed status while we were looking up.
                skipped_payme_completed += 1
                continue

            if dry_run:
                cancelled += 1
                restored_quantity += int(order.held_quantity or 0)
                released_tickets += len(order.ticket_ids or [])
                continue

            restored, released = release_pending_payment_inventory(order)
            restored_quantity += restored
            released_tickets += released
            mark_pending_payment_cancelled(order)
            cancelled += 1
            logger.info('Cancelled abandoned pending_payment order %s and released held inventory', order.id)

    return AbandonedOrderCleanupResult(
        inspected=inspected,
        cancelled=cancelled,
        restored_quantity=restored_quantity,
        released_tickets=released_tickets,
        skipped_payme_completed=skipped_payme_completed,
        skipped_payme_sale_pending=skipped_payme_sale_pending,
    )
