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


@override_settings(**{**PAYME_IPN_TEST_SETTINGS, 'DEBUG': True, 'PAYME_IS_SANDBOX': True})
class RefundWebhookTests(_Base):
    def _fire(self, order, notify_type='refund'):
        request, _signed, _body = payme_ipn_json_request(
            {
                'merchant_order_id': str(order.id),
                'payme_sale_id': order.payme_transaction_id,
                'transaction_id': order.payme_transaction_id,
                'notify_type': notify_type,
            }
        )
        return payme_webhook(request)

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
