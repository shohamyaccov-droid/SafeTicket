"""
Stored sale id is the PayMe SALE id; re-init keeps previous sale ids bound to the SAME order.

Run: python manage.py test users.tests.test_payme_reinit -v 2
"""
from __future__ import annotations

from unittest.mock import MagicMock, patch

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from users.models import Order
from users.tests.payme_ipn_test_helpers import PAYME_IPN_TEST_SETTINGS, payme_ipn_json_request
from users.tests.test_payme_sale_binding import _SaleFixtureMixin

SETTINGS = {
    **PAYME_IPN_TEST_SETTINGS,
    'DEBUG': True,
    'PAYME_IS_SANDBOX': True,
    'PAYME_SELLER_ID': 'MPL-TEST',
    'PAYME_API_KEY': 'MPL-TEST',
    'PAYME_GENERATE_SALE_URL': 'https://sandbox.payme.test/api/generate-sale',
}


def _gen_response(sale_id, txn_id=None):
    resp = MagicMock()
    resp.status_code = 200
    resp.text = '{}'
    body = {'status_code': 0, 'sale_url': f'https://pay.example/{sale_id}', 'payme_sale_id': sale_id}
    if txn_id:
        body['transaction_id'] = txn_id
    resp.json.return_value = body
    return resp


@override_settings(**SETTINGS)
class ReinitTests(_SaleFixtureMixin, TestCase):
    def setUp(self):
        self.order, self.ticket = self._make_pending_order('ri', None)
        from django.utils import timezone
        from datetime import timedelta

        Order.objects.filter(pk=self.order.pk).update(payment_deadline=timezone.now() + timedelta(minutes=9))
        self.client = APIClient()
        self.client.force_authenticate(self.order.user)
        self.total = self.order.total_paid_by_buyer

    def _init(self, response):
        with patch('services.payme_service.requests.post', return_value=response):
            return self.client.post(
                '/api/users/payments/payme/init/',
                {
                    'order_id': self.order.id,
                    'success_url': 'https://x.test/ok',
                    'failure_url': 'https://x.test/no',
                    'buyer_phone': '0501234567',
                },
                format='json',
            )

    def _webhook(self, order_id, sale_id, paid):
        payload = {
            'merchant_order_id': str(order_id),
            'payme_sale_id': sale_id,
            'sale_price': int(self.total * 100),
            'currency': 'ILS',
            'status': 'completed',
        }
        _r, _s, body = payme_ipn_json_request(payload)
        fake = self._fake_payme(paid, self.total)
        with patch('users.payme_views.confirm_payme_sale_status', side_effect=fake):
            return APIClient().generic('POST', '/api/payments/webhook/payme/', body, content_type='application/json')

    def test_stored_id_is_sale_id_not_transaction_id(self):
        res = self._init(_gen_response('SALE-X', txn_id='TRAN-X'))
        self.assertEqual(res.status_code, 200, res.data)
        self.order.refresh_from_db()
        self.assertEqual(self.order.payme_transaction_id, 'SALE-X')
        wh = self._webhook(self.order.id, 'SALE-X', {'SALE-X'})
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, 'paid', wh.content)

    def test_reinit_keeps_previous_sale_and_paying_first_tab_finalizes(self):
        self._init(_gen_response('SALE-1'))
        self._init(_gen_response('SALE-2'))
        self.order.refresh_from_db()
        self.assertEqual(self.order.payme_transaction_id, 'SALE-2')
        self.assertEqual(self.order.payme_previous_sale_ids, ['SALE-1'])
        self._webhook(self.order.id, 'SALE-1', {'SALE-1'})
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, 'paid')

    def test_poll_finalizes_when_previous_sale_was_paid(self):
        self._init(_gen_response('SALE-1'))
        self._init(_gen_response('SALE-2'))
        client = APIClient()
        client.force_authenticate(self.order.user)
        with patch(
            'services.payme_service.confirm_payme_sale_status',
            side_effect=self._fake_payme({'SALE-1'}, self.total),
        ):
            res = client.get(f'/api/users/orders/{self.order.id}/status/')
        self.assertEqual(res.data['status'], 'paid')

    def test_reinit_after_first_sale_already_paid_returns_paid_and_makes_no_new_sale(self):
        self._init(_gen_response('SALE-1'))
        with patch(
            'services.payme_service.confirm_payme_sale_status',
            side_effect=self._fake_payme({'SALE-1'}, self.total),
        ), patch('services.payme_service.requests.post') as post:
            res = self.client.post(
                '/api/users/payments/payme/init/',
                {
                    'order_id': self.order.id,
                    'success_url': 'https://x.test/ok',
                    'failure_url': 'https://x.test/no',
                    'buyer_phone': '0501234567',
                },
                format='json',
            )
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data['order_status'], 'paid')
        post.assert_not_called()
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, 'paid')

    def test_previous_sale_of_order_a_cannot_confirm_order_b(self):
        self._init(_gen_response('SALE-A1'))
        self._init(_gen_response('SALE-A2'))
        order_b, ticket_b = self._make_pending_order('rb', 'SALE-B')
        # Webhook for B smuggling A's previous (paid) sale id.
        payload = {
            'merchant_order_id': str(order_b.id),
            'payme_sale_id': 'SALE-A1',
            'transaction_id': 'SALE-B',
            'sale_price': int(self.total * 100),
            'currency': 'ILS',
            'status': 'completed',
        }
        _r, _s, body = payme_ipn_json_request(payload)
        with patch(
            'users.payme_views.confirm_payme_sale_status',
            side_effect=self._fake_payme({'SALE-A1'}, self.total),
        ):
            APIClient().generic('POST', '/api/payments/webhook/payme/', body, content_type='application/json')
        order_b.refresh_from_db()
        self.assertEqual(order_b.status, 'pending_payment')

    def test_previous_id_bound_to_other_paid_order_blocks_finalize(self):
        from users.payments import _sale_bound_to_other_paid_order

        self._init(_gen_response('SALE-A1'))
        self._init(_gen_response('SALE-A2'))
        Order.objects.filter(pk=self.order.pk).update(status='paid')
        order_b, _t = self._make_pending_order('rc', 'SALE-C')
        order_b.payme_previous_sale_ids = ['SALE-A1']
        self.assertTrue(_sale_bound_to_other_paid_order(order_b))
