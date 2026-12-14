"""Refund/chargeback payout reversal, dispute payout block, orphan paid orders, checkout stock rollback."""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from users.models import Artist, Event, Order, SellerBonusCampaign, SellerPayout, Ticket
from users.payme_views import payme_webhook
from users.payout_ledger import ensure_seller_payout_for_order
from users.pricing import expected_buy_now_total
from users.tests.payme_ipn_test_helpers import PAYME_IPN_TEST_SETTINGS, payme_ipn_json_request
from wallets.models import UserWallet, WalletTransaction
from wallets.services import cancel_seller_payout, mark_seller_payout_paid, release_eligible_wallet_payouts

User = get_user_model()


def _api_result(sale_status, **extra):
    """Shape of services.payme_service.confirm_payme_sale_status for a found sale."""
    return {'ok': True, 'found': True, 'status': None, 'raw': {'sale_status': sale_status, **extra}, 'error': None}


API_PATH = 'services.payme_service.confirm_payme_sale_status'


class _Base(TestCase):
    def setUp(self):
        campaign = SellerBonusCampaign.load()
        campaign.is_active = False
        campaign.save(update_fields=['is_active', 'updated_at'])
        self.seller = User.objects.create_user(
            username='rf_seller', email='rf_seller@test.invalid', password='x', role='seller'
        )
        self.buyer = User.objects.create_user(username='rf_buyer', email='rf_buyer@test.invalid', password='x')
        self.admin = User.objects.create_user(
            username='rf_admin', email='rf_admin@test.invalid', password='x', is_staff=True, is_superuser=True
        )
        self.event = Event.objects.create(
            name='RF Event', date=timezone.now() + timedelta(days=30), venue='V', city='Tel Aviv', country='IL'
        )
        self.ticket = Ticket.objects.create(
            seller=self.seller, event=self.event, event_name=self.event.name, event_date=self.event.date,
            venue=self.event.venue, original_price=Decimal('100.00'), asking_price=Decimal('100.00'),
            status='sold', available_quantity=0,
        )

    def _paid_order(self, *, sale_id='RF-SALE-1', eligible=False):
        ticket = self.ticket
        if eligible:
            ev = Event.objects.create(
                name='RF Past', date=timezone.now() - timedelta(hours=37), venue='V', city='Tel Aviv', country='IL'
            )
            ticket = Ticket.objects.create(
                seller=self.seller, event=ev, event_name=ev.name, event_date=ev.date, venue=ev.venue,
                original_price=Decimal('100.00'), asking_price=Decimal('100.00'), status='sold',
                available_quantity=0,
            )
        return Order.objects.create(
            user=self.buyer, ticket=ticket, status='paid', total_amount=Decimal('115.00'),
            total_paid_by_buyer=Decimal('115.00'), final_negotiated_price=Decimal('100.00'),
            buyer_service_fee=Decimal('15.00'), seller_service_fee=Decimal('0.00'),
            net_seller_revenue=Decimal('100.00'), quantity=1, event_name=ticket.event_name,
            payout_status='eligible' if eligible else 'locked', payme_transaction_id=sale_id,
            payout_eligible_date=timezone.now() - timedelta(hours=1) if eligible else timezone.now() + timedelta(days=5),
        )


class _FireMixin:
    def _fire(self, order, notify_type='refund', api='__same__'):
        if api == '__same__':
            api = _api_result(notify_type)
        with patch(API_PATH, return_value=api):
            return self._send(order, notify_type)

    def _send(self, order, notify_type):
        request, _signed, _body = payme_ipn_json_request(
            {
                'merchant_order_id': str(order.id),
                'payme_sale_id': order.payme_transaction_id,
                'transaction_id': order.payme_transaction_id,
                'notify_type': notify_type,
            }
        )
        return payme_webhook(request)


@override_settings(**{**PAYME_IPN_TEST_SETTINGS, 'DEBUG': True, 'PAYME_IS_SANDBOX': True})
class RefundWebhookTests(_FireMixin, _Base):
    def test_refund_webhook_twice_reverses_once(self):
        order = self._paid_order()
        payout = ensure_seller_payout_for_order(order)
        wallet = UserWallet.objects.get(user=self.seller)
        self.assertEqual(wallet.locked_balance, Decimal('100.00'))

        with patch('users.notifications.notify_staff_payment_alert') as alert:
            r1 = self._fire(order)
            r2 = self._fire(order)
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r2.data['result'], 'already_refunded')

        order.refresh_from_db()
        payout.refresh_from_db()
        wallet.refresh_from_db()
        self.assertEqual(order.status, 'refunded')
        self.assertEqual(payout.payout_status, SellerPayout.PayoutStatus.CANCELLED)
        self.assertEqual(wallet.locked_balance, Decimal('0.00'))
        self.assertEqual(wallet.available_balance, Decimal('0.00'))
        tx = WalletTransaction.objects.get(seller_payout=payout)
        self.assertEqual(tx.status, WalletTransaction.Status.FAILED)
        self.assertEqual(alert.call_count, 1)

    def test_chargeback_after_wallet_release_reverses_available(self):
        order = self._paid_order(eligible=True)
        payout = ensure_seller_payout_for_order(order)
        wallet = UserWallet.objects.get(user=self.seller)
        self.assertEqual(wallet.available_balance, Decimal('100.00'))
        self._fire(order, notify_type='chargeback')
        wallet.refresh_from_db()
        order.refresh_from_db()
        self.assertEqual(wallet.available_balance, Decimal('0.00'))
        self.assertEqual(order.status, 'refunded')
        self.assertEqual(order.payme_status, 'chargeback')

    def test_refund_after_payout_transferred_flags_staff_and_does_not_reverse(self):
        order = self._paid_order(eligible=True)
        payout = ensure_seller_payout_for_order(order)
        mark_seller_payout_paid(payout, acting_user=self.admin)
        with patch('users.notifications.notify_staff_payment_alert') as alert:
            self._fire(order)
        payout.refresh_from_db()
        order.refresh_from_db()
        self.assertEqual(payout.payout_status, SellerPayout.PayoutStatus.TRANSFERRED)
        self.assertEqual(order.status, 'refunded')
        self.assertEqual(alert.call_count, 1)
        self.assertIn('ALREADY TRANSFERRED', alert.call_args[0][1])

    def test_refunded_order_is_not_reclaimed_by_later_payout_ensure(self):
        order = self._paid_order()
        payout = ensure_seller_payout_for_order(order)
        self._fire(order)
        order.refresh_from_db()
        self.assertIsNone(ensure_seller_payout_for_order(order))  # not paid/completed any more
        self.assertEqual(
            WalletTransaction.objects.filter(seller_payout=payout, status=WalletTransaction.Status.PENDING).count(), 0
        )


@override_settings(**{**PAYME_IPN_TEST_SETTINGS, 'DEBUG': True, 'PAYME_IS_SANDBOX': True})
class RefundVerificationTests(_FireMixin, _Base):
    """Audit fixes: API-verified refunds, partial refunds, clawback markers, promo release."""

    def test_forged_refund_while_api_says_completed_changes_nothing(self):
        order = self._paid_order()
        payout = ensure_seller_payout_for_order(order)
        r = self._fire(order, api=_api_result('completed'))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['reason'], 'refund_not_confirmed')
        order.refresh_from_db(); payout.refresh_from_db()
        self.assertEqual(order.status, 'paid')
        self.assertEqual(payout.payout_status, SellerPayout.PayoutStatus.PENDING)
        self.assertEqual(UserWallet.objects.get(user=self.seller).locked_balance, Decimal('100.00'))

    def test_forged_refund_sale_not_found_changes_nothing(self):
        order = self._paid_order()
        r = self._fire(order, api={'ok': True, 'found': False, 'status': None, 'error': 'payme_sale_not_found'})
        self.assertEqual(r.status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.status, 'paid')

    def test_api_unavailable_returns_503_and_no_change(self):
        order = self._paid_order()
        r = self._fire(order, api={'ok': False, 'found': False, 'status': None, 'error': 'timeout'})
        self.assertEqual(r.status_code, 503)
        order.refresh_from_db()
        self.assertEqual(order.status, 'paid')

    def test_api_refunded_reverses_payout(self):
        order = self._paid_order()
        payout = ensure_seller_payout_for_order(order)
        r = self._fire(order, api=_api_result('refunded', refunded_amount='115.00'))
        self.assertEqual(r.status_code, 200)
        order.refresh_from_db(); payout.refresh_from_db()
        self.assertEqual(order.status, 'refunded')
        self.assertEqual(payout.payout_status, SellerPayout.PayoutStatus.CANCELLED)

    def test_refund_failed_and_pending_statuses_do_not_count(self):
        from users.payments import normalize_payme_webhook_status
        for word in ('refund_failed', 'refund-pending', 'refund_declined'):
            self.assertNotEqual(normalize_payme_webhook_status({'notify_type': word})[1], 'refunded', word)
        for word in ('refund', 'sale-refund', 'chargeback', 'sale-chargeback', 'refunded'):
            self.assertEqual(normalize_payme_webhook_status({'notify_type': word})[1], 'refunded', word)
        for word in ('partial-refund', 'partial_refunded'):
            self.assertEqual(normalize_payme_webhook_status({'notify_type': word})[1], 'partial_refunded', word)
        order = self._paid_order()
        r = self._fire(order, notify_type='refund_failed')
        order.refresh_from_db()
        self.assertEqual(order.status, 'paid')

    def test_partial_refund_flags_staff_without_reversal(self):
        order = self._paid_order()
        payout = ensure_seller_payout_for_order(order)
        with patch('users.notifications.notify_staff_payment_alert') as alert:
            r = self._fire(order, notify_type='partial-refund', api=_api_result('partial_refund', refunded_amount='30.00'))
            self._fire(order, notify_type='partial-refund', api=_api_result('partial_refund', refunded_amount='30.00'))
        self.assertEqual(r.data['result'], 'partial_flagged')
        order.refresh_from_db(); payout.refresh_from_db()
        self.assertEqual(order.status, 'paid')
        self.assertEqual(payout.payout_status, SellerPayout.PayoutStatus.PENDING)
        self.assertIn('partial_refund_review amount=30.00', order.needs_refund_reason)
        self.assertEqual(alert.call_count, 1)
        out = StringIO()
        call_command('check_orphan_paid_orders', stdout=out)
        self.assertIn(f'partial refund order #{order.pk}', out.getvalue())

    def test_full_status_with_smaller_reported_amount_is_partial(self):
        order = self._paid_order()
        ensure_seller_payout_for_order(order)
        self._fire(order, api=_api_result('refunded', refunded_amount='5000'))  # 50.00 ILS in agorot
        order.refresh_from_db()
        self.assertEqual(order.status, 'paid')
        self.assertIn('partial_refund_review amount=50.00', order.needs_refund_reason)

    def test_refund_after_transfer_persists_clawback_marker_and_report(self):
        order = self._paid_order(eligible=True)
        payout = ensure_seller_payout_for_order(order)
        mark_seller_payout_paid(payout, acting_user=self.admin)
        self._fire(order)
        order.refresh_from_db()
        self.assertEqual(order.status, 'refunded')
        self.assertIn('clawback_required', order.needs_refund_reason)
        out = StringIO()
        call_command('check_orphan_paid_orders', stdout=out)
        self.assertIn(f'clawback order #{order.pk}', out.getvalue())

    def test_reversal_failure_still_marks_refunded_returns_200(self):
        order = self._paid_order(eligible=True)
        payout = ensure_seller_payout_for_order(order)
        # seller already withdrew the money elsewhere: available < credit, payout still pending
        UserWallet.objects.filter(user=self.seller).update(available_balance=Decimal('0.00'))
        with patch('users.notifications.notify_staff_payment_alert') as alert:
            r = self._fire(order)
        self.assertEqual(r.status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.status, 'refunded')
        self.assertIn('clawback_required', order.needs_refund_reason)
        self.assertEqual(alert.call_count, 1)
        self.assertIn('manual clawback', alert.call_args[0][1])

    def test_verified_refund_on_unpaid_order_alerts_staff(self):
        order = self._paid_order()
        Order.objects.filter(pk=order.pk).update(status='cancelled')
        with patch('users.notifications.notify_staff_payment_alert') as alert:
            r = self._fire(order)
        self.assertEqual(r.data['result'], 'ignored')
        self.assertEqual(alert.call_count, 1)
        order.refresh_from_db()
        self.assertEqual(order.status, 'cancelled')

    def test_full_refund_releases_coupon_and_bonus_quota(self):
        from users.models import Coupon, CouponRedemption
        order = self._paid_order()
        payout = ensure_seller_payout_for_order(order)
        SellerPayout.objects.filter(pk=payout.pk).update(seller_bonus_amount=Decimal('20.00'))
        campaign = SellerBonusCampaign.load()
        campaign.claimed_sales_count = 3
        campaign.save(update_fields=['claimed_sales_count', 'updated_at'])
        coupon = Coupon.objects.create(code='RFCPN', coupon_type=Coupon.TYPE_PLATFORM, affiliate_commission_rate=Decimal('0'), redemption_count=1)
        CouponRedemption.objects.create(
            coupon=coupon, user=self.buyer, buyer_key=f'user:{self.buyer.pk}', order=order,
            status=CouponRedemption.STATUS_REDEEMED,
        )
        self._fire(order)
        campaign.refresh_from_db()
        self.assertEqual(campaign.claimed_sales_count, 2)
        coupon.refresh_from_db()
        self.assertEqual(coupon.redemption_count, 0)
        self.assertEqual(CouponRedemption.objects.get(order=order).status, CouponRedemption.STATUS_RELEASED)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, 'sold')


class WalletReleaseGuardTests(_Base):
    def _eligible(self):
        order = self._paid_order(eligible=True)
        payout = ensure_seller_payout_for_order(order)
        # eligible order but credit still locked (created before threshold logic)
        return order, payout

    def test_release_skips_refunded_order_and_non_pending_payout(self):
        order = self._paid_order()
        payout = ensure_seller_payout_for_order(order)
        Order.objects.filter(pk=order.pk).update(
            status='refunded', payout_status='eligible', payout_eligible_date=timezone.now() - timedelta(hours=1)
        )
        self.assertEqual(release_eligible_wallet_payouts(seller=self.seller), 0)
        wallet = UserWallet.objects.get(user=self.seller)
        self.assertEqual(wallet.available_balance, Decimal('0.00'))

    def test_release_catches_validation_error_and_continues(self):
        o1 = self._paid_order(eligible=True, sale_id='G-1')
        p1 = ensure_seller_payout_for_order(o1)
        o2 = self._paid_order(eligible=True, sale_id='G-2')
        p2 = ensure_seller_payout_for_order(o2)
        for o in (o1, o2):
            Order.objects.filter(pk=o.pk).update(payout_status='eligible')
        WalletTransaction.objects.filter(seller_payout__in=[p1, p2]).update(status=WalletTransaction.Status.PENDING)
        # wallet holds locked funds for only ONE of the two credits
        UserWallet.objects.filter(user=self.seller).update(
            locked_balance=Decimal('100.00'), available_balance=Decimal('0.00')
        )
        with self.assertLogs('wallets.services', level='ERROR'):
            released = release_eligible_wallet_payouts(seller=self.seller)
        self.assertEqual(released, 1)

    def test_reconcile_ignores_failed_credit(self):
        from wallets.services import reconcile_wallet_credit_for_seller_payout
        order = self._paid_order()
        payout = ensure_seller_payout_for_order(order)
        cancel_seller_payout(payout, reason='t')
        SellerPayout.objects.filter(pk=payout.pk).update(payout_status=SellerPayout.PayoutStatus.PENDING)
        payout.refresh_from_db()
        self.assertIsNone(reconcile_wallet_credit_for_seller_payout(payout, Decimal('50.00')))
        wallet = UserWallet.objects.get(user=self.seller)
        self.assertEqual(wallet.locked_balance, Decimal('0.00'))

    @override_settings(PAYME_VERIFY_BEFORE_RELEASE=True)
    def test_verify_before_release_paths(self):
        order = self._paid_order(eligible=True)
        payout = ensure_seller_payout_for_order(order)
        Order.objects.filter(pk=order.pk).update(payout_status='eligible')
        WalletTransaction.objects.filter(seller_payout=payout).update(status=WalletTransaction.Status.PENDING)
        UserWallet.objects.filter(user=self.seller).update(
            locked_balance=Decimal('100.00'), available_balance=Decimal('0.00')
        )
        # API error -> skipped, nothing released
        with patch(API_PATH, return_value={'ok': False, 'found': False, 'error': 'timeout'}):
            self.assertEqual(release_eligible_wallet_payouts(seller=self.seller), 0)
        # API says refunded -> refund handler runs, no release
        with patch(API_PATH, return_value=_api_result('refunded')), \
                patch('users.notifications.notify_staff_payment_alert'):
            self.assertEqual(release_eligible_wallet_payouts(seller=self.seller), 0)
        order.refresh_from_db()
        self.assertEqual(order.status, 'refunded')

    @override_settings(PAYME_VERIFY_BEFORE_RELEASE=True)
    def test_verify_before_release_completed_releases(self):
        order = self._paid_order(eligible=True)
        payout = ensure_seller_payout_for_order(order)
        Order.objects.filter(pk=order.pk).update(payout_status='eligible')
        WalletTransaction.objects.filter(seller_payout=payout).update(status=WalletTransaction.Status.PENDING)
        UserWallet.objects.filter(user=self.seller).update(
            locked_balance=Decimal('100.00'), available_balance=Decimal('0.00')
        )
        with patch(API_PATH, return_value=_api_result('completed')):
            self.assertEqual(release_eligible_wallet_payouts(seller=self.seller), 1)


class WalletSummaryTests(_Base):
    def test_disputed_and_refunded_credits_not_available_or_pending(self):
        from users.payout_views import _wallet_summary_for_seller
        o1 = self._paid_order(eligible=True, sale_id='S-1')
        ensure_seller_payout_for_order(o1)
        o2 = self._paid_order(sale_id='S-2')
        ensure_seller_payout_for_order(o2)
        before = _wallet_summary_for_seller(self.seller)
        self.assertEqual(before['available_funds'], '100.00')
        self.assertEqual(before['pending_funds'], '100.00')
        Order.objects.filter(pk=o1.pk).update(dispute_open=True)
        Order.objects.filter(pk=o2.pk).update(status='refunded')
        after = _wallet_summary_for_seller(self.seller)
        self.assertEqual(after['available_funds'], '0.00')
        self.assertEqual(after['pending_funds'], '0.00')


class DisputePayoutBlockTests(_Base):
    def test_open_dispute_blocks_mark_paid_even_for_superuser(self):
        order = self._paid_order(eligible=True)
        payout = ensure_seller_payout_for_order(order)
        Order.objects.filter(pk=order.pk).update(dispute_open=True)
        with self.assertRaises(ValidationError):
            mark_seller_payout_paid(payout, acting_user=self.admin)
        payout.refresh_from_db()
        self.assertEqual(payout.payout_status, SellerPayout.PayoutStatus.PENDING)
        # cleared dispute -> payout goes through
        Order.objects.filter(pk=order.pk).update(dispute_open=False)
        mark_seller_payout_paid(payout, acting_user=self.admin)
        payout.refresh_from_db()
        self.assertEqual(payout.payout_status, SellerPayout.PayoutStatus.TRANSFERRED)

    def test_open_dispute_blocks_wallet_release(self):
        order = self._paid_order()
        ensure_seller_payout_for_order(order)
        Order.objects.filter(pk=order.pk).update(
            dispute_open=True, payout_status='eligible', payout_eligible_date=timezone.now() - timedelta(hours=1)
        )
        self.assertEqual(release_eligible_wallet_payouts(seller=self.seller), 0)

    def test_superuser_bypass_is_logged(self):
        order = self._paid_order()
        payout = ensure_seller_payout_for_order(order)
        with self.assertLogs('wallets.services', level='WARNING') as cm:
            mark_seller_payout_paid(payout, acting_user=self.admin)
        self.assertTrue(any('Superuser escrow bypass' in m and str(payout.pk) in m for m in cm.output))

    def test_admin_cancel_reverses_wallet_credit_once(self):
        order = self._paid_order()
        payout = ensure_seller_payout_for_order(order)
        cancel_seller_payout(payout, reason='t', acting_user=self.admin)
        cancel_seller_payout(payout, reason='t', acting_user=self.admin)
        wallet = UserWallet.objects.get(user=self.seller)
        self.assertEqual(wallet.locked_balance, Decimal('0.00'))
        payout.refresh_from_db()
        self.assertEqual(payout.payout_status, SellerPayout.PayoutStatus.CANCELLED)
        with self.assertRaises(ValidationError):
            mark_seller_payout_paid(payout, acting_user=self.admin)

    def test_cancel_transferred_payout_refuses(self):
        order = self._paid_order(eligible=True)
        payout = ensure_seller_payout_for_order(order)
        mark_seller_payout_paid(payout, acting_user=self.admin)
        with self.assertRaises(ValidationError):
            cancel_seller_payout(payout)


class OrphanPaidOrderTests(_Base):
    def test_command_lists_paid_orders_without_payout(self):
        good = self._paid_order(sale_id='OK-1')
        ensure_seller_payout_for_order(good)
        with self.assertLogs('users.payout_ledger', level='ERROR'):
            orphan = Order.objects.create(
                user=self.buyer, ticket=None, status='paid', total_amount=Decimal('50.00'),
                total_paid_by_buyer=Decimal('50.00'), quantity=1, event_name='Orphan Show',
            )
        out = StringIO()
        call_command('check_orphan_paid_orders', stdout=out)
        text = out.getvalue()
        self.assertIn(f'order #{orphan.pk}', text)
        self.assertNotIn(f'order #{good.pk} ', text)
        self.assertEqual(SellerPayout.objects.filter(order=orphan).count(), 0)  # read-only

    def test_command_clean(self):
        out = StringIO()
        call_command('check_orphan_paid_orders', stdout=out)
        self.assertIn('No paid orders without a payout', out.getvalue())


@override_settings(DEBUG=False, SECRET_KEY='rf-checkout-secret')
class CheckoutStockRollbackTests(TestCase):
    def setUp(self):
        self.api = APIClient()
        seller = User.objects.create_user(username='ck_seller', email='ck_s@test.invalid', password='x', role='seller')
        self.buyer = User.objects.create_user(
            username='ck_buyer', email='ck_b@test.invalid', password='x', role='buyer',
            first_name='B', phone_number='0501111111',
        )
        event = Event.objects.create(
            name='CK Event', artist=Artist.objects.create(name='CK Artist'),
            date=timezone.now() + timedelta(days=12), venue='מקום', city='Tel Aviv', country='US', category='concert',
        )
        self.ticket = Ticket.objects.create(
            seller=seller, event=event, event_name=event.name, event_date=event.date, venue=event.venue,
            original_price=Decimal('100.00'), asking_price=Decimal('100.00'), status='active',
            available_quantity=4, split_type='any',
        )
        self.total = expected_buy_now_total(self.ticket.asking_price, 2)

    def _post(self, **extra):
        body = {
            'ticket': self.ticket.pk, 'quantity': 2, 'total_amount': str(self.total), 'accepted_terms': True,
            **extra,
        }
        return self.api.post('/api/users/orders/', body, format='json')

    def test_double_submit_does_not_decrement_stock_twice(self):
        self.api.force_authenticate(self.buyer)
        r1 = self._post()
        self.assertIn(r1.status_code, (200, 201), r1.content)
        self.ticket.refresh_from_db()
        after_first = self.ticket.available_quantity
        self.assertEqual(after_first, 2)
        r2 = self._post()
        self.assertIn(r2.status_code, (200, 201), r2.content)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.available_quantity, after_first)
        self.assertEqual(Order.objects.filter(user=self.buyer).count(), 1)

    def test_error_after_reservation_restores_stock(self):
        self.api.force_authenticate(self.buyer)
        res = self._post(coupon_code='NO-SUCH-COUPON')
        self.assertEqual(res.status_code, 400, res.content)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.available_quantity, 4)
        self.assertEqual(Order.objects.count(), 0)
