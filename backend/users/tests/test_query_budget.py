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
