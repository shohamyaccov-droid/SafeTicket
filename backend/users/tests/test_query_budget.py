"""Bounded query counts: seller dashboard, events?for_sell=1, and abandoned-cart cleanup throttle."""
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from users.models import Event, Ticket, Venue, VenueSection

User = get_user_model()


@override_settings(DEBUG=True, SECRET_KEY='test-secret-key-for-local')
class QueryBudgetTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.api = APIClient()
        self.seller = User.objects.create_user(
            username='qb_seller', email='qb@example.com', password='x12345678'
        )
        self.venue = Venue.objects.create(name='QB Hall')
        self.section = VenueSection.objects.create(venue=self.venue, name='Gate A')

    def _event(self, name, days):
        return Event.objects.create(
            name=name,
            date=timezone.now() + timedelta(days=days),
            venue='QB Hall',
            venue_place=self.venue,
            city='Tel Aviv',
            country='IL',
            category='concert',
            status='פעיל',
        )

    def _ticket(self, event, price, qty=1, status='active', section=None):
        return Ticket.objects.create(
            seller=self.seller,
            event=event,
            original_price=Decimal(price),
            asking_price=Decimal(price),
            available_quantity=qty,
            status=status,
            venue_section=section,
        )

    def test_seller_dashboard_query_count_is_bounded(self):
        event = self._event('Dash Show', 5)
        for i in range(20):
            self._ticket(event, 100 + i, section=self.section)
        self.api.force_authenticate(self.seller)
        with CaptureQueriesContext(connection) as ctx:
            resp = self.api.get('/api/users/dashboard/')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.data['listings']['active']), 20)
        self.assertLessEqual(len(ctx), 15, [q['sql'][:120] for q in ctx.captured_queries])

    def test_for_sell_events_bounded_and_values_correct(self):
        events = [self._event(f'Sell Show {i}', 5 + i) for i in range(10)]
        self._ticket(events[0], 100, qty=3)
        self._ticket(events[0], 80, qty=2)
        self._ticket(events[0], 10, qty=1, status='sold')
        self._ticket(events[1], 250, qty=4)
        with CaptureQueriesContext(connection) as ctx:
            resp = self.api.get('/api/users/events/?for_sell=1')
        self.assertEqual(resp.status_code, 200)
        data = resp.data['results'] if isinstance(resp.data, dict) else resp.data
        rows = {r['id']: r for r in data}
        self.assertEqual(len(rows), 10)
        self.assertEqual(rows[events[0].id]['tickets_count'], 5)
        self.assertEqual(rows[events[0].id]['min_price'], '80.00')
        self.assertEqual(rows[events[1].id]['tickets_count'], 4)
        self.assertEqual(rows[events[1].id]['min_price'], '250.00')
        self.assertEqual(rows[events[2].id]['tickets_count'], 0)
        self.assertIsNone(rows[events[2].id]['min_price'])
        # Order unchanged: by date, not by stock.
        self.assertEqual([r['id'] for r in data], [e.id for e in events])
        self.assertLessEqual(len(ctx), 12, [q['sql'][:120] for q in ctx.captured_queries])

    def test_ticket_list_releases_abandoned_carts_once_per_window(self):
        with mock.patch('users.views.release_abandoned_carts') as rel:
            self.assertEqual(self.api.get('/api/users/tickets/').status_code, 200)
            self.assertEqual(self.api.get('/api/users/tickets/').status_code, 200)
        self.assertEqual(rel.call_count, 1)


@override_settings(DEBUG=True, SECRET_KEY='test-secret-key-for-local')
class ProtectedDeletesTests(APITestCase):
    def setUp(self):
        self.seller = User.objects.create_user(username='pd_seller', email='pd@example.com', password='x12345678')
        self.buyer = User.objects.create_user(username='pd_buyer', email='pdb@example.com', password='x12345678')
        self.event = Event.objects.create(
            name='PD Show', date=timezone.now() + timedelta(days=5), venue='V', city='TLV',
            country='IL', category='concert', status='פעיל',
        )
        self.ticket = Ticket.objects.create(
            seller=self.seller, event=self.event, original_price=Decimal('100'),
            asking_price=Decimal('100'), available_quantity=1, status='active',
        )
        from users.models import Offer
        self.offer = Offer.objects.create(
            buyer=self.buyer, ticket=self.ticket, amount=Decimal('90'),
            expires_at=timezone.now() + timedelta(hours=1),
        )

    def test_parents_are_protected_from_cascade(self):
        from django.db.models import ProtectedError
        with self.assertRaises(ProtectedError):
            self.event.delete()
        with self.assertRaises(ProtectedError):
            self.ticket.delete()
        with self.assertRaises(ProtectedError):
            self.seller.delete()
        with self.assertRaises(ProtectedError):
            self.buyer.delete()

    def test_cleanup_helpers_delete_children_first(self):
        from users.catalog_cleanup import delete_events
        from users.models import Offer
        delete_events(Event.objects.filter(pk=self.event.pk))
        self.assertFalse(Event.objects.filter(pk=self.event.pk).exists())
        self.assertFalse(Ticket.objects.filter(pk=self.ticket.pk).exists())
        self.assertFalse(Offer.objects.filter(pk=self.offer.pk).exists())

    def test_seller_can_still_delete_listing_with_offers(self):
        api = APIClient()
        api.force_authenticate(self.seller)
        resp = api.delete(f'/api/users/tickets/{self.ticket.pk}/')
        self.assertEqual(resp.status_code, 204)
        self.assertFalse(Ticket.objects.filter(pk=self.ticket.pk).exists())
