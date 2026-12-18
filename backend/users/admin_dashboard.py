"""
Owner "command center" shown on the Django admin home page.

Read-only aggregates only: no writes, no money movement. Every number links to a
pre-filtered admin changelist so the owner can act from one screen.
"""
import logging
from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, Q, Sum
from django.urls import NoReverseMatch, reverse
from django.utils import timezone

_log = logging.getLogger(__name__)


def _url(name, query=''):
    try:
        base = reverse(name)
    except NoReverseMatch:
        return ''
    return f'{base}?{query}' if query else base


def _money(value):
    return Decimal(value or 0).quantize(Decimal('1'))


def build_owner_dashboard():
    """Return a dict for admin/index.html. Never raises (admin home must always load)."""
    try:
        return _build()
    except Exception as exc:  # pragma: no cover - defensive
        _log.exception('owner dashboard failed: %s', exc)
        return {'owner_dashboard_error': True}


def _build():
    from .models import ContactMessage, Event, EventRequest, Order, SellerPayout, Ticket

    now = timezone.now()
    today_start = timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)
    week_start = now - timedelta(days=7)
    month_start = now - timedelta(days=30)

    paid_statuses = ['paid', 'completed']
    paid = Order.objects.filter(status__in=paid_statuses)

    def _sales(qs):
        agg = qs.aggregate(
            n=Count('id'),
            gmv=Sum('total_amount'),
            fees=Sum('platform_net_fee'),
        )
        return {'count': agg['n'] or 0, 'gmv': _money(agg['gmv']), 'fees': _money(agg['fees'])}

    sales = {
        'today': _sales(paid.filter(created_at__gte=today_start)),
        'week': _sales(paid.filter(created_at__gte=week_start)),
        'month': _sales(paid.filter(created_at__gte=month_start)),
    }

    disputes = Order.objects.filter(dispute_open=True).exclude(status__in=['refunded', 'cancelled']).count()
    needs_refund = Order.objects.filter(status='needs_refund').count()
    # Staff markers appended to Order.needs_refund_reason by users/payments.py
    # (_record_duplicate_charge, CLAWBACK_MARKER, PARTIAL_REFUND_MARKER). Not tied to status.
    # Markers before a later 'staff_resolved' note (admin action) no longer raise an alert.
    from django.db.models import Q

    from users.payments import unresolved_money_markers

    marker_keys = ('duplicate_charge', 'clawback_required', 'partial_refund_review')
    refund_markers = dict.fromkeys(marker_keys, 0)
    any_marker = Q()
    for key in marker_keys:
        any_marker |= Q(needs_refund_reason__contains=key)
    for reason in Order.objects.filter(any_marker).values_list('needs_refund_reason', flat=True)[:2000]:
        for key in unresolved_money_markers(reason):
            refund_markers[key] += 1
    stuck_payment = Order.objects.filter(
        status__in=['pending', 'pending_payment'],
        created_at__lt=now - timedelta(minutes=30),
        created_at__gte=now - timedelta(days=3),
    ).count()

    pending_payouts = SellerPayout.objects.filter(payout_status=SellerPayout.PayoutStatus.PENDING)
    payouts_agg = pending_payouts.aggregate(n=Count('id'), total=Sum('net_payout'))
    # Eligible = linked order passed its payout_eligible_date (event end + 36h) and no dispute.
    eligible_payouts = pending_payouts.filter(
        order__payout_eligible_date__isnull=False,
        order__payout_eligible_date__lte=now,
        order__dispute_open=False,
        order__status__in=paid_statuses,
    )
    eligible_agg = eligible_payouts.aggregate(n=Count('id'), total=Sum('net_payout'))

    tickets_pending_approval = Ticket.objects.filter(status='pending_approval').count()
    tickets_active = Ticket.objects.filter(status='active', event__date__gte=now).count()

    upcoming = Event.objects.filter(date__gte=now).exclude(status='בוטל')
    upcoming_count = upcoming.count()
    upcoming_without_tickets = list(
        upcoming.annotate(
            active_n=Count('tickets', filter=Q(tickets__status='active'))
        )
        .filter(active_n=0)
        .order_by('date')
        .values('id', 'name', 'date')[:8]
    )
    for row in upcoming_without_tickets:
        try:
            row['url'] = reverse('admin:users_event_change', args=[row['id']])
        except NoReverseMatch:
            row['url'] = ''

    open_contacts = ContactMessage.objects.filter(is_resolved=False).count()
    open_event_requests = EventRequest.objects.filter(is_handled=False).count()

    alerts = []
    if disputes:
        alerts.append({
            'level': 'bad', 'text': f'{disputes} הזמנות במחלוקת פתוחה',
            'url': _url('admin:users_order_changelist', 'dispute_open__exact=1'),
        })
    if needs_refund:
        alerts.append({
            'level': 'bad', 'text': f'{needs_refund} הזמנות ממתינות להחזר כספי',
            'url': _url('admin:users_order_changelist', 'status__exact=needs_refund'),
        })
    marker_texts = {
        'duplicate_charge': 'הזמנות עם חיוב כפול (יש להחזיר את החיוב הנוסף)',
        'clawback_required': 'הזמנות שהוחזרו אחרי תשלום למוכר (נדרשת גבייה חזרה)',
        'partial_refund_review': 'הזמנות עם החזר חלקי לבדיקה',
    }
    for key, text in marker_texts.items():
        if refund_markers[key]:
            alerts.append({
                'level': 'bad', 'text': f'{refund_markers[key]} {text}',
                'url': _url('admin:users_order_changelist', f'needs_refund_reason__contains={key}'),
            })
    if eligible_agg['n']:
        alerts.append({
            'level': 'warn',
            'text': f"{eligible_agg['n']} תשלומים למוכרים הגיע זמנם (₪{_money(eligible_agg['total'])})",
            'url': _url('admin:users_sellerpayout_changelist', 'payout_status__exact=pending'),
        })
    if tickets_pending_approval:
        alerts.append({
            'level': 'warn', 'text': f'{tickets_pending_approval} כרטיסים ממתינים לאישור',
            'url': _url('admin:users_ticket_changelist', 'status__exact=pending_approval'),
        })
    if stuck_payment:
        alerts.append({
            'level': 'warn', 'text': f'{stuck_payment} הזמנות תקועות בתשלום (מעל 30 דק׳)',
            'url': _url('admin:users_order_changelist', 'status__exact=pending_payment'),
        })
    if open_contacts:
        alerts.append({
            'level': 'info', 'text': f'{open_contacts} פניות "צור קשר" פתוחות',
            'url': _url('admin:users_contactmessage_changelist', 'is_resolved__exact=0'),
        })
    if open_event_requests:
        alerts.append({
            'level': 'info', 'text': f'{open_event_requests} בקשות להוספת אירוע',
            'url': _url('admin:users_eventrequest_changelist', 'is_handled__exact=0'),
        })
    if upcoming_count == 0:
        alerts.append({
            'level': 'bad', 'text': 'אין אף אירוע עתידי באתר — דף הבית נראה ריק. הוסיפו אירוע.',
            'url': _url('admin:users_event_add'),
        })

    quick_links = [
        {'label': '➕ הוספת אירוע', 'url': _url('admin:users_event_add')},
        {'label': '🎤 הוספת אמן', 'url': _url('admin:users_artist_add')},
        {'label': '🗓️ הוספת הופעות חורף', 'url': _url('admin:users_event_import_winter_2027')},
        {'label': '🧾 הזמנות אחרונות', 'url': _url('admin:users_order_changelist')},
        {'label': '💸 תשלומים למוכרים', 'url': _url('admin:users_sellerpayout_changelist', 'payout_status__exact=pending')},
        {'label': '🎟️ כרטיסים לאישור', 'url': _url('admin:users_ticket_changelist', 'status__exact=pending_approval')},
        {'label': '🏷️ קופונים', 'url': _url('admin:users_coupon_changelist')},
        {'label': '📢 באנר הודעה', 'url': _url('admin:users_announcementbanner_changelist')},
        {'label': '📊 תנועה היום', 'url': _url('admin:analyticsevent_dashboard')},
    ]

    return {
        'owner_dashboard': {
            'sales': sales,
            'alerts': alerts,
            'pending_payouts_count': payouts_agg['n'] or 0,
            'pending_payouts_total': _money(payouts_agg['total']),
            'eligible_payouts_count': eligible_agg['n'] or 0,
            'eligible_payouts_total': _money(eligible_agg['total']),
            'tickets_active': tickets_active,
            'needs_refund_count': needs_refund,
            'duplicate_charge_count': refund_markers['duplicate_charge'],
            'clawback_required_count': refund_markers['clawback_required'],
            'partial_refund_review_count': refund_markers['partial_refund_review'],
            'upcoming_count': upcoming_count,
            'upcoming_without_tickets': upcoming_without_tickets,
            'quick_links': [q for q in quick_links if q['url']],
            'generated_at': timezone.localtime(now),
        }
    }
