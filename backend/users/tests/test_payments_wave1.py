"""Payment-fix regression tests (B1, B2, B5, B8, B12, B13, S4, S17, S18)."""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from users.models import Artist, Event, Order, Ticket
from users.payments import finalize_pending_order_to_paid

User = get_user_model()


class _Base(TestCase):
    def setUp(self):
        self.seller = User.objects.create_user(username='w1_seller', email='w1s@example.test', password='x', role='seller')
        self.buyer = User.objects.create_user(username='w1_buyer', email='w1b@example.test', password='x')
        artist = Artist.objects.create(name='W1 Artist')
        self.event = Event.objects.create(
            artist=artist, name='W1 Show', date=timezone.now() + timedelta(days=10),
            venue='V', city='Tel Aviv', country='IL',
        )
        self.ticket = Ticket.objects.create(
            seller=self.seller, event=self.event, original_price=Decimal('100'), asking_price=Decimal('100'),
            status='reserved', available_quantity=1, reserved_by=self.buyer, reserved_at=timezone.now(),
        )
        self.order = Order.objects.create(
            user=self.buyer, ticket=self.ticket, quantity=1, total_amount=Decimal('115.00'),
            status='pending_payment', ticket_ids=[self.ticket.pk], event_name=self.event.name,
        )


class B1PricingFrozenAtFinalizeTests(_Base):
    def test_price_change_after_order_creation_does_not_change_payout(self):
        from users.views import _apply_order_pricing_fields

        _apply_order_pricing_fields(self.order, None, self.ticket, 1)
        self.order.refresh_from_db()
        net_before = self.order.net_seller_revenue
        final_before = self.order.final_negotiated_price
        self.assertEqual(final_before, Decimal('100.00'))

        Ticket.objects.filter(pk=self.ticket.pk).update(asking_price=Decimal('300'))
        ok, err = finalize_pending_order_to_paid(self.order.pk, source='payme_webhook')
        self.assertTrue(ok, err)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, 'paid')
        self.assertEqual(self.order.net_seller_revenue, net_before)
        self.assertEqual(self.order.final_negotiated_price, final_before)
        self.assertEqual(self.order.total_paid_by_buyer, Decimal('115.00'))
        self.assertIn(self.order.payout_status, ('locked', 'eligible'))


class B2AmountMismatchTests(_Base):
    def setUp(self):
        super().setUp()
        Order.objects.filter(pk=self.order.pk).update(
            payme_transaction_id='W1-SALE-1', payme_status='initialized',
            total_paid_by_buyer=Decimal('115.00'),
        )
        self.order.refresh_from_db()

    def test_status_poll_amount_mismatch_flags_needs_refund_and_alerts(self):
        from unittest.mock import patch

        from users.payments import reconcile_pending_payme_order_via_api

        confirmed = {
            'ok': True, 'found': True, 'status': 'success',
            'raw': {'sale_status': 'completed', 'sale_price': 100},
        }
        with patch('services.payme_service.confirm_payme_sale_status', return_value=confirmed), \
                patch('users.notifications.notify_late_payment_needs_refund') as notify:
            reconcile_pending_payme_order_via_api(self.order)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, 'needs_refund')
        self.assertIn('amount_mismatch', self.order.needs_refund_reason)
        notify.assert_called_once()
        self.ticket.refresh_from_db()
        self.assertNotEqual(self.ticket.status, 'active')


from unittest.mock import MagicMock, patch  # noqa: E402

from django.test import override_settings  # noqa: E402
from rest_framework.test import APIClient  # noqa: E402

from users.tests.payme_ipn_test_helpers import PAYME_IPN_TEST_SETTINGS  # noqa: E402
from users.tests.test_payme_sale_binding import _SaleFixtureMixin  # noqa: E402

_INIT_SETTINGS = {
    **PAYME_IPN_TEST_SETTINGS,
    'DEBUG': True,
    'PAYME_IS_SANDBOX': True,
    'PAYME_SELLER_ID': 'MPL-TEST',
    'PAYME_API_KEY': 'MPL-TEST',
    'PAYME_GENERATE_SALE_URL': 'https://sandbox.payme.test/api/generate-sale',
}


def _gen(sale_id):
    resp = MagicMock()
    resp.status_code = 200
    resp.text = '{}'
    resp.json.return_value = {'status_code': 0, 'sale_url': f'https://pay.example/{sale_id}', 'payme_sale_id': sale_id}
    return resp


@override_settings(**_INIT_SETTINGS)
class InitCheckoutTests(_SaleFixtureMixin, TestCase):
    def setUp(self):
        self.order, self.ticket = self._make_pending_order('w1i', None)
        Order.objects.filter(pk=self.order.pk).update(payment_deadline=timezone.now() + timedelta(minutes=9))
        self.client = APIClient()
        self.client.force_authenticate(self.order.user)

    def _init(self, post_mock, success='https://x.test/ok', failure='https://x.test/no'):
        with patch('services.payme_service.requests.post', post_mock):
            return self.client.post(
                '/api/users/payments/payme/init/',
                {'order_id': self.order.id, 'success_url': success, 'failure_url': failure,
                 'buyer_phone': '0501234567'},
                format='json',
            )

    def test_B5_concurrent_init_keeps_both_previous_sale_ids(self):
        Order.objects.filter(pk=self.order.pk).update(payme_transaction_id='SALE-A')

        def racing_post(*a, **kw):
            # A concurrent init commits SALE-B while this request is waiting on PayMe.
            Order.objects.filter(pk=self.order.pk).update(
                payme_transaction_id='SALE-B', payme_previous_sale_ids=['SALE-A'])
            return _gen('SALE-C')

        res = self._init(MagicMock(side_effect=racing_post))
        self.assertEqual(res.status_code, 200, res.data)
        self.order.refresh_from_db()
        self.assertEqual(self.order.payme_transaction_id, 'SALE-C')
        self.assertEqual(sorted(self.order.payme_previous_sale_ids), ['SALE-A', 'SALE-B'])

    def test_B12_untrusted_return_urls_replaced_by_defaults(self):
        post = MagicMock(return_value=_gen('SALE-U'))
        with self.assertLogs('users.payme_views', level='WARNING') as logs:
            res = self._init(post, success='https://evil.example/steal?t=secret', failure='http://tradetix.co.il/x')
        self.assertEqual(res.status_code, 200, res.data)
        joined = ' '.join(logs.output)
        self.assertIn('evil.example', joined)
        self.assertNotIn('secret', joined)  # only hosts are logged, never paths or queries
        body = post.call_args.kwargs['json']
        self.assertNotIn('evil.example', body['sale_return_url'])
        self.assertNotIn('evil.example', body['sale_cancel_url'])
        self.assertIn('/checkout/success', body['sale_return_url'])
        self.assertIn('/checkout/failure', body['sale_cancel_url'])

    def test_B12_allowed_origin_urls_kept(self):
        post = MagicMock(return_value=_gen('SALE-K'))
        res = self._init(post, success='https://tradetix.co.il/checkout/success?order_id=1',
                         failure='https://www.tradetix.co.il/checkout/failure?order_id=1')
        self.assertEqual(res.status_code, 200, res.data)
        body = post.call_args.kwargs['json']
        self.assertEqual(body['sale_return_url'], 'https://tradetix.co.il/checkout/success?order_id=1')
        self.assertEqual(body['sale_cancel_url'], 'https://www.tradetix.co.il/checkout/failure?order_id=1')


@override_settings(**_INIT_SETTINGS)
class B13PaymeStatusNotOverwrittenTests(_SaleFixtureMixin, TestCase):
    def test_success_webhook_does_not_overwrite_refunded_order_payme_status(self):
        from users.tests.payme_ipn_test_helpers import payme_ipn_json_request

        order, _t = self._make_pending_order('b13', 'SALE-B13')
        Order.objects.filter(pk=order.pk).update(status='refunded', payme_status='refunded')
        order.refresh_from_db()
        payload = {
            'merchant_order_id': str(order.pk), 'payme_sale_id': 'SALE-B13',
            'sale_price': int(order.total_paid_by_buyer * 100), 'currency': 'ILS', 'status': 'completed',
        }
        _r, _s, body = payme_ipn_json_request(payload)
        fake = self._fake_payme({'SALE-B13'}, order.total_paid_by_buyer)
        with patch('users.payme_views.confirm_payme_sale_status', side_effect=fake):
            APIClient().generic('POST', '/api/payments/webhook/payme/', body, content_type='application/json')
        order.refresh_from_db()
        self.assertEqual(order.status, 'refunded')
        self.assertEqual(order.payme_status, 'refunded')


class S17StatusTokenTests(TestCase):
    def test_completed_uses_whole_tokens(self):
        from users.order_cleanup import payme_status_looks_completed as done

        for ok in ('success', 'completed', 'sale_completed', 'Paid', 'authorized', 'pre-auth', 'admin_force_paid'):
            self.assertTrue(done(ok), ok)
        for bad in ('', None, 'unauthorized', 'incomplete', 'unpaid', 'prepaid', 'initialized', 'failed', 'payment_failed'):
            self.assertFalse(done(bad), bad)

    def test_failed_uses_whole_tokens(self):
        from users.order_cleanup import payme_status_looks_failed as failed

        for ok in ('fail', 'failed', 'failure', 'sale_failed', 'DECLINED', 'payment-error'):
            self.assertTrue(failed(ok), ok)
        for bad in ('', None, 'success', 'failover', 'errors_none_x_terror', 'initialized'):
            self.assertFalse(failed(bad), bad)


class S18LogPiiTests(TestCase):
    def test_webhook_rejection_log_has_no_raw_pii(self):
        from users.payme_views import _log_payme_webhook_rejection

        with self.assertLogs('users.payme_views', level='WARNING') as cm:
            _log_payme_webhook_rejection(
                'x', order_id=1,
                payload={'buyer_email': 'victim@example.com', 'buyer_phone': '0501234567', 'status': 'completed'},
            )
        out = '\n'.join(cm.output)
        self.assertNotIn('victim@example.com', out)
        self.assertNotIn('0501234567', out)

    def test_mask_email_for_log(self):
        from users.views import _mask_email_for_log

        self.assertEqual(_mask_email_for_log('victim@example.com'), 'v***@example.com')
        self.assertEqual(_mask_email_for_log('garbage'), '<redacted>')
        self.assertEqual(_mask_email_for_log(None), '<redacted>')
