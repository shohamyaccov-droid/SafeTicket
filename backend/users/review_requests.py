"""Idempotent post-event review emails. Never raises into the cron runner."""

import logging
from datetime import timedelta

from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from users.models import Order
from users.utils.emails import buyer_deliverable_email, send_review_request_email

logger = logging.getLogger(__name__)

PAID_STATUSES = ('paid', 'completed')
BLOCKED_EVENT_STATUSES = ('בוטל', 'נדחה')


def _event_ended_at(order):
    event = getattr(getattr(order, 'ticket', None), 'event', None)
    if event is None:
        return None
    return getattr(event, 'ends_at', None) or getattr(event, 'date', None)


def _blocked(order) -> bool:
    if order.status not in PAID_STATUSES:
        return True
    event = getattr(getattr(order, 'ticket', None), 'event', None)
    if event is None or getattr(event, 'status', '') in BLOCKED_EVENT_STATUSES:
        return True
    try:
        payout = order.seller_payout
    except Exception:
        payout = None
    if payout is not None and getattr(payout, 'status', '') == 'cancelled':
        return True
    payme = (getattr(order, 'payme_status', None) or '').lower()
    if 'refund' in payme or 'cancel' in payme:
        return True
    return False


def _seller_email(order) -> str:
    if getattr(order, 'payout_status', '') != 'paid':
        return ''
    seller = getattr(getattr(order, 'ticket', None), 'seller', None)
    email = (getattr(seller, 'email', None) or '').strip()
    if email and '@' in email:
        return email
    return ''


def eligible_review_orders(now=None):
    now = now or timezone.now()
    window_start = now - timedelta(days=14)
    window_end = now - timedelta(hours=48)
    orders = (
        Order.objects.filter(status__in=PAID_STATUSES)
        .filter(Q(review_request_sent_at__isnull=True) | Q(seller_review_request_sent_at__isnull=True))
        .select_related('user', 'ticket', 'ticket__event', 'ticket__seller', 'seller_payout')
        .order_by('id')
    )
    chosen = []
    for order in orders.iterator():
        if _blocked(order):
            continue
        ended = _event_ended_at(order)
        if ended is None or ended < window_start or ended > window_end:
            continue
        chosen.append(order)
    return chosen


def send_due_review_requests(*, dry_run: bool = False, now=None) -> dict:
    now = now or timezone.now()
    summary = {'buyers': 0, 'sellers': 0, 'skipped': 0}
    for order in eligible_review_orders(now):
        event = order.ticket.event
        event_name = (event.name or order.event_name or 'האירוע').strip()
        buyer_email = '' if order.review_request_sent_at else buyer_deliverable_email(order)
        seller_email = '' if order.seller_review_request_sent_at else _seller_email(order)
        if seller_email and seller_email.lower() == (buyer_email or '').lower():
            seller_email = ''
        if not buyer_email and not seller_email:
            summary['skipped'] += 1
            continue
        buyer_name = ''
        if order.user_id:
            buyer_name = (getattr(order.user, 'first_name', '') or '').strip()
        buyer_name = buyer_name or (order.guest_first_name or '').strip() or 'היי'
        seller = getattr(order.ticket, 'seller', None)
        seller_name = (getattr(seller, 'first_name', '') or '').strip() or 'היי'
        if dry_run:
            if buyer_email:
                summary['buyers'] += 1
            if seller_email:
                summary['sellers'] += 1
            continue
        if buyer_email:
            claimed = Order.objects.filter(pk=order.pk, review_request_sent_at__isnull=True).update(
                review_request_sent_at=now,
            )
            if claimed:
                sent = send_review_request_email(buyer_email, buyer_name, event_name)
                if sent:
                    summary['buyers'] += 1
                else:
                    Order.objects.filter(pk=order.pk, review_request_sent_at=now).update(review_request_sent_at=None)
        if seller_email:
            claimed = Order.objects.filter(pk=order.pk, seller_review_request_sent_at__isnull=True).update(
                seller_review_request_sent_at=now,
            )
            if claimed:
                sent = send_review_request_email(seller_email, seller_name, event_name)
                if sent:
                    summary['sellers'] += 1
                else:
                    Order.objects.filter(pk=order.pk, seller_review_request_sent_at=now).update(
                        seller_review_request_sent_at=None,
                    )
    return summary
