"""
Admin payout management and seller wallet APIs.
"""
from __future__ import annotations

import csv
import io
import logging
import re
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db.models import Sum
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .models import Order, SellerPayout
from .pricing import compute_payout_eligible_date
from .views import _admin_staff_or_superuser, csrf_required
from wallets.services import (
    TRANSFER_METHODS,
    _payout_event_blocks_release,
    _payout_is_past_escrow_release_threshold,
    mark_seller_payout_paid,
    release_eligible_wallet_payouts,
)

logger = logging.getLogger(__name__)

PAID_ORDER_STATUSES = ('paid', 'completed')


def _quantize(value) -> Decimal:
    return Decimal(value or 0).quantize(Decimal('0.01'))


def _sum_seller_obligation(qs) -> Decimal:
    totals = qs.aggregate(net=Sum('net_payout'), bonus=Sum('seller_bonus_amount'))
    return _quantize(Decimal(totals['net'] or 0) + Decimal(totals['bonus'] or 0))


def _seller_bank_payload(user) -> dict:
    return {
        'account_holder_name': (user.account_holder_name or '').strip() or None,
        'bank_name': (user.bank_name or '').strip() or None,
        'branch_number': (user.branch_number or '').strip() or None,
        'account_number': (user.account_number or '').strip() or None,
        'email': (user.email or '').strip() or None,
        'phone': (user.phone_number or '').strip() or None,
        'payout_method': _seller_payout_method(user),
        'bit_phone_number': (user.bit_phone_number or '').strip() or None,
    }


def _seller_payout_method(user) -> str:
    method = (getattr(user, 'payout_method', '') or 'bank').strip().lower()
    return method if method in TRANSFER_METHODS else 'bank'


def _payout_destination_text(user) -> str:
    """One-line transfer destination (bank account or Bit phone) for copy / CSV."""
    if user is None:
        return ''
    if _seller_payout_method(user) == 'bit':
        return (user.bit_phone_number or '').strip()
    parts = []
    holder = (user.account_holder_name or '').strip()
    if holder:
        parts.append(holder)
    bank = (user.bank_name or '').strip()
    if bank:
        parts.append(f'בנק {bank}')
    branch = (user.branch_number or '').strip()
    if branch:
        parts.append(f'סניף {branch}')
    acct = (user.account_number or '').strip()
    if acct:
        parts.append(f'חשבון {acct}')
    return ' · '.join(parts)


def _payout_blocked_reason(payout: SellerPayout) -> str | None:
    """
    Why staff should NOT transfer this pending payout right now (None = nothing blocks it).

    Reuses the same rules as wallets.services.mark_seller_payout_paid (dispute, order paid state,
    event cancelled/rejected) plus missing seller payout details. Display only: it never changes
    eligibility or amounts.
    """
    if payout.payout_status != SellerPayout.PayoutStatus.PENDING:
        return None
    order = payout.order
    if order is not None:
        if order.dispute_open:
            return 'dispute_open'
        if order.status not in PAID_ORDER_STATUSES:
            return 'order_not_paid'
        if _payout_event_blocks_release(order):
            return 'event_cancelled'
        from users.payments import PARTIAL_REFUND_MARKER, unresolved_money_markers

        open_markers = unresolved_money_markers(order.needs_refund_reason)
        if PARTIAL_REFUND_MARKER in open_markers or 'duplicate_charge' in open_markers:
            return 'refund_review'
    seller = payout.seller
    if seller is None or not getattr(seller, 'has_payout_details', False):
        return 'missing_payout_details'
    return None


def _payout_is_due(payout: SellerPayout) -> bool:
    """
    "To pay today": pending, escrow released (order eligible and past the 36h threshold),
    order paid/completed, no open dispute and the event not cancelled/rejected.
    Rows missing seller payout details are still due (shown with blocked_reason).
    """
    if payout.payout_status != SellerPayout.PayoutStatus.PENDING:
        return False
    order = payout.order
    if order is None:
        return False
    if (order.payout_status or 'locked') != 'eligible':
        return False
    if order.status not in PAID_ORDER_STATUSES or order.dispute_open:
        return False
    if _payout_event_blocks_release(order):
        return False
    return _payout_is_past_escrow_release_threshold(payout)


def _due_payouts():
    """Pending payouts that are due today, oldest eligible first."""
    qs = (
        SellerPayout.objects.select_related('seller', 'order', 'order__ticket__event', 'transferred_by')
        .filter(
            payout_status=SellerPayout.PayoutStatus.PENDING,
            order__payout_status='eligible',
            order__status__in=PAID_ORDER_STATUSES,
            order__dispute_open=False,
        )
        .order_by('order__payout_eligible_date', 'created_at')
    )
    return [p for p in qs if _payout_is_due(p)]


def _due_summary(rows) -> dict:
    payable = [p for p in rows if _payout_blocked_reason(p) is None]
    total = sum((Decimal(p.total_seller_payout) for p in payable), Decimal('0.00'))
    return {
        'due_count': len(rows),
        'due_payable_count': len(payable),
        'due_blocked_count': len(rows) - len(payable),
        'due_payable_total': str(_quantize(total)),
    }


def _order_escrow_status(order: Order | None) -> str:
    if order is None:
        return 'unknown'
    return (order.payout_status or 'locked').strip()


def _platform_fee_percent(payout: SellerPayout) -> str | None:
    """
    Historical fee percent applied to THIS order, derived from amounts frozen on
    the order/payout rows at purchase time (never from live GlobalFeeSettings).

    Base = listing amount the fee was charged on:
      prefer order.final_negotiated_price (stored at checkout),
      else total_paid − buyer_service_fee, else net_payout.
    """
    fee = _quantize(payout.platform_fee)
    order = payout.order

    base = None
    if order is not None and order.final_negotiated_price is not None:
        base = _quantize(order.final_negotiated_price)
    if (base is None or base <= 0) and order is not None and order.buyer_service_fee is not None:
        base = _quantize((payout.total_paid or 0) - order.buyer_service_fee)
    if base is None or base <= 0:
        base = _quantize(payout.net_payout)
    if base <= 0:
        return None

    percent = (fee / base * Decimal('100')).quantize(Decimal('0.01'))
    # Display-friendly: '15.00' → '15', '7.50' → '7.5'
    text = format(percent, 'f').rstrip('0').rstrip('.')
    return text or '0'


def _promote_orders_past_escrow_threshold(*, seller=None) -> int:
    qs = (
        Order.objects.select_related('ticket__event')
        .filter(
            payout_status='locked',
            payout_eligible_date__isnull=False,
            payout_eligible_date__lte=timezone.now(),
        )
    )
    if seller is not None:
        qs = qs.filter(seller_payout__seller=seller)

    promoted_ids = []
    now = timezone.now()
    for order in qs.iterator():
        if order.ticket_id is None:
            continue
        eligible_at = compute_payout_eligible_date(order.ticket)
        if eligible_at and now > eligible_at:
            promoted_ids.append(order.pk)

    if not promoted_ids:
        return 0
    return Order.objects.filter(pk__in=promoted_ids, payout_status='locked').update(payout_status='eligible')


def _admin_payout_summary() -> dict:
    base = SellerPayout.objects.exclude(payout_status=SellerPayout.PayoutStatus.CANCELLED)
    pending_qs = base.filter(payout_status=SellerPayout.PayoutStatus.PENDING)
    available_qs = pending_qs.filter(order__payout_status='eligible')
    transferred_qs = base.filter(payout_status=SellerPayout.PayoutStatus.TRANSFERRED)

    pending_net = _sum_seller_obligation(pending_qs)
    available_net = _sum_seller_obligation(available_qs)
    pending_fees = _quantize(pending_qs.aggregate(s=Sum('platform_fee'))['s'])
    total_revenue = _quantize(base.aggregate(s=Sum('platform_fee'))['s'])
    total_transferred = _sum_seller_obligation(transferred_qs)

    return {
        'total_pending_owed': str(pending_net),
        'total_available_owed': str(available_net),
        'total_pending_platform_fees': str(pending_fees),
        'total_platform_revenue': str(total_revenue),
        'total_transferred_to_sellers': str(total_transferred),
        'pending_count': pending_qs.count(),
        'transferred_count': transferred_qs.count(),
    }


def _serialize_admin_payout(payout: SellerPayout) -> dict:
    seller = payout.seller
    order = payout.order
    return {
        'id': payout.pk,
        'order_id': payout.order_id,
        'event_name': (order.event_name or '').strip() if order else None,
        'order_status': order.status if order else None,
        'order_escrow_status': _order_escrow_status(order),
        'seller_id': payout.seller_id,
        'seller_username': seller.username if seller else None,
        'seller_email': seller.email if seller else None,
        'seller_bank': _seller_bank_payload(seller) if seller else {},
        'total_paid': str(payout.total_paid),
        'platform_fee': str(payout.platform_fee),
        'platform_fee_percent': _platform_fee_percent(payout),
        'seller_ticket_net': str(payout.net_payout),
        'seller_bonus_amount': str(payout.seller_bonus_amount),
        'net_payout': str(payout.net_payout),
        'total_seller_payout': str(payout.total_seller_payout),
        'payout_status': payout.payout_status,
        'created_at': payout.created_at.isoformat() if payout.created_at else None,
        'transferred_at': payout.transferred_at.isoformat() if payout.transferred_at else None,
        'payout_method': _seller_payout_method(seller) if seller else None,
        'payout_destination': _payout_destination_text(seller) if seller else '',
        'payout_eligible_date': (
            order.payout_eligible_date.isoformat() if order and order.payout_eligible_date else None
        ),
        'is_due': _payout_is_due(payout),
        'blocked_reason': _payout_blocked_reason(payout),
        'transferred_by_username': payout.transferred_by.username if payout.transferred_by_id else None,
        'transfer_method': payout.transfer_method or None,
        'transfer_reference': payout.transfer_reference or None,
        'transfer_note': payout.transfer_note or None,
    }


def _wallet_summary_for_seller(user) -> dict:
    """Available/pending balances from the payout ledger so the UI matches transaction rows.

    Available to withdraw = sum of released (completed) sales net of platform fees,
    excluding payouts already transferred to the seller's bank/Bit.
    """
    from wallets.models import WalletTransaction

    base = SellerPayout.objects.filter(seller=user).exclude(
        payout_status=SellerPayout.PayoutStatus.CANCELLED
    )
    transferred = base.filter(payout_status=SellerPayout.PayoutStatus.TRANSFERRED)
    total_earned = _sum_seller_obligation(transferred)

    pending_funds = Decimal('0.00')
    available_funds = Decimal('0.00')
    open_payouts = (
        base.exclude(payout_status=SellerPayout.PayoutStatus.TRANSFERRED)
        .select_related('order')
        .prefetch_related('wallet_transactions')
    )
    for payout in open_payouts:
        order = payout.order
        if order is not None and (order.status == 'refunded' or order.dispute_open):
            # Refunded or disputed: neither available nor pending money for the seller.
            continue
        net = _quantize(payout.net_payout)
        credit_is_available = any(
            tx.transaction_type == WalletTransaction.TransactionType.SALE_CREDIT
            and tx.status == WalletTransaction.Status.COMPLETED
            for tx in payout.wallet_transactions.all()
        )
        if credit_is_available:
            available_funds += net
        else:
            pending_funds += net

    return {
        'total_earned': str(total_earned),
        'pending_funds': str(_quantize(pending_funds)),
        'available_funds': str(_quantize(available_funds)),
        'currency': 'ILS',
    }


def _serialize_wallet_transaction(payout: SellerPayout) -> dict:
    from wallets.models import WalletTransaction

    order = payout.order
    escrow = _order_escrow_status(order)
    if payout.payout_status == SellerPayout.PayoutStatus.TRANSFERRED:
        display_status = 'paid'
    elif payout.payout_status == SellerPayout.PayoutStatus.CANCELLED:
        display_status = 'cancelled'
    else:
        credit_tx = (
            WalletTransaction.objects.filter(
                seller_payout=payout,
                transaction_type=WalletTransaction.TransactionType.SALE_CREDIT,
            )
            .only('status')
            .first()
        )
        credit_is_available = bool(credit_tx and credit_tx.status == WalletTransaction.Status.COMPLETED)
        if credit_is_available:
            display_status = 'available'
        else:
            display_status = 'pending_event'

    return {
        'id': payout.pk,
        'order_id': payout.order_id,
        'event_name': (order.event_name or '').strip() if order else None,
        'ticket_price': str(payout.total_paid),
        'platform_fee': str(payout.platform_fee),
        'seller_bonus_amount': str(payout.seller_bonus_amount),
        'net_earnings': str(payout.net_payout),
        'total_earnings': str(payout.total_seller_payout),
        'payout_status': payout.payout_status,
        'display_status': display_status,
        'order_escrow_status': escrow,
        'created_at': payout.created_at.isoformat() if payout.created_at else None,
        'transferred_at': payout.transferred_at.isoformat() if payout.transferred_at else None,
    }


_PAYOUT_STATUS_FILTERS = frozenset({'due', 'all', *SellerPayout.PayoutStatus.values})


def _payout_status_filter(request, default):
    """Return a whitelisted status filter, or None when the query value is unknown."""
    value = (request.query_params.get('status') or default).strip().lower()
    return value if value in _PAYOUT_STATUS_FILTERS else None


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def admin_payouts_list(request):
    """List seller payouts for admin financial dashboard."""
    if not _admin_staff_or_superuser(request):
        return Response({'error': 'Permission denied. Admin access required.'}, status=status.HTTP_403_FORBIDDEN)

    _promote_orders_past_escrow_threshold()
    release_eligible_wallet_payouts()

    status_filter = _payout_status_filter(request, 'pending')
    if status_filter is None:
        return Response({'error': 'סטטוס סינון לא מוכר.'}, status=status.HTTP_400_BAD_REQUEST)
    try:
        limit = int(request.query_params.get('limit') or 500)
    except (TypeError, ValueError):
        limit = 500
    limit = max(1, min(limit, 2000))

    summary = _admin_payout_summary()
    due_rows = _due_payouts()
    summary.update(_due_summary(due_rows))

    if status_filter == 'due':
        payouts = due_rows[:limit]
    else:
        qs = (
            SellerPayout.objects.select_related('seller', 'order', 'order__ticket__event', 'transferred_by')
            .order_by('-created_at')
        )
        if status_filter and status_filter != 'all':
            qs = qs.filter(payout_status=status_filter)
        payouts = qs[:limit]
    rows = [_serialize_admin_payout(p) for p in payouts]

    return Response({
        'summary': summary,
        'payouts': rows,
        'count': len(rows),
    })


_CSV_FORMULA_PREFIXES = ('=', '+', '-', '@', '\t', '\r')
_CSV_PLAIN_NUMBER = re.compile(r'^\+?[0-9][0-9 \-]*$')


def _csv_safe(value) -> str:
    """Neutralise spreadsheet formula injection in seller-controlled cells (OWASP CSV injection)."""
    text = '' if value is None else str(value)
    if text and text.startswith(_CSV_FORMULA_PREFIXES) and not _CSV_PLAIN_NUMBER.match(text):
        return "'" + text
    return text


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def admin_payouts_export(request):
    """CSV (UTF-8 with BOM, opens in Excel) of payouts to transfer. Staff only, never cached/logged."""
    if not _admin_staff_or_superuser(request):
        return Response({'error': 'Permission denied. Admin access required.'}, status=status.HTTP_403_FORBIDDEN)

    _promote_orders_past_escrow_threshold()
    release_eligible_wallet_payouts()

    status_filter = _payout_status_filter(request, 'due')
    if status_filter is None:
        return Response({'error': 'סטטוס סינון לא מוכר.'}, status=status.HTTP_400_BAD_REQUEST)
    if status_filter == 'due':
        payouts = _due_payouts()
    else:
        qs = SellerPayout.objects.select_related('seller', 'order', 'order__ticket__event').order_by('-created_at')
        if status_filter != 'all':
            qs = qs.filter(payout_status=status_filter)
        payouts = list(qs[:2000])

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        'מוכר', 'שם בעל החשבון', 'אמצעי תשלום', 'יעד ההעברה', 'סכום (₪)',
        'מספר הזמנה', 'אירוע', 'תאריך זכאות', 'חסימה',
    ])
    blocked_labels = {
        'dispute_open': 'מחלוקת פתוחה',
        'order_not_paid': 'ההזמנה לא במצב שולם',
        'event_cancelled': 'האירוע בוטל',
        'missing_payout_details': 'חסרים פרטי תשלום',
        'refund_review': 'החזר לקונה ממתין לבדיקה',
    }
    for p in payouts:
        seller = p.seller
        order = p.order
        eligible = order.payout_eligible_date if order else None
        reason = _payout_blocked_reason(p)
        writer.writerow([_csv_safe(cell) for cell in (
            seller.username if seller else '',
            (seller.account_holder_name or '').strip() if seller else '',
            'ביט' if seller and _seller_payout_method(seller) == 'bit' else 'בנק',
            _payout_destination_text(seller),
            str(p.total_seller_payout),
            p.order_id,
            (order.event_name or '').strip() if order else '',
            timezone.localtime(eligible).strftime('%d/%m/%Y %H:%M') if eligible else '',
            blocked_labels.get(reason, '') if reason else '',
        )])

    # Log only counts and who exported: never bank details.
    logger.info(
        'admin payouts CSV export status=%s rows=%s by_user_id=%s',
        status_filter, len(payouts), getattr(request.user, 'pk', None),
    )
    stamp = timezone.localtime().strftime('%Y%m%d')
    response = HttpResponse('\ufeff' + buf.getvalue(), content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="payouts-{status_filter}-{stamp}.csv"'
    response['Cache-Control'] = 'no-store, private'
    response['Pragma'] = 'no-cache'
    return response


@csrf_required
@api_view(['POST'])
@permission_classes([IsAuthenticated])
def admin_payout_mark_paid(request, payout_id: int):
    """Mark a seller payout as transferred (paid to seller bank account)."""
    if not _admin_staff_or_superuser(request):
        return Response({'error': 'Permission denied. Admin access required.'}, status=status.HTTP_403_FORBIDDEN)

    payout = SellerPayout.objects.select_related('seller', 'order').filter(pk=payout_id).first()
    if not payout:
        return Response({'error': 'Payout not found.'}, status=status.HTTP_404_NOT_FOUND)

    if payout.payout_status == SellerPayout.PayoutStatus.TRANSFERRED:
        return Response({
            'message': 'Payout already marked as paid.',
            'payout': _serialize_admin_payout(payout),
        })

    if payout.payout_status == SellerPayout.PayoutStatus.CANCELLED:
        return Response({'error': 'Cannot mark a cancelled payout as paid.'}, status=status.HTTP_400_BAD_REQUEST)

    data = request.data if isinstance(request.data, dict) else {}
    transfer_method = str(data.get('transfer_method') or '').strip().lower()
    if transfer_method and transfer_method not in TRANSFER_METHODS:
        return Response({'error': 'אמצעי העברה לא תקין.'}, status=status.HTTP_400_BAD_REQUEST)
    transfer_reference = str(data.get('transfer_reference') or '').strip()
    if len(transfer_reference) > 120:
        return Response({'error': 'האסמכתא ארוכה מדי (עד 120 תווים).'}, status=status.HTTP_400_BAD_REQUEST)
    transfer_note = str(data.get('transfer_note') or '').strip()
    if len(transfer_note) > 2000:
        return Response({'error': 'ההערה ארוכה מדי.'}, status=status.HTTP_400_BAD_REQUEST)

    try:
        payout = mark_seller_payout_paid(
            payout,
            acting_user=request.user,
            transfer_method=transfer_method,
            transfer_reference=transfer_reference,
            transfer_note=transfer_note,
        )
    except ValidationError as exc:
        return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)

    payout.refresh_from_db()
    summary = _admin_payout_summary()
    summary.update(_due_summary(_due_payouts()))
    return Response({
        'message': 'Payout marked as paid.',
        'payout': _serialize_admin_payout(payout),
        'summary': summary,
    })


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def user_wallet(request):
    """Authenticated seller wallet: earnings summary + transaction history."""
    user = request.user

    _promote_orders_past_escrow_threshold(seller=user)
    release_eligible_wallet_payouts(seller=user)

    payouts = (
        SellerPayout.objects.filter(seller=user)
        .select_related('order')
        .order_by('-created_at')
    )

    return Response({
        'summary': _wallet_summary_for_seller(user),
        'transactions': [_serialize_wallet_transaction(p) for p in payouts],
        'needs_payout_details': not bool(getattr(user, 'has_payout_details', False)),
    })
