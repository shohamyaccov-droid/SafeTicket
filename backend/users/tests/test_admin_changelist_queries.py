"""Admin changelists must not run per-row queries for FK columns."""
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from users.models import Event, Offer, Order, SellerPayout, Ticket

User = get_user_model()

_TEST_STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
}


@override_settings(STORAGES=_TEST_STORAGES)
class AdminChangelistQueryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(username='adm-cl', email='adm-cl@example.com', password='p')
        cls.seller = User.objects.create_user(username='s-cl', email='s-cl@example.com', password='p')
        cls.event = Event.objects.create(
            name='CL Show', date=timezone.now() + timedelta(days=5), venue='V', city='TLV',
            country='IL', category='concert', status='פעיל',
        )
        cls.tickets = [
            Ticket.objects.create(
                seller=cls.seller, event=cls.event, original_price=Decimal('100'),
                asking_price=Decimal('100'), available_quantity=1, status='active',
            )
            for _ in range(8)
        ]

    def _count(self, url):
        self.client.force_login(self.admin)
        with CaptureQueriesContext(connection) as ctx:
            resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)
        return len(ctx)

    def _measure(self, url, make):
        make(2)
        small = self._count(url)
        make(6)
        large = self._count(url)
        self.assertLessEqual(large, small + 1, f'{url}: {small} -> {large}')

    def test_order_changelist(self):
        def make(n):
            for i in range(n):
                buyer = User.objects.create_user(
                    username=f'b-cl-{Order.objects.count()}-{i}', email=f'b{Order.objects.count()}{i}@example.com', password='p'
                )
                Order.objects.create(user=buyer, total_amount=Decimal('100'), currency='ILS', quantity=1, status='pending_payment')
        self._measure('/admin/users/order/', make)

    def test_offer_changelist(self):
        def make(n):
            for i in range(n):
                buyer = User.objects.create_user(
                    username=f'o-cl-{Offer.objects.count()}-{i}', email=f'o{Offer.objects.count()}{i}@example.com', password='p'
                )
                Offer.objects.create(buyer=buyer, ticket=self.tickets[Offer.objects.count() % 8], amount=Decimal('90'), expires_at=timezone.now() + timedelta(hours=1))
        self._measure('/admin/users/offer/', make)

    def test_seller_payout_changelist(self):
        def make(n):
            for i in range(n):
                buyer = User.objects.create_user(
                    username=f'p-cl-{SellerPayout.objects.count()}-{i}', email=f'p{SellerPayout.objects.count()}{i}@example.com', password='p'
                )
                order = Order.objects.create(user=buyer, total_amount=Decimal('100'), currency='ILS', quantity=1, status='paid')
                SellerPayout.objects.create(
                    order=order, seller=self.seller, total_paid=Decimal('100'),
                    platform_fee=Decimal('10'), net_payout=Decimal('90'),
                )
        self._measure('/admin/users/sellerpayout/', make)
