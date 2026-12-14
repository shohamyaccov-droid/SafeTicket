"""A rejected guest checkout (wrong amount etc.) must not leave stock reserved/decremented."""
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from users.models import Artist, Event, Order, Ticket, User
from users.pricing import expected_buy_now_total


class GuestCheckoutRollbackTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        seller = User.objects.create_user(
            username='rb_seller', email='rb_seller@example.test', password='pass-12345', role='seller'
        )
        event = Event.objects.create(
            name='Rollback Event', artist=Artist.objects.create(name='Rollback Artist'),
            date=timezone.now() + timezone.timedelta(days=30), venue='Arena', city='Tel Aviv', country='IL',
        )
        self.ticket = Ticket.objects.create(
            seller=seller, event=event, event_name=event.name, event_date=event.date, venue=event.venue,
            original_price=Decimal('100.00'), asking_price=Decimal('100.00'), available_quantity=4,
            status='active', verification_status='מאומת', pdf_file='tickets/rb.pdf',
        )

    def _post(self, qty, total):
        return self.client.post('/api/users/orders/guest/', {
            'guest_email': 'rb_guest@example.test', 'guest_phone': '0501234567',
            'ticket_id': self.ticket.id, 'quantity': qty, 'total_amount': str(total),
            'accepted_terms': True, 'event_name': 'x',
        }, format='json')

    def test_wrong_amount_does_not_consume_stock(self):
        for _ in range(3):
            res = self._post(2, '1.00')
            self.assertEqual(res.status_code, 400, res.data)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.available_quantity, 4)
        self.assertEqual(self.ticket.status, 'active')
        self.assertFalse(Order.objects.exists())

    def test_correct_amount_still_holds_stock(self):
        res = self._post(2, expected_buy_now_total(Decimal('100.00'), 2))
        self.assertIn(res.status_code, (200, 201), res.data)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.available_quantity, 2)
        self.assertEqual(Order.objects.count(), 1)
