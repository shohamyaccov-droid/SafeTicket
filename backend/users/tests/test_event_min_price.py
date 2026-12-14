"""min_price / min_price_with_fee on event list + detail APIs."""
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from users.models import Event, Ticket
from users.pricing import buyer_charge_from_base_amount

User = get_user_model()


@override_settings(DEBUG=True, SECRET_KEY='test-secret-key-for-local')
class EventMinPriceApiTests(APITestCase):
    def setUp(self):
        self.api = APIClient()
        self.seller = User.objects.create_user(
            username='minprice_seller', email='mp@example.com', password='x12345678'
        )
        self.empty = self._event('Empty Show', 5)
        self.priced = self._event('Priced Show', 6)

    def _event(self, name, days):
        return Event.objects.create(
            name=name,
            date=timezone.now() + timedelta(days=days),
            venue='היכל מנורה מבטחים',
            city='Tel Aviv',
            country='IL',
            category='concert',
            status='פעיל',
        )

    def _ticket(self, event, price, qty=1, status='active'):
        return Ticket.objects.create(
            seller=self.seller,
            event=event,
            original_price=Decimal(price),
            asking_price=Decimal(price),
            available_quantity=qty,
            status=status,
        )

    def _list_row(self, event):
        resp = self.api.get('/api/users/events/')
        self.assertEqual(resp.status_code, 200)
        data = resp.data['results'] if isinstance(resp.data, dict) else resp.data
        return next(r for r in data if r['id'] == event.id)

    def test_no_tickets_is_null(self):
        row = self._list_row(self.empty)
        self.assertIsNone(row['min_price'])
        self.assertIsNone(row['min_price_with_fee'])
        detail = self.api.get(f'/api/users/events/{self.empty.id}/')
        self.assertIsNone(detail.data['min_price'])
        self.assertIsNone(detail.data['min_price_with_fee'])

    def test_two_tickets_min_with_fee(self):
        self._ticket(self.priced, '250.00')
        self._ticket(self.priced, '180.00')
        expected_total = str(buyer_charge_from_base_amount(Decimal('180.00'))[2])
        row = self._list_row(self.priced)
        self.assertEqual(row['min_price'], '180.00')
        self.assertEqual(row['min_price_with_fee'], expected_total)
        detail = self.api.get(f'/api/users/events/{self.priced.id}/')
        self.assertEqual(detail.data['min_price'], '180.00')
        self.assertEqual(detail.data['min_price_with_fee'], expected_total)

    def test_unavailable_tickets_ignored(self):
        self._ticket(self.priced, '50.00', status='sold')
        self._ticket(self.priced, '60.00', qty=0)
        self._ticket(self.priced, '300.00')
        self.assertEqual(self._list_row(self.priced)['min_price'], '300.00')
