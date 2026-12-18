"""Payments-review follow-ups: one-shot bonus release, resolvable money alerts, refund-review block,
admin cancel not touching another buyer's cart hold."""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from users.models import Artist, Event, Order, SellerBonusCampaign, SellerPayout, Ticket
from users.payments import (
    STAFF_RESOLVED_MARKER,
    _release_refunded_order_promos,
    unresolved_money_markers,
)
from users.views import _ticket_held_by_someone_else

User = get_user_model()


class _Base(TestCase):
    def setUp(self):
        self.seller = User.objects.create_user(username='w2_seller', email='w2s@example.test', password='x', role='seller')
        self.buyer = User.objects.create_user(username='w2_buyer', email='w2b@example.test', password='x')
        self.other = User.objects.create_user(username='w2_other', email='w2o@example.test', password='x')
        artist = Artist.objects.create(name='W2 Artist')
        self.event = Event.objects.create(
            artist=artist, name='W2 Show', date=timezone.now() + timedelta(days=10),
            venue='V', city='Tel Aviv', country='IL',
        )
        self.ticket = Ticket.objects.create(
            seller=self.seller, event=self.event, original_price=Decimal('100'), asking_price=Decimal('100'),
            status='sold', available_quantity=0,
        )
        self.order = Order.objects.create(
            user=self.buyer, ticket=self.ticket, quantity=1, total_amount=Decimal('107.00'),
            status='needs_refund', ticket_ids=[self.ticket.pk], event_name=self.event.name,
        )


class BonusSlotReleasedOnceTests(_Base):
    def test_second_release_does_not_decrement_campaign_again(self):
        campaign = SellerBonusCampaign.load()
        campaign.claimed_sales_count = 5
        campaign.save()
        payout = SimpleNamespace(
            payout_status=SellerPayout.PayoutStatus.CANCELLED, seller_bonus_amount=Decimal('20.00'),
        )
        _release_refunded_order_promos(self.order, payout)  # admin cancel
        order = Order.objects.get(pk=self.order.pk)
        _release_refunded_order_promos(order, payout)  # later PayMe refund webhook
        campaign.refresh_from_db()
        self.assertEqual(campaign.claimed_sales_count, 4)
        self.assertIn('bonus_slot_released', Order.objects.get(pk=self.order.pk).needs_refund_reason)


class MoneyMarkerResolutionTests(TestCase):
    def test_markers_before_staff_resolved_are_handled(self):
        self.assertEqual(unresolved_money_markers(''), set())
        self.assertEqual(unresolved_money_markers(None), set())
        reason = 'duplicate_charge sale=S1; clawback_required payout=3 transferred'
        self.assertEqual(unresolved_money_markers(reason), {'duplicate_charge', 'clawback_required'})
        self.assertEqual(unresolved_money_markers(f'{reason}; {STAFF_RESOLVED_MARKER}'), set())
        later = f'{reason}; {STAFF_RESOLVED_MARKER}; partial_refund_review amount=10'
        self.assertEqual(unresolved_money_markers(later), {'partial_refund_review'})


class HeldByOtherBuyerTests(_Base):
    def test_hold_owner_detection(self):
        t = SimpleNamespace(reserved_by_id=self.other.pk, reservation_email=None)
        self.assertTrue(_ticket_held_by_someone_else(t, self.order))
        t = SimpleNamespace(reserved_by_id=self.buyer.pk, reservation_email=None)
        self.assertFalse(_ticket_held_by_someone_else(t, self.order))
        guest_order = SimpleNamespace(user_id=None, guest_email='Guest@Example.test')
        t = SimpleNamespace(reserved_by_id=None, reservation_email='guest@example.test')
        self.assertFalse(_ticket_held_by_someone_else(t, guest_order))
        t = SimpleNamespace(reserved_by_id=None, reservation_email='someone@else.test')
        self.assertTrue(_ticket_held_by_someone_else(t, guest_order))
        t = SimpleNamespace(reserved_by_id=None, reservation_email='')
        self.assertFalse(_ticket_held_by_someone_else(t, guest_order))
