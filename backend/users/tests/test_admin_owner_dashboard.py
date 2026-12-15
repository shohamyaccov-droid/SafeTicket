"""Owner dashboard on the Django admin home page."""
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from users.admin_dashboard import build_owner_dashboard
from users.models import Artist, ContactMessage, Event, Order, Ticket

User = get_user_model()

_TEST_STORAGES = {
    **settings.STORAGES,
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
}


class OwnerDashboardTests(TestCase):
    def _event(self, days=10, **kw):
        artist = Artist.objects.create(name=f'Dash Artist {Event.objects.count()}')
        return Event.objects.create(
            artist=artist, name=kw.get('name', 'Dash Show'),
            date=timezone.now() + timedelta(days=days), venue='Arena', city='TLV', country='IL',
        )

    def test_empty_db_flags_no_events(self):
        data = build_owner_dashboard()['owner_dashboard']
        self.assertEqual(data['upcoming_count'], 0)
        self.assertEqual(data['sales']['today']['count'], 0)
        self.assertTrue(any('אין אף אירוע' in a['text'] for a in data['alerts']))

    def test_counts_sales_disputes_contacts_and_empty_events(self):
        seller = User.objects.create_user(username='ds', email='ds@example.com', password='x', role='seller')
        buyer = User.objects.create_user(username='db', email='db@example.com', password='x')
        ev = self._event(name='With tickets')
        self._event(name='Without tickets')
        t = Ticket.objects.create(
            seller=seller, event=ev, original_price=Decimal('100'), asking_price=Decimal('100'),
            status='active', available_quantity=1,
        )
        Order.objects.create(
            user=buyer, ticket=t, ticket_ids=[t.id], status='paid', total_amount=Decimal('110'),
            currency='ILS', quantity=1, platform_net_fee=Decimal('10'), dispute_open=True,
        )
        ContactMessage.objects.create(name='n', email='n@example.com', message='hi')

        data = build_owner_dashboard()['owner_dashboard']
        self.assertEqual(data['sales']['today']['count'], 1)
        self.assertEqual(data['sales']['today']['gmv'], Decimal('110'))
        self.assertEqual(data['sales']['month']['fees'], Decimal('10'))
        self.assertEqual(data['upcoming_count'], 2)
        names = [e['name'] for e in data['upcoming_without_tickets']]
        self.assertEqual(names, ['Without tickets'])
        texts = ' | '.join(a['text'] for a in data['alerts'])
        self.assertIn('במחלוקת', texts)
        self.assertIn('צור קשר', texts)
        self.assertNotIn('אין אף אירוע', texts)

    @override_settings(STORAGES=_TEST_STORAGES)
    def test_admin_index_renders_dashboard_for_staff(self):
        admin_user = User.objects.create_superuser(username='boss', email='boss@example.com', password='x')
        self.client.force_login(admin_user)
        resp = self.client.get(reverse('admin:index'))
        self.assertEqual(resp.status_code, 200)
        body = resp.content.decode()
        self.assertIn('לוח בקרה — TradeTix', body)
        self.assertIn('הוספת אירוע', body)
        # stock app list still present below the dashboard
        self.assertIn('app-list', body)

    def test_admin_index_requires_login(self):
        resp = self.client.get(reverse('admin:index'))
        self.assertIn(resp.status_code, (302, 404))
        self.assertNotIn('לוח בקרה — TradeTix', resp.content.decode(errors='ignore'))
