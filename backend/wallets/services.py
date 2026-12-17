"""
Balance mutations for wallet-to-wallet payouts. Uses select_for_update() for safe concurrent updates.
"""

import logging
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from wallets.models import UserWallet, WalletTransaction

logger = logging.getLogger(__name__)


def apply_completed_wallet_transfer(wt: WalletTransaction) -> None:
    """
    For a COMPLETED `WalletTransaction`, move `amount` from sender locked (if any) to receiver available.

    Locks wallets in deterministic primary-key order to reduce deadlock risk when both sides are user wallets.
    """
    if wt.status != WalletTransaction.Status.COMPLETED:
        raise ValidationError('Only COMPLETED transactions can settle balances.')

    if wt.amount is None or wt.amount <= 0:
        raise ValidationError('Invalid transaction amount.')

    amount: Decimal = wt.amount

    with transaction.atomic():
        wallet_ids = sorted({wid for wid in (wt.sender_wallet_id, wt.receiver_wallet_id) if wid is not None})
        locked = {
            row.pk: row
            for row in UserWallet.objects.select_for_update().filter(pk__in=wallet_ids).order_by('pk')
        }
        if len(locked) != len(wallet_ids):
            raise ValidationError('Wallet row missing for settlement.')

        receiver = locked[wt.receiver_wallet_id]
        sender = locked.get(wt.sender_wallet_id) if wt.sender_wallet_id else None

        if sender is not None:
            if sender.locked_balance < amount:
                raise ValidationError('Sender locked balance is insufficient for this settlement.')
            sender.locked_balance -= amount
            sender.save(update_fields=['locked_balance', 'updated_at'])

        receiver.available_balance += amount
        receiver.save(update_fields=['available_balance', 'updated_at'])


def _event_for_payout(payout):
    order = getattr(payout, 'order', None)
    ticket = getattr(order, 'ticket', None) if order else None
    return getattr(ticket, 'event', None) if ticket else None


def _payout_is_past_escrow_release_threshold(payout) -> bool:
    order = getattr(payout, 'order', None)
    ticket = getattr(order, 'ticket', None) if order else None
    if ticket is None:
        return False

    from users.pricing import compute_payout_eligible_date

    eligible_at = compute_payout_eligible_date(ticket)
    return bool(eligible_at and timezone.now() > eligible_at)


def _seller_credit_amount(payout) -> Decimal:
    """Ticket proceeds plus a separate platform-funded seller bonus."""
    return (
        Decimal(payout.net_payout or 0) + Decimal(getattr(payout, 'seller_bonus_amount', 0) or 0)
    ).quantize(Decimal('0.01'))


def credit_wallet_for_seller_payout(payout) -> WalletTransaction | None:
    """
    Idempotently credit the seller wallet when a paid order creates a SellerPayout.
    Locked escrow goes to locked_balance; already-eligible payouts go straight to available_balance.
    """
    if payout is None or payout.pk is None or payout.seller_id is None:
        return None

    amount = _seller_credit_amount(payout)
    if amount <= 0:
        return None

    with transaction.atomic():
        existing = (
            WalletTransaction.objects.select_for_update()
            .filter(
                seller_payout=payout,
                transaction_type=WalletTransaction.TransactionType.SALE_CREDIT,
            )
            .first()
        )
        if existing:
            return existing

        wallet, _created = UserWallet.objects.select_for_update().get_or_create(user_id=payout.seller_id)
        escrow_status = (getattr(payout.order, 'payout_status', '') or 'locked').strip()
        is_available = escrow_status in ('eligible', 'paid') and _payout_is_past_escrow_release_threshold(payout)

        if is_available:
            wallet.available_balance += amount
            tx_status = WalletTransaction.Status.COMPLETED
        else:
            wallet.locked_balance += amount
            tx_status = WalletTransaction.Status.PENDING
        wallet.save(update_fields=['available_balance', 'locked_balance', 'updated_at'])

        tx = WalletTransaction.objects.create(
            sender_wallet=None,
            receiver_wallet=wallet,
            amount=amount,
            status=tx_status,
            transaction_type=WalletTransaction.TransactionType.SALE_CREDIT,
            associated_event=_event_for_payout(payout),
            seller_payout=payout,
            note=(
                f'Order #{payout.order_id} seller payout'
                + (
                    f' + ₪{payout.seller_bonus_amount} launch bonus'
                    if Decimal(getattr(payout, 'seller_bonus_amount', 0) or 0) > 0
                    else ''
                )
            )[:255],
        )
        return tx


def reconcile_wallet_credit_for_seller_payout(payout, previous_amount) -> WalletTransaction | None:
    """
    Adjust the existing idempotent SALE_CREDIT when payout math is corrected before transfer.
    This handles the signal path where a payout may be created before order pricing fields are saved.
    """
    if payout is None or payout.pk is None or payout.seller_id is None:
        return None

    new_amount = _seller_credit_amount(payout)
    old_amount = (
        Decimal(previous_amount or 0)
        + Decimal(getattr(payout, 'seller_bonus_amount', 0) or 0)
    ).quantize(Decimal('0.01'))
    if new_amount <= 0:
        return None
    if payout.payout_status == payout.PayoutStatus.CANCELLED:
        return None

    with transaction.atomic():
        wallet, _created = UserWallet.objects.select_for_update().get_or_create(user_id=payout.seller_id)
        tx = (
            WalletTransaction.objects.select_for_update()
            .filter(
                seller_payout=payout,
                transaction_type=WalletTransaction.TransactionType.SALE_CREDIT,
            )
            .first()
        )
        if tx is None:
            return credit_wallet_for_seller_payout(payout)

        if tx.status == WalletTransaction.Status.FAILED:
            # Reversed / cancelled credit: never resurrect or adjust it.
            return None

        if tx.status == WalletTransaction.Status.COMPLETED:
            if wallet.available_balance < old_amount:
                raise ValidationError('Wallet available balance is insufficient to reconcile payout credit.')
            wallet.available_balance = wallet.available_balance - old_amount + new_amount
        else:
            if wallet.locked_balance < old_amount:
                raise ValidationError('Wallet locked balance is insufficient to reconcile payout credit.')
            wallet.locked_balance = wallet.locked_balance - old_amount + new_amount
        wallet.save(update_fields=['available_balance', 'locked_balance', 'updated_at'])
        tx.amount = new_amount
        tx.note = (
            f'Order #{payout.order_id} seller payout'
            + (
                f' + ₪{payout.seller_bonus_amount} launch bonus'
                if Decimal(getattr(payout, 'seller_bonus_amount', 0) or 0) > 0
                else ''
            )
        )[:255]
        tx.save(update_fields=['amount', 'note', 'updated_at'])
        return tx


def _verify_before_release_enabled() -> bool:
    """PAYME_VERIFY_BEFORE_RELEASE: default on in production, off in DEBUG / tests."""
    from django.conf import settings

    value = getattr(settings, 'PAYME_VERIFY_BEFORE_RELEASE', None)
    if value is None:
        return not (getattr(settings, 'DEBUG', False) or getattr(settings, 'TESTING', False))
    return bool(value)


def _payme_still_completed(payout) -> bool:
    """
    Reconcile with PayMe before releasing escrow. True only when PayMe still reports the sale
    as completed. A refund / chargeback runs the refund handler; an API error skips this round.
    """
    from users.payments import (
        handle_payme_partial_refund,
        handle_payme_refund_or_chargeback,
        verify_payme_refund_via_api,
    )

    order = payout.order
    check = verify_payme_refund_via_api(order)
    state = check['state']
    if state == 'not_refunded':
        return True
    if state == 'refunded':
        handle_payme_refund_or_chargeback(
            order.pk, source='payout_reconcile', kind=check['kind'], refunded_amount=check['refunded_amount']
        )
    elif state == 'partial':
        handle_payme_partial_refund(order.pk, source='payout_reconcile', refunded_amount=check['refunded_amount'])
    else:
        logger.warning(
            'Payout release skipped (PayMe verify %s) payout_id=%s order_id=%s error=%s',
            state, payout.pk, order.pk, check.get('error'),
        )
    return False


def _payout_event_blocks_release(order) -> bool:
    """True when the order's event is cancelled or postponed: escrow must not be released.

    'סולד אאוט' (sold out) is a normal live status and must NOT block payouts.
    """
    from users.review_requests import BLOCKED_EVENT_STATUSES

    ticket = getattr(order, 'ticket', None) if order is not None else None
    event = getattr(ticket, 'event', None) if ticket is not None else None
    return event is not None and event.status in BLOCKED_EVENT_STATUSES


def release_eligible_wallet_payouts(*, seller=None) -> int:
    """
    Move seller payout credits from locked_balance to available_balance once escrow is eligible.
    Returns number of wallet transactions released.
    """
    from users.models import Order, SellerPayout

    qs = (
        SellerPayout.objects.select_related('seller', 'order')
        .filter(
            payout_status=SellerPayout.PayoutStatus.PENDING,
            order__payout_status='eligible',
            order__dispute_open=False,
        )
    )
    if seller is not None:
        qs = qs.filter(seller=seller)

    verify = _verify_before_release_enabled()
    released = 0
    for candidate in list(qs):
        if verify and _payout_is_past_escrow_release_threshold(candidate):
            try:
                if not _payme_still_completed(candidate):
                    continue
            except Exception:
                logger.exception('Payout PayMe reconcile failed payout_id=%s', candidate.pk)
                continue
        try:
            with transaction.atomic():
                payout = (
                    SellerPayout.objects.select_for_update()
                    .select_related('seller', 'order')
                    .get(pk=candidate.pk)
                )
                if payout.payout_status != SellerPayout.PayoutStatus.PENDING:
                    continue
                order_row = Order.objects.select_for_update().get(pk=payout.order_id)
                if order_row.status not in ('paid', 'completed') or order_row.dispute_open:
                    continue
                if order_row.payout_status != 'eligible':
                    continue
                if _payout_event_blocks_release(order_row):
                    logger.warning(
                        'Payout release skipped: event not active payout_id=%s order_id=%s',
                        payout.pk, order_row.pk,
                    )
                    continue
                payout.order = order_row
                tx = (
                    WalletTransaction.objects.select_for_update()
                    .filter(
                        seller_payout=payout,
                        transaction_type=WalletTransaction.TransactionType.SALE_CREDIT,
                    )
                    .first()
                )
                if tx is None:
                    tx = credit_wallet_for_seller_payout(payout)
                    if tx is not None:
                        tx = WalletTransaction.objects.select_for_update().get(pk=tx.pk)
                if tx is None or tx.status != WalletTransaction.Status.PENDING:
                    continue
                if not _payout_is_past_escrow_release_threshold(payout):
                    continue

                amount = Decimal(tx.amount or 0).quantize(Decimal('0.01'))
                wallet = UserWallet.objects.select_for_update().get(pk=tx.receiver_wallet_id)
                if wallet.locked_balance < amount:
                    raise ValidationError('Wallet locked balance is insufficient to release payout.')
                wallet.locked_balance -= amount
                wallet.available_balance += amount
                wallet.save(update_fields=['locked_balance', 'available_balance', 'updated_at'])
                tx.status = WalletTransaction.Status.COMPLETED
                tx.note = (tx.note or 'Seller payout released from escrow')[:255]
                tx.save(update_fields=['status', 'note', 'updated_at'])
                released += 1
        except ValidationError:
            logger.exception('Wallet release failed payout_id=%s (skipped)', candidate.pk)
            continue
    return released


def _force_release_payout_wallet_credit(payout, *, wallet, credit_tx) -> None:
    """Move this payout's SALE_CREDIT from locked to available (admin escrow bypass)."""
    if credit_tx is None or credit_tx.status == WalletTransaction.Status.COMPLETED:
        return
    amount = Decimal(credit_tx.amount or 0).quantize(Decimal('0.01'))
    if amount <= 0:
        credit_tx.status = WalletTransaction.Status.COMPLETED
        credit_tx.save(update_fields=['status', 'updated_at'])
        return
    if wallet.locked_balance < amount:
        raise ValidationError('Wallet locked balance is insufficient to release payout.')
    wallet.locked_balance -= amount
    wallet.available_balance += amount
    wallet.save(update_fields=['locked_balance', 'available_balance', 'updated_at'])
    credit_tx.status = WalletTransaction.Status.COMPLETED
    credit_tx.note = (credit_tx.note or 'Seller payout released from escrow (admin bypass)')[:255]
    credit_tx.save(update_fields=['status', 'note', 'updated_at'])


def cancel_seller_payout(payout, *, reason: str = '', acting_user=None):
    """
    Cancel a pending SellerPayout and reverse its wallet credit atomically.

    Idempotent: an already-cancelled payout is returned unchanged (no second reversal).
    A TRANSFERRED payout is never touched silently: raises ValidationError so staff
    handle the clawback manually.
    """
    from users.models import SellerPayout

    with transaction.atomic():
        payout = SellerPayout.objects.select_for_update().get(pk=payout.pk)
        if payout.payout_status == SellerPayout.PayoutStatus.CANCELLED:
            return payout
        if payout.payout_status == SellerPayout.PayoutStatus.TRANSFERRED:
            raise ValidationError('Payout already transferred; cannot cancel automatically.')

        credit_tx = (
            WalletTransaction.objects.select_for_update()
            .filter(
                seller_payout=payout,
                transaction_type=WalletTransaction.TransactionType.SALE_CREDIT,
            )
            .first()
        )
        if credit_tx is not None and credit_tx.status in (
            WalletTransaction.Status.PENDING,
            WalletTransaction.Status.COMPLETED,
        ):
            amount = Decimal(credit_tx.amount or 0).quantize(Decimal('0.01'))
            wallet = UserWallet.objects.select_for_update().get(pk=credit_tx.receiver_wallet_id)
            if credit_tx.status == WalletTransaction.Status.PENDING:
                if wallet.locked_balance < amount:
                    raise ValidationError('Wallet locked balance is insufficient to reverse payout credit.')
                wallet.locked_balance -= amount
            else:
                if wallet.available_balance < amount:
                    raise ValidationError('Wallet available balance is insufficient to reverse payout credit.')
                wallet.available_balance -= amount
            wallet.save(update_fields=['locked_balance', 'available_balance', 'updated_at'])
            # The row is kept (status FAILED) so credit_wallet_for_seller_payout stays idempotent
            # and can never re-credit a cancelled payout.
            credit_tx.status = WalletTransaction.Status.FAILED
            credit_tx.note = (f'REVERSED: {reason or "payout cancelled"} | {credit_tx.note or ""}')[:255]
            credit_tx.save(update_fields=['status', 'note', 'updated_at'])

        payout.payout_status = SellerPayout.PayoutStatus.CANCELLED
        payout.save(update_fields=['payout_status'])

    logger.warning(
        'SellerPayout cancelled payout_id=%s order_id=%s reason=%s by_user_id=%s',
        payout.pk,
        payout.order_id,
        reason,
        getattr(acting_user, 'pk', None),
    )
    return payout


TRANSFER_METHODS = ('bank', 'bit')


def mark_seller_payout_paid(
    payout,
    *,
    acting_user=None,
    transfer_method: str = '',
    transfer_reference: str = '',
    transfer_note: str = '',
):
    """
    Mark one available SellerPayout as manually transferred and write a negative wallet withdrawal.

    Superusers may bypass the 36-hour escrow gate so staff can force a paid transfer.
    The audit fields (who / method / reference / note) are stored on the payout row; they never
    affect amounts or eligibility. Method defaults to the seller's preferred payout method.
    """
    from users.models import Order, SellerPayout

    bypass_escrow = bool(getattr(acting_user, 'is_superuser', False))

    if payout.payout_status == SellerPayout.PayoutStatus.TRANSFERRED:
        return payout
    if payout.payout_status == SellerPayout.PayoutStatus.CANCELLED:
        raise ValidationError('Cannot mark a cancelled payout as paid.')

    if not bypass_escrow:
        release_eligible_wallet_payouts(seller=payout.seller)

    amount = _seller_credit_amount(payout)
    with transaction.atomic():
        payout = SellerPayout.objects.select_for_update().select_related('seller', 'order').get(pk=payout.pk)
        if payout.payout_status == SellerPayout.PayoutStatus.TRANSFERRED:
            return payout
        if payout.payout_status == SellerPayout.PayoutStatus.CANCELLED:
            raise ValidationError('Cannot mark a cancelled payout as paid.')
        order = payout.order if payout.order_id else None
        if order is not None:
            # Re-read under the payout lock: a dispute/refund may have been recorded meanwhile.
            fresh = Order.objects.filter(pk=order.pk).values('dispute_open', 'status').first() or {}
            if fresh.get('dispute_open'):
                raise ValidationError('Payout is blocked: an open dispute exists for this order.')
            if fresh.get('status') not in ('paid', 'completed'):
                raise ValidationError('Payout is blocked: order is not in a paid state.')
            if _payout_event_blocks_release(order):
                raise ValidationError('Payout is blocked: the event is not active (cancelled or rejected).')
        if bypass_escrow:
            logger.warning(
                'Superuser escrow bypass payout_id=%s order_id=%s admin_user_id=%s',
                payout.pk,
                payout.order_id,
                getattr(acting_user, 'pk', None),
            )
        if not bypass_escrow:
            if (payout.order.payout_status if payout.order_id else 'eligible') == 'locked':
                raise ValidationError('Payout is still locked in escrow.')
            if not _payout_is_past_escrow_release_threshold(payout):
                raise ValidationError('Payout has not passed the 36-hour escrow release threshold.')

        wallet, _created = UserWallet.objects.select_for_update().get_or_create(user_id=payout.seller_id)
        credit_tx = (
            WalletTransaction.objects.select_for_update()
            .filter(
                seller_payout=payout,
                transaction_type=WalletTransaction.TransactionType.SALE_CREDIT,
            )
            .first()
        )
        if credit_tx is None:
            credit_tx = credit_wallet_for_seller_payout(payout)
            if credit_tx is not None:
                credit_tx = (
                    WalletTransaction.objects.select_for_update()
                    .filter(pk=credit_tx.pk)
                    .first()
                )
        wallet.refresh_from_db()
        if bypass_escrow:
            _force_release_payout_wallet_credit(payout, wallet=wallet, credit_tx=credit_tx)
            wallet.refresh_from_db()
            if credit_tx is not None:
                credit_tx.refresh_from_db()
        if credit_tx is None or credit_tx.status != WalletTransaction.Status.COMPLETED:
            raise ValidationError('Payout wallet credit is not available for withdrawal.')
        if wallet.available_balance < amount:
            raise ValidationError('Seller wallet available balance is insufficient for payout.')
        wallet.available_balance -= amount
        wallet.save(update_fields=['available_balance', 'updated_at'])

        WalletTransaction.objects.create(
            sender_wallet=None,
            receiver_wallet=wallet,
            amount=-amount,
            status=WalletTransaction.Status.COMPLETED,
            transaction_type=WalletTransaction.TransactionType.WITHDRAWAL,
            associated_event=_event_for_payout(payout),
            seller_payout=payout,
            note=f'Manual payout transfer for order #{payout.order_id}',
        )

        method = (transfer_method or '').strip().lower()
        if method not in TRANSFER_METHODS:
            method = (getattr(payout.seller, 'payout_method', '') or 'bank').strip().lower()
            if method not in TRANSFER_METHODS:
                method = 'bank'
        acting_pk = getattr(acting_user, 'pk', None)
        payout.payout_status = SellerPayout.PayoutStatus.TRANSFERRED
        payout.transferred_at = timezone.now()
        payout.transferred_by_id = acting_pk if getattr(acting_user, 'is_authenticated', False) else None
        payout.transfer_method = method
        payout.transfer_reference = (transfer_reference or '').strip()[:120]
        payout.transfer_note = (transfer_note or '').strip()[:2000]
        payout.save(
            update_fields=[
                'payout_status',
                'transferred_at',
                'transferred_by',
                'transfer_method',
                'transfer_reference',
                'transfer_note',
            ]
        )
        if payout.order_id:
            Order.objects.filter(pk=payout.order_id, payout_status__in=('locked', 'eligible')).update(
                payout_status='paid'
            )
        return payout
