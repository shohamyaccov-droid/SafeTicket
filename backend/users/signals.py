"""
Signals for ticket alerts.

Marketplace offer/order emails are not sent via signals: see users.notifications
(dispatch from OfferViewSet and confirm_order_payment) to control timing vs DB transactions.
"""
import logging
import re
from functools import partial

from django.conf import settings
from django.core import signing
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Q
from django.db.models.signals import post_save, pre_save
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


ALERT_UNSUB_SALT = 'ticket-alert-unsub'
ALERT_BATCH_CAP = 200
ALERT_SUBJECT_EVENT_MAX = 80
ALERT_QUERY_MIN_LENGTH = 3


def make_alert_unsubscribe_token(alert_id: int) -> str:
    return signing.dumps({'a': int(alert_id)}, salt=ALERT_UNSUB_SALT)


def read_alert_unsubscribe_token(token: str):
    """Return the alert id for a valid token, else None."""
    try:
        data = signing.loads(token, salt=ALERT_UNSUB_SALT)
        return int(data['a'])
    except (signing.BadSignature, KeyError, TypeError, ValueError):
        return None


def _send_alert_email(alert_id: int, event, new_event: bool = False) -> None:
    """Claim the alert atomically, then send one waitlist email; revert the claim on failure."""
    claimed = TicketAlert.objects.filter(pk=alert_id, notified=False).update(
        notified=True, notified_at=timezone.now()
    )
    if claimed != 1:
        return
    alert = TicketAlert.objects.filter(pk=alert_id).first()
    if alert is None or not (alert.email or '').strip():
        TicketAlert.objects.filter(pk=alert_id).update(notified=False, notified_at=None)
        return
    base = (getattr(settings, 'FRONTEND_ORIGIN', '') or '').strip().rstrip('/')
    slug = (getattr(event, 'slug', '') or '').strip()
    event_url = f'{base}/event/{slug}' if slug else base
    api_base = (getattr(settings, 'PUBLIC_API_ORIGIN', '') or base).strip().rstrip('/')
    unsub_url = f'{api_base}/api/users/alerts/unsubscribe/{make_alert_unsubscribe_token(alert_id)}/'
    local_date = timezone.localtime(event.date) if timezone.is_aware(event.date) else event.date
    date_text = local_date.strftime('%d/%m/%Y %H:%M')
    safe_name = ' '.join(str(event.name or '').split())[:ALERT_SUBJECT_EVENT_MAX]
    if new_event:
        subject = f'נוסף אירוע חדש ב-TradeTix: {safe_name}'
        # Never echo the user-supplied query: it is attacker-controlled free text.
        intro = f'עלה אירוע חדש שמתאים לחיפוש שלכם: {safe_name}\n{event_url}\n'
    else:
        subject = f'כרטיסים זמינים ל-{safe_name} ב-TradeTix'
        intro = f'נפתחו כרטיסים למכירה לאירוע שביקשת להתעדכן עליו: {safe_name}.\n'
    body = (
        'שלום,\n\n'
        + intro +
        f'תאריך: {date_text}\n\n'
        f'לצפייה ברכישה: {event_url}\n\n'
        'הכרטיסים נמכרים מהר, מומלץ להזדרז.\n'
        'צוות TradeTix\n\n'
        f'לא רוצים לקבל עדכונים על האירוע הזה? להסרה: {unsub_url}'
    )
    try:
        sent = send_mail(
            subject,
            body,
            getattr(settings, 'DEFAULT_FROM_EMAIL', None),
            [alert.email],
            fail_silently=False,
        )
    except Exception as exc:
        # Do not log traceback/message: SMTP errors can contain recipient addresses.
        logger.error(
            'ticket alert email failed alert_id=%s error=%s', alert_id, type(exc).__name__
        )
        TicketAlert.objects.filter(pk=alert_id).update(notified=False, notified_at=None)
        return
    if not sent:
        logger.error('ticket alert email not sent alert_id=%s', alert_id)
        TicketAlert.objects.filter(pk=alert_id).update(notified=False, notified_at=None)


def _collect_matching_alert_ids(alerts_qs, available: int, scope_label: str, seen: set) -> list:
    """Matching alert ids (specific quantities first), skipping ids already in ``seen``."""
    matching = alerts_qs.filter(matching_alerts_filter(available))
    ids = []
    for alert in prioritize_alerts(matching):
        if alert.pk in seen:
            continue
        seen.add(alert.pk)
        logger.info(
            'ticket alert match alert_id=%s scope=%s desired=%r available=%s',
            alert.pk, scope_label, alert.desired_quantity, available,
        )
        ids.append(alert.pk)
    return ids


def notify_alerts_for_ticket(ticket) -> None:
    """Queue (on commit) waitlist emails for an active ticket. Never raises."""
    try:
        if ticket.status != 'active' or not ticket.event:
            return
        event = ticket.event
        available = listing_available_quantity(ticket)
        seen: set = set()
        ids = _collect_matching_alert_ids(
            TicketAlert.objects.filter(
                Q(event=event) | Q(watched_events=event),
                notified=False,
            ).distinct(),
            available,
            f'event {event.pk}',
            seen,
        )
        if event.artist_id:
            ids += _collect_matching_alert_ids(
                TicketAlert.objects.filter(
                    artist_id=event.artist_id,
                    event__isnull=True,
                    notified=False,
                ),
                available,
                f'artist {event.artist_id}',
                seen,
            )
        if len(ids) > ALERT_BATCH_CAP:
            logger.warning(
                'ticket alert batch capped ticket_id=%s matched=%s cap=%s',
                ticket.pk, len(ids), ALERT_BATCH_CAP,
            )
            ids = ids[:ALERT_BATCH_CAP]
        for alert_id in ids:
            transaction.on_commit(partial(_send_alert_email, alert_id, event))
    except Exception:
        logger.exception('notify_ticket_alerts: suppressed error (ticket save must not fail)')


def _query_matches_names(query: str, haystack: str) -> bool:
    q = ' '.join(str(query or '').split()).lower()
    if len(q) < ALERT_QUERY_MIN_LENGTH:
        return False
    return re.search(r'(?<!\w)' + re.escape(q), haystack) is not None


def notify_query_alerts_for_event(event) -> None:
    """Queue (on commit) emails for free-text waitlist alerts matching a new/activated event.

    The query must match a whole word or the start of a word in the event or artist name
    (case-insensitive). Never raises.
    """
    try:
        haystack = ' '.join(
            part for part in (
                str(event.name or ''),
                str(event.artist.name if event.artist_id else ''),
            ) if part
        ).lower()
        if not haystack:
            return
        ids = [
            alert_id
            for alert_id, query in TicketAlert.objects.filter(
                notified=False, event__isnull=True, artist__isnull=True,
            ).exclude(query='').values_list('pk', 'query')
            if _query_matches_names(query, haystack)
        ]
        if len(ids) > ALERT_BATCH_CAP:
            logger.warning(
                'query alert batch capped event_id=%s matched=%s cap=%s',
                event.pk, len(ids), ALERT_BATCH_CAP,
            )
            ids = ids[:ALERT_BATCH_CAP]
        for alert_id in ids:
            transaction.on_commit(partial(_send_alert_email, alert_id, event, True))
    except Exception:
        logger.exception('notify_query_alerts_for_event: suppressed error (event save must not fail)')


@receiver(pre_save, sender=Event)
def remember_event_old_status(sender, instance, **kwargs):
    old = None
    if instance.pk:
        try:
            old = Event.objects.filter(pk=instance.pk).values_list('status', flat=True).first()
        except Exception:
            old = None
    instance._alert_old_event_status = old


@receiver(post_save, sender=Event)
def notify_query_alerts_on_event_active(sender, instance, created, **kwargs):
    """Free-text waitlist: a new event, or one that becomes active, may match saved queries."""
    if instance.status != 'פעיל':
        return
    update_fields = kwargs.get('update_fields')
    if update_fields is not None and set(update_fields) <= {'view_count', 'updated_at'}:
        return
    if created or getattr(instance, '_alert_old_event_status', None) != 'פעיל':
        notify_query_alerts_for_event(instance)


@receiver(pre_save, sender=Ticket)
def remember_ticket_old_status(sender, instance, **kwargs):
    old = None
    if instance.pk:
        try:
            old = (
                Ticket.objects.filter(pk=instance.pk)
                .values_list('status', flat=True)
                .first()
            )
        except Exception:
            old = None
    instance._alert_old_status = old


@receiver(post_save, sender=Ticket)
def notify_ticket_alerts(sender, instance, created, **kwargs):
    """
    Notify waitlist subscribers when a ticket is created as active, or when an
    existing ticket transitions to active (e.g. admin approval).
    """
    if instance.status != 'active':
        return
    old_status = getattr(instance, '_alert_old_status', None)
    if created or old_status != 'active':
        notify_alerts_for_ticket(instance)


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



