"""
Transactional marketplace emails (offers + seller post-sale).
Dispatched explicitly from view code after commits where noted — keeps one clear path
and correct transaction boundaries (OfferViewSet, confirm_order_payment).
"""
from __future__ import annotations

import logging
from decimal import Decimal

from django.conf import settings
from django.utils import timezone as django_timezone

from .currency import currency_symbol, iso4217_for_ticket_listing, money_amount_for_api
from .utils.emails import send_branded_email

logger = logging.getLogger(__name__)


def _frontend_origin() -> str:
    return (getattr(settings, 'FRONTEND_ORIGIN', '') or '').strip().rstrip('/')


def dashboard_url() -> str:
    base = _frontend_origin()
    return f'{base}/dashboard' if base else ''


def format_money_for_email(amount, currency_iso: str) -> str:
    """Human-readable amount + symbol for templates (aligned with API money rules)."""
    iso = (currency_iso or 'ILS').strip().upper()
    sym = currency_symbol(iso)
    try:
        api_val = money_amount_for_api(Decimal(str(amount)), iso)
    except Exception:
        api_val = amount
    if iso == 'ILS':
        return f'{sym}{api_val}'
    return f'{sym}{api_val} ({iso})'


def _event_name_from_ticket(ticket) -> str:
    if not ticket:
        return 'Unknown event'
    if ticket.event:
        return ticket.event.name or 'Unknown event'
    return (ticket.event_name or '').strip() or 'Unknown event'


def _safe_err(exc: BaseException) -> str:
    return (str(exc) or repr(exc))[:500]


def _send_notification(
    subject: str,
    template_basename: str,
    to_email: str,
    context: dict,
) -> None:
    if not (to_email or '').strip():
        logger.info('notifications: skip send — empty recipient for %s', template_basename)
        return
    ctx = {
        'site_name': 'TradeTix',
        'dashboard_url': dashboard_url(),
        'support_email': getattr(settings, 'SUPPORT_EMAIL', '') or getattr(settings, 'DEFAULT_FROM_EMAIL', ''),
        **context,
    }
    if ctx.get('dashboard_url') and not ctx.get('cta_url'):
        ctx['cta_url'] = ctx['dashboard_url']
    try:
        send_branded_email(
            subject=subject,
            to_email=to_email.strip(),
            template_basename=template_basename,
            context=ctx,
            fail_silently=True,
        )
    except Exception as exc:
        logger.error(
            'notifications: build/send failed for %s to %s: %s',
            template_basename,
            to_email,
            _safe_err(exc),
            exc_info=True,
        )
        return


def notify_payout_details_changed(user) -> None:
    """Security notice to the seller after payout details change. Only last 4 digits, no other PII."""
    to_email = (getattr(user, 'email', '') or '').strip()
    if not to_email:
        return
    is_bit = (getattr(user, 'payout_method', '') or '') == 'bit'
    raw = (getattr(user, 'bit_phone_number', '') if is_bit else getattr(user, 'account_number', '')) or ''
    digits = ''.join(ch for ch in str(raw) if ch.isdigit())
    _send_notification(
        'TradeTix: פרטי התשלום שלך עודכנו',
        'payout_details_changed',
        to_email,
        {
            'seller_name': (user.get_full_name() or user.username or '').strip(),
            'method_label': 'ביט' if is_bit else 'חשבון בנק',
            'last4': digits[-4:] if len(digits) >= 4 else '',
        },
    )


def notify_new_offer(offer) -> None:
    """Buyer created an initial offer — email the seller."""
    ticket = offer.ticket
    seller = ticket.seller if ticket else None
    if not seller or not (seller.email or '').strip():
        return
    cur = (offer.currency or iso4217_for_ticket_listing(ticket)).strip().upper()
    buyer = offer.buyer
    ctx = {
        'event_name': _event_name_from_ticket(ticket),
        'amount_display': format_money_for_email(offer.amount, cur),
        'currency_code': cur,
        'counterparty_name': buyer.username if buyer else 'A buyer',
        'offer_id': offer.id,
        'cta_label': 'צפה בהצעה',
    }
    subject = f'TradeTix — התקבלה הצעה חדשה עבור {ctx["event_name"]}'
    _send_notification(subject, 'offer_new', seller.email, ctx)


def notify_counter_offer(new_offer, previous_offer) -> None:
    """A counter-offer was created. Email the recipient (the party who must respond next)."""
    ticket = new_offer.ticket
    round_count = int(new_offer.offer_round_count or 0)
    # After seller counters (round 1), buyer receives. After buyer counters (round 2), seller receives.
    if round_count == 1:
        recipient = new_offer.buyer
        role_hint = 'the seller has sent you a counter-offer'
    elif round_count == 2:
        recipient = ticket.seller if ticket else None
        role_hint = 'the buyer has sent you a counter-offer'
    else:
        return
    if not recipient or not (recipient.email or '').strip():
        return
    cur = (new_offer.currency or iso4217_for_ticket_listing(ticket)).strip().upper()
    ctx = {
        'event_name': _event_name_from_ticket(ticket),
        'amount_display': format_money_for_email(new_offer.amount, cur),
        'currency_code': cur,
        'role_hint': role_hint,
        'offer_id': new_offer.id,
        'quantity': new_offer.quantity or 1,
        'cta_label': 'צפה בהצעת הנגד',
    }
    subject = f'TradeTix — הצעת נגד עבור {ctx["event_name"]}'
    _send_notification(subject, 'offer_counter', recipient.email, ctx)


def notify_offer_accepted(offer) -> None:
    """Offer accepted — tell the buyer to complete payment before checkout expires."""
    buyer = offer.buyer
    if not buyer or not (buyer.email or '').strip():
        return
    ticket = offer.ticket
    cur = (offer.currency or iso4217_for_ticket_listing(ticket)).strip().upper()
    checkout_deadline = offer.checkout_expires_at
    checkout_str = None
    if checkout_deadline is not None:
        checkout_str = django_timezone.localtime(checkout_deadline).strftime('%Y-%m-%d %H:%M %Z')
    ctx = {
        'event_name': _event_name_from_ticket(ticket),
        'amount_display': format_money_for_email(offer.amount, cur),
        'currency_code': cur,
        'offer_id': offer.id,
        'checkout_expires_at': checkout_str,
        'cta_label': 'השלם תשלום',
    }
    subject = f'TradeTix — ההצעה התקבלה, השלימו תשלום עבור {ctx["event_name"]}'
    _send_notification(subject, 'offer_accepted', buyer.email, ctx)


def notify_seller_ticket_sold_escrow(order) -> None:
    """After payment: seller knows sale is final and payout is escrowed."""
    ticket = getattr(order, 'ticket', None)
    if ticket is None and getattr(order, 'ticket_id', None):
        from .models import Ticket

        ticket = Ticket.objects.filter(pk=order.ticket_id).select_related('seller', 'event').first()
    if ticket is None and (getattr(order, 'ticket_ids', None) or []):
        from .models import Ticket

        first_id = order.ticket_ids[0]
        ticket = Ticket.objects.filter(pk=first_id).select_related('seller', 'event').first()
    if not ticket:
        return
    seller = ticket.seller
    if not seller or not (seller.email or '').strip():
        return
    cur = (order.currency or 'ILS').strip().upper()
    paid = order.total_paid_by_buyer if order.total_paid_by_buyer is not None else order.total_amount
    ctx = {
        'event_name': (order.event_name or '').strip() or _event_name_from_ticket(ticket),
        'order_id': order.id,
        'buyer_paid_display': format_money_for_email(paid, cur),
        'currency_code': cur,
        'quantity': order.quantity or 1,
        'cta_label': 'צפה במכירות שלי',
    }
    subject = f'TradeTix — הכרטיסים נמכרו (הזמנה #{order.id})'
    _send_notification(subject, 'order_seller_escrow', seller.email, ctx)


def notify_ticket_approved(ticket) -> None:
    """Admin approved a pending listing — tell the seller it is live."""
    seller = getattr(ticket, 'seller', None)
    if not seller or not (seller.email or '').strip():
        return
    cur = iso4217_for_ticket_listing(ticket)
    ctx = {
        'event_name': _event_name_from_ticket(ticket),
        'ticket_id': ticket.id,
        'section': ticket.get_section_display() or '',
        'row': getattr(ticket, 'row', '') or getattr(ticket, 'row_number', '') or '',
        'seat_numbers': getattr(ticket, 'seat_numbers', '') or getattr(ticket, 'seat_number', '') or '',
        'asking_price_display': format_money_for_email(ticket.asking_price, cur),
        'currency_code': cur,
        'cta_label': 'למכירות שלי',
        'cta_url': f'{dashboard_url()}?tab=sales' if dashboard_url() else '',
    }
    subject = f'TradeTix — הכרטיס שלך אושר ועלה לאתר ({ctx["event_name"]})'
    _send_notification(subject, 'ticket_approved', seller.email, ctx)


def _staff_notification_emails() -> list[str]:
    """Active staff addresses (+ SUPPORT_EMAIL when configured), de-duplicated."""
    from django.contrib.auth import get_user_model

    seen: set[str] = set()
    out: list[str] = []
    candidates = list(
        get_user_model()
        .objects.filter(is_staff=True, is_active=True)
        .exclude(email='')
        .values_list('email', flat=True)
    )
    support = (getattr(settings, 'SUPPORT_EMAIL', '') or '').strip()
    if support:
        candidates.append(support)
    for email in candidates:
        key = (email or '').strip().lower()
        if key and key not in seen:
            seen.add(key)
            out.append(email.strip())
    return out


def notify_staff_new_pending_listing(ticket, *, quantity: int = 1) -> None:
    """Staff only: a new listing is waiting for manual approval. One short email. Never raises."""
    try:
        if ticket is None or getattr(ticket, 'status', '') != 'pending_approval':
            return
        seller = getattr(ticket, 'seller', None)
        cur = iso4217_for_ticket_listing(ticket)
        base = _frontend_origin()
        ctx = {
            'event_name': _event_name_from_ticket(ticket),
            'seller_name': (
                (seller.get_full_name() or seller.username or '').strip() if seller else ''
            ) or '—',
            'asking_price_display': format_money_for_email(ticket.asking_price, cur),
            'quantity': max(1, int(quantity or 1)),
            'ticket_id': ticket.id,
            'cta_url': f'{base}/admin/verification' if base else '',
            'cta_label': 'למסך אישור המודעות',
        }
        subject = f'TradeTix — מודעה חדשה לאישור: {ctx["event_name"]}'
        for staff_email in _staff_notification_emails():
            _send_notification(subject, 'staff_new_listing', staff_email, ctx)
    except Exception:
        logger.error(
            'notify_staff_new_pending_listing failed ticket_id=%s', getattr(ticket, 'id', None), exc_info=True
        )


def notify_late_payment_needs_refund(order) -> None:
    """
    PayMe confirmed a payment after the reservation expired and the tickets are gone.
    Tell staff (to refund manually) and the buyer (full refund will be processed).
    No refund is issued here.
    """
    from .utils.emails import buyer_deliverable_email

    cur = (order.currency or 'ILS').strip().upper()
    paid = order.total_paid_by_buyer if order.total_paid_by_buyer is not None else order.total_amount
    ctx = {
        'event_name': (order.event_name or '').strip() or 'האירוע',
        'order_id': order.id,
        'paid_display': format_money_for_email(paid, cur),
        'currency_code': cur,
        'payme_sale_id': (order.payme_transaction_id or '').strip(),
        'reason': order.needs_refund_reason or '',
    }

    for staff_email in _staff_notification_emails():
        _send_notification(
            f'TradeTix — נדרש החזר: תשלום מאוחר להזמנה #{order.id}',
            'order_late_payment_staff',
            staff_email,
            {**ctx, 'cta_url': '', 'cta_label': ''},
        )

    buyer_email = ''
    try:
        buyer_email = buyer_deliverable_email(order)
    except Exception:
        logger.error('late payment: buyer email lookup failed order_id=%s', order.id, exc_info=True)
    _send_notification(
        f'TradeTix — התשלום שלך התקבל אחרי שהשמירה פגה (הזמנה #{order.id})',
        'order_late_payment_buyer',
        buyer_email,
        {**ctx, 'cta_url': '', 'cta_label': ''},
    )


def notify_duplicate_charge(order, sale_id: str) -> None:
    """Staff only: a second PayMe sale of an already-paid order was confirmed (refund it)."""
    cur = (order.currency or 'ILS').strip().upper()
    paid = order.total_paid_by_buyer if order.total_paid_by_buyer is not None else order.total_amount
    ctx = {
        'event_name': (order.event_name or '').strip() or 'האירוע',
        'order_id': order.id,
        'paid_display': format_money_for_email(paid, cur),
        'currency_code': cur,
        'payme_sale_id': sale_id,
        'reason': 'חיוב כפול: הזמנה שכבר שולמה חויבה במכירה נוספת. יש להחזיר את המכירה הנוספת.',
        'cta_url': '',
        'cta_label': '',
    }
    for staff_email in _staff_notification_emails():
        _send_notification(
            f'TradeTix — חיוב כפול בהזמנה #{order.id}: נדרש החזר',
            'order_late_payment_staff',
            staff_email,
            ctx,
        )


def notify_staff_payment_alert(headline: str, reason: str, *, order=None, order_id=None, payout_id=None) -> None:
    """Staff-only money alert (refund/chargeback, orphan paid order, failed payout close). Never raises."""
    try:
        oid = order_id if order_id is not None else getattr(order, 'id', None)
        ctx = {
            'headline': headline,
            'reason': reason,
            'order_id': oid,
            'payout_id': payout_id,
            'event_name': ((getattr(order, 'event_name', '') or '').strip() or 'האירוע') if order else '',
            'cta_url': '',
            'cta_label': '',
        }
        for staff_email in _staff_notification_emails():
            _send_notification(f'TradeTix — {headline}', 'staff_payment_alert', staff_email, ctx)
    except Exception:
        logger.error('notify_staff_payment_alert failed order_id=%s', order_id, exc_info=True)


def notify_password_reset(user, reset_url: str) -> None:
    """Password-reset link email (Hebrew). Silent on failure so the API stays generic."""
    _send_notification(
        'איפוס סיסמה ב-TradeTix',
        'password_reset',
        getattr(user, 'email', '') or '',
        {
            'user_name': (user.get_short_name() or user.get_username() or '').strip(),
            'reset_url': reset_url,
            'cta_url': reset_url,
            'cta_label': 'בחירת סיסמה חדשה',
        },
    )


def notify_event_cancelled(event_id, order_ids) -> dict:
    """
    Email buyers and sellers of the given orders that the event was cancelled.
    Called after the admin cancel action commits. One email per recipient (orders grouped).
    Never raises: every failure is logged so the admin action is unaffected.
    """
    from .models import Event, Order
    from .utils.emails import buyer_deliverable_email, format_event_datetime_he

    summary = {'buyers': 0, 'sellers': 0}
    try:
        event = Event.objects.filter(pk=event_id).first()
        orders = list(
            Order.objects.filter(pk__in=list(order_ids or []))
            .select_related('user', 'ticket', 'ticket__seller')
            .order_by('id')
        )
    except Exception as exc:
        logger.error('event cancelled emails: load failed event_id=%s: %s', event_id, _safe_err(exc), exc_info=True)
        return summary
    if not orders:
        return summary

    event_name = ((event.name if event else '') or orders[0].event_name or 'האירוע').strip()
    date_disp, time_disp = format_event_datetime_he(event.date if event else None)
    base_ctx = {
        'event_name': event_name,
        'event_date_display': date_disp,
        'event_time_display': time_disp,
        'cta_url': '',
        'cta_label': '',
    }

    buyers: dict[str, list[int]] = {}
    sellers: dict[str, dict] = {}
    for order in orders:
        try:
            email = buyer_deliverable_email(order)
        except Exception:
            logger.error('event cancelled emails: buyer email lookup failed order_id=%s', order.pk, exc_info=True)
            email = ''
        if email:
            buyers.setdefault(email.lower(), []).append(order.pk)
        seller = getattr(getattr(order, 'ticket', None), 'seller', None)
        seller_email = (getattr(seller, 'email', None) or '').strip()
        if seller_email and '@' in seller_email:
            entry = sellers.setdefault(
                seller_email.lower(),
                {'name': (seller.get_full_name() or seller.username or '').strip(), 'orders': []},
            )
            entry['orders'].append(order.pk)

    for email, ids in buyers.items():
        try:
            _send_notification(
                f'TradeTix — האירוע {event_name} בוטל: תקבלו החזר כספי מלא',
                'event_cancelled_buyer',
                email,
                {**base_ctx, 'order_ids': ids},
            )
            summary['buyers'] += 1
        except Exception as exc:  # _send_notification already swallows; belt and braces
            logger.error('event cancelled emails: buyer send failed %s: %s', email, _safe_err(exc), exc_info=True)

    for email, entry in sellers.items():
        try:
            _send_notification(
                f'TradeTix — האירוע {event_name} בוטל',
                'event_cancelled_seller',
                email,
                {**base_ctx, 'order_ids': entry['orders'], 'seller_name': entry['name']},
            )
            summary['sellers'] += 1
        except Exception as exc:
            logger.error('event cancelled emails: seller send failed %s: %s', email, _safe_err(exc), exc_info=True)

    logger.info(
        'event cancelled emails: event_id=%s orders=%s buyers=%s sellers=%s',
        event_id, len(orders), summary['buyers'], summary['sellers'],
    )
    return summary
