"""Admin cancel of paid orders, event-status payout block, event-cancel admin action."""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from django.contrib.admin.sites import AdminSite
from django.contrib.auth import get_user_model
from django.contrib.messages.storage.fallback import FallbackStorage
from django.core.exceptions import ValidationError
from django.test import RequestFactory, TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from users.admin import EventAdmin
from users.models import Event, Order, SellerBonusCampaign, SellerPayout, Ticket
from users.payments import (
    CLAWBACK_MARKER,
    finalize_pending_order_to_paid,
    webhook_should_finalize_success,
    webhook_success_requires_reclaim,
)
from users.payout_ledger import ensure_seller_payout_for_order
from wallets.models import UserWallet, WalletTransaction
from wallets.services import mark_seller_payout_paid, release_eligible_wallet_payouts

User = get_user_model()


class _Base(TestCase):
    def setUp(self):
        campaign = SellerBonusCampaign.load()
        campaign.is_active = False
        campaign.save(update_fields=['is_active', 'updated_at'])
        self.seller = User.objects.create_user(username='ms_seller', email='ms_s@test.invalid', password='x', role='seller')
        self.buyer = User.objects.create_user(username='ms_buyer', email='ms_b@test.invalid', password='x')
        self.admin = User.objects.create_user(
            username='ms_admin', email='ms_a@test.invalid', password='x', is_staff=True, is_superuser=True
        )

    def _event(self, *, past=False):
        date = timezone.now() - timedelta(hours=37) if past else timezone.now() + timedelta(days=30)
        return Event.objects.create(name='MS Event', date=date, venue='V', city='Tel Aviv', country='IL')

    def _paid_order(self, event, *, eligible=False):
        ticket = Ticket.objects.create(
            seller=self.seller, event=event, event_name=event.name, event_date=event.date, venue=event.venue,
            original_price=Decimal('100.00'), asking_price=Decimal('100.00'), status='sold', available_quantity=0,
        )
        return Order.objects.create(
            user=self.buyer, ticket=ticket, ticket_ids=[ticket.pk], status='paid',
            total_amount=Decimal('115.00'), total_paid_by_buyer=Decimal('115.00'),
            final_negotiated_price=Decimal('100.00'), buyer_service_fee=Decimal('15.00'),
            seller_service_fee=Decimal('0.00'), net_seller_revenue=Decimal('100.00'), quantity=1,
            event_name=event.name, payout_status='eligible' if eligible else 'locked',
            payme_transaction_id='MS-SALE-%s' % ticket.pk,
            payout_eligible_date=timezone.now() - timedelta(hours=1) if eligible else timezone.now() + timedelta(days=5),
        )


class AdminCancelOrderTests(_Base):
    def setUp(self):
        super().setUp()
        self.client = APIClient()
        self.client.force_authenticate(self.admin)
        self.event = self._event()

    def _cancel(self, order):
        return self.client.post(f'/api/users/admin/orders/{order.pk}/cancel/', {}, format='json')

    def test_paid_order_cancel_cancels_payout_and_needs_refund(self):
        order = self._paid_order(self.event)
        payout = ensure_seller_payout_for_order(order)
        self.assertEqual(UserWallet.objects.get(user=self.seller).locked_balance, Decimal('100.00'))
        resp = self._cancel(order)
        self.assertEqual(resp.status_code, 200, resp.data)
        order.refresh_from_db()
        payout.refresh_from_db()
        self.assertEqual(order.status, 'needs_refund')
        self.assertIsNotNone(order.needs_refund_at)
        self.assertIn('admin_cancel', order.needs_refund_reason)
        self.assertEqual(payout.payout_status, SellerPayout.PayoutStatus.CANCELLED)
        self.assertEqual(UserWallet.objects.get(user=self.seller).locked_balance, Decimal('0.00'))
        self.assertEqual(resp.data['order']['status'], 'needs_refund')

    def test_paid_order_cancel_does_not_relist_ticket_and_releases_coupon(self):
        from unittest.mock import patch

        order = self._paid_order(self.event)
        ensure_seller_payout_for_order(order)
        with patch('users.payments._release_refunded_order_promos', return_value='') as promos:
            resp = self._cancel(order)
        self.assertEqual(resp.status_code, 200, resp.data)
        promos.assert_called_once()
        order.refresh_from_db()
        ticket = Ticket.objects.get(pk=order.ticket_id)
        self.assertNotEqual(ticket.status, 'active')
        self.assertEqual(ticket.status, 'rejected')
        self.assertEqual(ticket.available_quantity, 0)

    def test_transferred_payout_marks_clawback(self):
        event = self._event(past=True)
        order = self._paid_order(event, eligible=True)
        payout = ensure_seller_payout_for_order(order)
        mark_seller_payout_paid(payout, acting_user=self.admin)
        resp = self._cancel(order)
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertIn('clawback', resp.data['message'])
        order.refresh_from_db()
        payout.refresh_from_db()
        self.assertEqual(order.status, 'needs_refund')
        self.assertIn(CLAWBACK_MARKER, order.needs_refund_reason)
        self.assertEqual(payout.payout_status, SellerPayout.PayoutStatus.TRANSFERRED)

    def test_webhook_cannot_revive_cancelled_paid_order(self):
        order = self._paid_order(self.event)
        ensure_seller_payout_for_order(order)
        self._cancel(order)
        order.refresh_from_db()
        self.assertFalse(webhook_should_finalize_success(order.status))
        self.assertFalse(webhook_success_requires_reclaim(order.status))
        for kwargs in ({'psp_confirmed': True}, {'force_reclaim': True, 'psp_confirmed': True}):
            ok, err = finalize_pending_order_to_paid(order.pk, source='webhook', **kwargs)
            self.assertFalse(ok)
            self.assertEqual(err, 'order_not_pending')
        order.refresh_from_db()
        self.assertEqual(order.status, 'needs_refund')

    def test_pending_payment_order_still_cancelled(self):
        ticket = Ticket.objects.create(
            seller=self.seller, event=self.event, event_name=self.event.name, event_date=self.event.date,
            venue=self.event.venue, original_price=Decimal('100.00'), asking_price=Decimal('100.00'),
            status='reserved', available_quantity=0,
        )
        order = Order.objects.create(
            user=self.buyer, ticket=ticket, ticket_ids=[ticket.pk], status='pending_payment',
            total_amount=Decimal('115.00'), quantity=1, event_name=self.event.name,
        )
        resp = self._cancel(order)
        self.assertEqual(resp.status_code, 200, resp.data)
        order.refresh_from_db()
        self.assertEqual(order.status, 'cancelled')
        self.assertEqual(order.needs_refund_reason or '', '')


class EventStatusBlocksPayoutTests(_Base):
    def _setup(self, status_value):
        event = self._event(past=True)
        order = self._paid_order(event, eligible=True)
        payout = ensure_seller_payout_for_order(order)
        WalletTransaction.objects.filter(seller_payout=payout).update(status=WalletTransaction.Status.PENDING)
        UserWallet.objects.filter(user=self.seller).update(
            locked_balance=Decimal('100.00'), available_balance=Decimal('0.00')
        )
        Event.objects.filter(pk=event.pk).update(status=status_value)
        return payout

    def test_release_skipped_for_cancelled_event(self):
        payout = self._setup('בוטל')
        self.assertEqual(release_eligible_wallet_payouts(seller=self.seller), 0)
        wallet = UserWallet.objects.get(user=self.seller)
        self.assertEqual(wallet.available_balance, Decimal('0.00'))
        self.assertEqual(wallet.locked_balance, Decimal('100.00'))
        payout.refresh_from_db()
        self.assertEqual(payout.payout_status, SellerPayout.PayoutStatus.PENDING)

    def test_release_works_for_active_event(self):
        self._setup('פעיל')
        self.assertEqual(release_eligible_wallet_payouts(seller=self.seller), 1)

    def test_release_works_for_sold_out_event(self):
        # 'סולד אאוט' is a normal live status: best-selling events must still pay sellers.
        self._setup('סולד אאוט')
        self.assertEqual(release_eligible_wallet_payouts(seller=self.seller), 1)

    def test_mark_paid_refused_even_for_superuser(self):
        for status_value in ('בוטל', 'נדחה'):
            payout = self._setup(status_value)
            with self.assertRaises(ValidationError):
                mark_seller_payout_paid(payout, acting_user=self.admin)
            payout.refresh_from_db()
            self.assertEqual(payout.payout_status, SellerPayout.PayoutStatus.PENDING)
            SellerPayout.objects.all().delete()
            Order.objects.all().delete()


class CancelEventAdminActionTests(_Base):
    def _run(self, qs):
        request = RequestFactory().post('/admin/users/event/')
        request.user = self.admin
        setattr(request, 'session', {})
        setattr(request, '_messages', FallbackStorage(request))
        EventAdmin(Event, AdminSite()).cancel_event_and_freeze_payouts(request, qs)

    def test_action_cancels_event_orders_and_payouts(self):
        event = self._event()
        order = self._paid_order(event)
        payout = ensure_seller_payout_for_order(order)
        self._run(Event.objects.filter(pk=event.pk))
        event.refresh_from_db()
        order.refresh_from_db()
        payout.refresh_from_db()
        self.assertEqual(event.status, 'בוטל')
        self.assertEqual(order.status, 'needs_refund')
        self.assertTrue(order.dispute_open)
        self.assertIn('event_cancelled', order.needs_refund_reason)
        self.assertIsNotNone(order.needs_refund_at)
        self.assertEqual(payout.payout_status, SellerPayout.PayoutStatus.CANCELLED)
        self.assertEqual(UserWallet.objects.get(user=self.seller).locked_balance, Decimal('0.00'))
        # Idempotent re-run.
        self._run(Event.objects.filter(pk=event.pk))
        order.refresh_from_db()
        self.assertEqual(order.status, 'needs_refund')

    def test_action_delists_unsold_tickets(self):
        event = self._event()
        listing = Ticket.objects.create(
            seller=self.seller, event=event, original_price=Decimal('100'), asking_price=Decimal('100'),
            status='active', available_quantity=2,
        )
        held = Ticket.objects.create(
            seller=self.seller, event=event, original_price=Decimal('100'), asking_price=Decimal('100'),
            status='reserved', available_quantity=1,
        )
        self._run(Event.objects.filter(pk=event.pk))
        listing.refresh_from_db()
        held.refresh_from_db()
        self.assertEqual(listing.status, 'rejected')
        self.assertEqual(held.status, 'rejected')

    def test_action_marks_clawback_for_transferred_payout(self):
        event = self._event(past=True)
        order = self._paid_order(event, eligible=True)
        payout = ensure_seller_payout_for_order(order)
        mark_seller_payout_paid(payout, acting_user=self.admin)
        self._run(Event.objects.filter(pk=event.pk))
        order.refresh_from_db()
        payout.refresh_from_db()
        self.assertIn(CLAWBACK_MARKER, order.needs_refund_reason)
        self.assertEqual(payout.payout_status, SellerPayout.PayoutStatus.TRANSFERRED)
