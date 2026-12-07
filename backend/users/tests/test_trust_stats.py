"""Public trust stats stay hidden until the database sample is large enough."""
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from users.models import Order, SellerPayout

User = get_user_model()
URL = '/api/users/site/trust-stats/'


class TrustStatsTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.seller = User.objects.create_user(
            username='trust-seller',
            email='trust-seller@example.test',
            password='pass',
        )

    def _order(self, *, status='paid', payme_status='success', eligible_hours=-2):
        eligible = None
        if eligible_hours is not None:
            eligible = timezone.now() + timedelta(hours=eligible_hours)
        return Order.objects.create(
            status=status,
            total_amount=Decimal('100.00'),
            payme_status=payme_status,
            payout_status='eligible' if eligible_hours is not None and eligible_hours < 0 else 'locked',
            payout_eligible_date=eligible,
            quantity=1,
        )

    def test_small_sample_hides_every_metric_and_omits_values(self):
        for _ in range(3):
            self._order()
        res = self.client.get(URL)
        self.assertEqual(res.status_code, 200)
        body = res.data
        self.assertFalse(body['completed_orders']['available'])
        self.assertNotIn('value', body['completed_orders'])
        self.assertFalse(body['successful_entry']['available'])
        self.assertNotIn('value', body['successful_entry'])
        self.assertFalse(body['verified_reviews']['available'])
        self.assertNotIn('value', body['verified_reviews'])
        self.assertNotIn('email', str(body).lower())

    def test_ten_paid_orders_publish_count_and_entry_rate(self):
        orders = [self._order() for _ in range(10)]
        SellerPayout.objects.create(
            order=orders[0],
            seller=self.seller,
            total_paid=Decimal('100.00'),
            platform_fee=Decimal('7.00'),
            net_payout=Decimal('93.00'),
            payout_status=SellerPayout.PayoutStatus.CANCELLED,
        )
        res = self.client.get(URL)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data['completed_orders'], {'available': True, 'value': 10})
        self.assertEqual(
            res.data['successful_entry'],
            {'available': True, 'value': 90, 'sample_size': 10},
        )
        self.assertEqual(res.data['verified_reviews'], {'available': False})

    def test_refunds_pending_and_future_windows_do_not_inflate_counts(self):
        for _ in range(10):
            self._order(eligible_hours=48)
        self._order(payme_status='refunded', eligible_hours=48)
        self._order(status='pending_payment', payme_status='pending', eligible_hours=48)
        self._order(status='cancelled', payme_status='success', eligible_hours=-5)
        res = self.client.get(URL)
        self.assertEqual(res.data['completed_orders'], {'available': True, 'value': 10})
        self.assertFalse(res.data['successful_entry']['available'])

    def test_all_cancelled_payouts_hide_a_zero_rate(self):
        orders = [self._order() for _ in range(10)]
        for order in orders:
            SellerPayout.objects.create(
                order=order,
                seller=self.seller,
                total_paid=Decimal('100.00'),
                platform_fee=Decimal('7.00'),
                net_payout=Decimal('93.00'),
                payout_status=SellerPayout.PayoutStatus.CANCELLED,
            )
        res = self.client.get(URL)
        self.assertEqual(res.data['completed_orders']['value'], 10)
        self.assertFalse(res.data['successful_entry']['available'])
        self.assertNotIn('value', res.data['successful_entry'])
