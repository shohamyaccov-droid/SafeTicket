"""
Signals for ticket alerts.

Marketplace offer/order emails are not sent via signals: see users.notifications
(dispatch from OfferViewSet and confirm_order_payment) to control timing vs DB transactions.
"""
import logging
from functools import partial

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Q
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.utils import timezone

from .models import Event, Order, Ticket, TicketAlert
from .payout_ledger import ensure_seller_payout_for_order
from .ticket_alert_matching import (
    listing_available_quantity,
    matching_alerts_filter,
    prioritize_alerts,
)

logger = logging.getLogger(__name__)


def _send_alert_email(alert_id: int, event) -> None:
    """Send one waitlist email; mark the alert notified only after a successful send."""
    alert = TicketAlert.objects.filter(pk=alert_id, notified=False).first()
    if alert is None or not (alert.email or '').strip():
        return
    base = (getattr(settings, 'FRONTEND_ORIGIN', '') or '').strip().rstrip('/')
    slug = (getattr(event, 'slug', '') or '').strip()
    event_url = f'{base}/event/{slug}' if slug else base
    local_date = timezone.localtime(event.date) if timezone.is_aware(event.date) else event.date
    date_text = local_date.strftime('%d/%m/%Y %H:%M')
    subject = f'כרטיסים זמינים ל-{event.name} ב-TradeTix'
    body = (
        'שלום,\n\n'
        f'נפתחו כרטיסים למכירה לאירוע שביקשת להתעדכן עליו: {event.name}.\n'
        f'תאריך: {date_text}\n\n'
        f'לצפייה ברכישה: {event_url}\n\n'
        'הכרטיסים נמכרים מהר, מומלץ להזדרז.\n'
        'צוות TradeTix'
    )
    try:
        sent = send_mail(
            subject,
            body,
            getattr(settings, 'DEFAULT_FROM_EMAIL', None),
            [alert.email],
            fail_silently=False,
        )
    except Exception:
        logger.exception('ticket alert email failed alert_id=%s', alert_id)
        return
    if not sent:
        logger.error('ticket alert email not sent alert_id=%s', alert_id)
        return
    TicketAlert.objects.filter(pk=alert_id, notified=False).update(
        notified=True, notified_at=timezone.now()
    )


def _notify_matching_alerts(alerts_qs, available: int, scope_label: str, event=None):
    """Email matching waitlist entries after commit, specific quantities first."""
    matching = alerts_qs.filter(matching_alerts_filter(available))
    for alert in prioritize_alerts(matching):
        logger.info(
            'ticket alert match alert_id=%s scope=%s desired=%r available=%s',
            alert.pk, scope_label, alert.desired_quantity, available,
        )
        if event is None:
            continue
        transaction.on_commit(partial(_send_alert_email, alert.pk, event))


@receiver(post_save, sender=Ticket)
def notify_ticket_alerts(sender, instance, created, **kwargs):
    """
    When a new ticket is created for an event, notify event-level and artist-level
    subscribers whose desired_quantity fits the listing size (null/0 = any).
    """
    try:
        if created and instance.status == 'active' and instance.event:
            event = instance.event
            available = listing_available_quantity(instance)
            _notify_matching_alerts(
                TicketAlert.objects.filter(
                    Q(event=event) | Q(watched_events=event),
                    notified=False,
                ).distinct(),
                available,
                f'event {event.pk}',
                event,
            )

            if event.artist_id:
                _notify_matching_alerts(
                    TicketAlert.objects.filter(
                        artist_id=event.artist_id,
                        event__isnull=True,
                        notified=False,
                    ),
                    available,
                    f'artist {event.artist_id}',
                    event,
                )
    except Exception:
        logger.exception('notify_ticket_alerts: suppressed error (ticket save must not fail)')

@receiver(post_save, sender=Order)
def create_seller_payout_ledger_on_paid_order(sender, instance, **kwargs):
    """When an order is paid, ensure a Payout ledger row exists for admin manual settlement."""
    if instance.status not in ('paid', 'completed'):
        return
    try:
        ensure_seller_payout_for_order(instance)
    except Exception:
        logger.exception(
            'create_seller_payout_ledger_on_paid_order: suppressed error order_id=%s',
            instance.pk,
        )


@receiver(post_save, sender=Event)
def notify_indexnow_on_event_save(sender, instance, **kwargs):
    """Ping IndexNow after an event is saved. Never blocks the save."""
    update_fields = kwargs.get('update_fields')
    if update_fields is not None and set(update_fields) <= {'view_count', 'updated_at'}:
        return
    try:
        from users.indexnow import event_indexnow_urls, notify_indexnow

        urls = event_indexnow_urls(instance)

        def _ping():
            notify_indexnow(urls)

        transaction.on_commit(_ping)
    except Exception:
        logger.exception('notify_indexnow_on_event_save: suppressed error event_id=%s', instance.pk)



