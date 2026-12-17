"""Idempotent buyer event-day reminder emails. Never raises into the cron runner."""

import logging
from datetime import timedelta

from django.utils import timezone

from users.models import Order
from users.utils.emails import buyer_deliverable_email, send_buyer_event_reminder_email

logger = logging.getLogger(__name__)

PAID_STATUSES = ('paid', 'completed')
BLOCKED_EVENT_STATUSES = ('בוטל', 'נדחה')
DEFAULT_WINDOW_HOURS = 24


def eligible_reminder_orders(*, now=None, window_hours: float = DEFAULT_WINDOW_HOURS):
    """Paid orders whose event starts within the next ``window_hours`` and got no reminder yet."""
    now = now or timezone.now()
    window_end = now + timedelta(hours=window_hours)
    return list(
        Order.objects.filter(
            status__in=PAID_STATUSES,
            buyer_reminder_sent_at__isnull=True,
            ticket__event__date__gt=now,
            ticket__event__date__lte=window_end,
        )
        .exclude(ticket__event__status__in=BLOCKED_EVENT_STATUSES)
        .select_related('user', 'ticket', 'ticket__event')
        .order_by('id')
    )


def send_due_buyer_event_reminders(*, dry_run: bool = False, now=None, window_hours: float = DEFAULT_WINDOW_HOURS):
    now = now or timezone.now()
    summary = {'sent': 0, 'failed': 0, 'skipped': 0, 'recipients': []}
    for order in eligible_reminder_orders(now=now, window_hours=window_hours):
        try:
            recipient = buyer_deliverable_email(order)
        except Exception:
            logger.exception('buyer reminder: recipient lookup failed order_id=%s', order.pk)
            recipient = ''
        if not recipient:
            summary['skipped'] += 1
            continue
        if dry_run:
            summary['sent'] += 1
            summary['recipients'].append((order.pk, recipient))
            continue
        # Claim first so overlapping cron runs can't double-send; release the claim on failure.
        claimed = Order.objects.filter(pk=order.pk, buyer_reminder_sent_at__isnull=True).update(
            buyer_reminder_sent_at=now,
        )
        if not claimed:
            summary['skipped'] += 1
            continue
        if send_buyer_event_reminder_email(order, recipient):
            summary['sent'] += 1
            summary['recipients'].append((order.pk, recipient))
        else:
            Order.objects.filter(pk=order.pk, buyer_reminder_sent_at=now).update(buyer_reminder_sent_at=None)
            summary['failed'] += 1
    return summary
