"""Payment-fix regression tests (B1, B2, B5, B8, B12, B13, S4, S17, S18)."""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from users.models import Artist, Event, Order, Ticket
from users.payments import finalize_pending_order_to_paid

User = get_user_model()


class _Base(TestCase):
    def setUp(self):
        self.seller = User.objects.create_user(username='w1_seller', email='w1s@example.test', password='x', role='seller')
        self.buyer = User.objects.create_user(username='w1_buyer', email='w1b@example.test', password='x')
        artist = Artist.objects.create(name='W1 Artist')
        self.event = Event.objects.create(
            artist=artist, name='W1 Show', date=timezone.now() + timedelta(days=10),
            venue='V', city='Tel Aviv', country='IL',
        )
        self.ticket = Ticket.objects.create(
            seller=self.seller, event=self.event, original_price=Decimal('100'), asking_price=Decimal('100'),
            status='reserved', available_quantity=1, reserved_by=self.buyer, reserved_at=timezone.now(),
        )
        self.order = Order.objects.create(
            user=self.buyer, ticket=self.ticket, quantity=1, total_amount=Decimal('115.00'),
            status='pending_payment', ticket_ids=[self.ticket.pk], event_name=self.event.name,
        )


class B1PricingFrozenAtFinalizeTests(_Base):
    def test_price_change_after_order_creation_does_not_change_payout(self):
        from users.views import _apply_order_pricing_fields

        _apply_order_pricing_fields(self.order, None, self.ticket, 1)
        self.order.refresh_from_db()
        net_before = self.order.net_seller_revenue
        final_before = self.order.final_negotiated_price
        self.assertEqual(final_before, Decimal('100.00'))

        Ticket.objects.filter(pk=self.ticket.pk).update(asking_price=Decimal('300'))
        ok, err = finalize_pending_order_to_paid(self.order.pk, source='payme_webhook')
        self.assertTrue(ok, err)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, 'paid')
        self.assertEqual(self.order.net_seller_revenue, net_before)
        self.assertEqual(self.order.final_negotiated_price, final_before)
        self.assertEqual(self.order.total_paid_by_buyer, Decimal('115.00'))
        self.assertIn(self.order.payout_status, ('locked', 'eligible'))


class B2AmountMismatchTests(_Base):
    def setUp(self):
        super().setUp()
        Order.objects.filter(pk=self.order.pk).update(
            payme_transaction_id='W1-SALE-1', payme_status='initialized',
            total_paid_by_buyer=Decimal('115.00'),
        )
        self.order.refresh_from_db()

    def test_status_poll_amount_mismatch_flags_needs_refund_and_alerts(self):
        from unittest.mock import patch

        from users.payments import reconcile_pending_payme_order_via_api

        confirmed = {
            'ok': True, 'found': True, 'status': 'success',
            'raw': {'sale_status': 'completed', 'sale_price': 100},
        }
        with patch('services.payme_service.confirm_payme_sale_status', return_value=confirmed), \
                patch('users.notifications.notify_late_payment_needs_refund') as notify:
            reconcile_pending_payme_order_via_api(self.order)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, 'needs_refund')
        self.assertIn('amount_mismatch', self.order.needs_refund_reason)
        notify.assert_called_once()
        self.ticket.refresh_from_db()
        self.assertNotEqual(self.ticket.status, 'active')
