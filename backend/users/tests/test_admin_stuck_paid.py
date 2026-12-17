from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone

from users.admin import stuck_paid_order_ids
from users.models import Order

User = get_user_model()


_TEST_STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
}


@override_settings(STORAGES=_TEST_STORAGES)
class StuckPaidAdminTests(TestCase):
    def setUp(self):
        self.buyer = User.objects.create_user(username='b-stuck', email='b-stuck@example.com', password='p')
        self.admin = User.objects.create_superuser(username='adm-stuck', email='adm@example.com', password='p')

    def _order(self, **kw):
        base = dict(user=self.buyer, total_amount=Decimal('100'), currency='ILS', quantity=1, status='pending_payment')
        base.update(kw)
        return Order.objects.create(**base)

    def test_ids_only_include_pending_orders_with_completed_status(self):
        stuck = self._order(payme_status='success')
        self._order(payme_status='initialized')
        self._order(payme_status='failed')
        self._order(status='paid', payme_status='success')
        self.assertEqual(stuck_paid_order_ids(), [stuck.pk])

    def test_changelist_warns_and_filters(self):
        stuck = self._order(payme_status='success')
        other = self._order(payme_status='initialized')
        old_refund = self._order(status='needs_refund', needs_refund_at=timezone.now() - timedelta(hours=30))
        self._order(status='needs_refund', needs_refund_at=timezone.now() - timedelta(hours=2))
        self.client.force_login(self.admin)
        resp = self.client.get('/admin/users/order/')
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, f'#{stuck.pk}')
        resp = self.client.get('/admin/users/order/?attention=stuck_paid')
        ids = [o.pk for o in resp.context['cl'].result_list]
        self.assertEqual(ids, [stuck.pk])
        self.assertNotIn(other.pk, ids)
        resp = self.client.get('/admin/users/order/?attention=refund_overdue')
        self.assertEqual([o.pk for o in resp.context['cl'].result_list], [old_refund.pk])
