"""Round 3 review fixes: item matching, multi-qty reclaim, cleanup reconcile, duplicate charge, legacy ids."""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from unittest.mock import MagicMock, patch

from django.core import mail
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from services.payme_service import _find_matching_payme_item, confirm_payme_sale_status
from users.models import Order, Ticket
from users.order_cleanup import cancel_abandoned_pending_payment_orders
from users.tests.payme_ipn_test_helpers import PAYME_IPN_TEST_SETTINGS, payme_ipn_json_request
from users.tests.test_payme_sale_binding import _SaleFixtureMixin

SETTINGS = {**PAYME_IPN_TEST_SETTINGS, 'DEBUG': True, 'PAYME_IS_SANDBOX': True}


class GenericOrderIdTests(SimpleTestCase):
    def test_generic_order_id_mismatch_does_not_reject(self):
        item = {'sale_payme_id': 'S1', 'sale_status': 'completed', 'order_id': 'PAYME-INTERNAL-77'}
        self.assertIs(_find_matching_payme_item([item], {'S1'}, order_id=5), item)
        item2 = {'sale_payme_id': 'S1', 'orderId': 999}
        self.assertIs(_find_matching_payme_item([item2], {'S1'}, order_id=5), item2)

    def test_merchant_order_id_mismatch_still_rejects(self):
        item = {'sale_payme_id': 'S1', 'merchantOrderId': '999', 'order_id': '5'}
        self.assertIsNone(_find_matching_payme_item([item], {'S1'}, order_id=5))


@override_settings(
    PAYME_API_KEY='MPL-TEST-KEY',
    PAYME_SELLER_ID='MPL-TEST-KEY',
    PAYME_API_URL='https://live.payme.io/api',
    PAYME_GENERATE_SALE_URL='',
)
class LegacyStoredIdLookupTests(SimpleTestCase):
    def _resp(self, payload):
        r = MagicMock()
        r.status_code = 200
        r.text = '{}'
        r.json.return_value = payload
        return r

    @patch('services.payme_service.requests.post')
    def test_not_found_in_get_sales_falls_back_to_get_transactions_same_id(self, post):
        empty = self._resp({'status_code': 0, 'items': []})
        txns = self._resp(
            {'status_code': 0, 'items': [{'payme_transaction_id': 'LEGACY-1', 'sale_status': 'completed'}]}
        )
        post.side_effect = [empty, txns]
        res = confirm_payme_sale_status(payme_sale_id='LEGACY-1', order_id=5)
        self.assertTrue(res['found'])
        self.assertEqual(res['status'], 'success')
        self.assertTrue(post.call_args_list[1].args[0].endswith('/get-transactions'))
        self.assertEqual(post.call_args_list[1].kwargs['json']['payme_transaction_id'], 'LEGACY-1')

    @patch('services.payme_service.requests.post')
    def test_fallback_still_requires_exact_id_and_merchant_order(self, post):
        empty = self._resp({'status_code': 0, 'items': []})
        other = self._resp(
            {'status_code': 0, 'items': [{'payme_transaction_id': 'OTHER', 'sale_status': 'completed'}]}
        )
        post.side_effect = [empty, other]
        self.assertFalse(confirm_payme_sale_status(payme_sale_id='LEGACY-1', order_id=5)['found'])
        wrong_order = self._resp(
            {
                'status_code': 0,
                'items': [
                    {'payme_transaction_id': 'LEGACY-1', 'sale_status': 'completed', 'merchant_order_id': '9'}
                ],
            }
        )
        post.side_effect = [empty, wrong_order]
        self.assertFalse(confirm_payme_sale_status(payme_sale_id='LEGACY-1', order_id=5)['found'])


@override_settings(**SETTINGS)
class MultiQtyReclaimTests(_SaleFixtureMixin, TestCase):
    def test_late_paid_cancelled_partial_order_keeps_remaining_units(self):
        order, ticket = self._make_pending_order('mq', 'SALE-MQ')
        Ticket.objects.filter(pk=ticket.pk).update(status='active', available_quantity=5, reserved_by=None)
        Order.objects.filter(pk=order.pk).update(status='cancelled', quantity=2)
        order.refresh_from_db()
        total = order.total_paid_by_buyer
        payload = {
            'merchant_order_id': str(order.id),
            'payme_sale_id': 'SALE-MQ',
            'sale_price': int(total * 100),
            'currency': 'ILS',
            'status': 'completed',
        }
        _r, _s, body = payme_ipn_json_request(payload)
        with patch('users.payme_views.confirm_payme_sale_status', side_effect=self._fake_payme({'SALE-MQ'}, total)):
            APIClient().generic('POST', '/api/payments/webhook/payme/', body, content_type='application/json')
        order.refresh_from_db()
        ticket.refresh_from_db()
        self.assertEqual(order.status, 'paid')
        self.assertEqual(ticket.available_quantity, 3)
        self.assertEqual(ticket.status, 'active')


@override_settings(**SETTINGS)
class CleanupReconcileTests(_SaleFixtureMixin, TestCase):
    def _expired(self, sale_id, previous=None):
        order, ticket = self._make_pending_order('cl', sale_id)
        Order.objects.filter(pk=order.pk).update(
            payment_deadline=timezone.now() - timedelta(minutes=1), payme_previous_sale_ids=previous
        )
        Ticket.objects.filter(pk=ticket.pk).update(locked_until=timezone.now() - timedelta(minutes=1))
        order.refresh_from_db()
        return order, ticket

    def _run(self, side_effect):
        with patch('services.payme_service.confirm_payme_sale_status', side_effect=side_effect):
            return cancel_abandoned_pending_payment_orders(older_than_minutes=60)

    def test_paid_sale_is_reconciled_to_paid_not_skipped(self):
        order, ticket = self._expired('SALE-CL-1')
        self._run(self._fake_payme({'SALE-CL-1'}, order.total_paid_by_buyer))
        order.refresh_from_db()
        self.assertEqual(order.status, 'paid')

    def test_previous_sale_paid_reconciles(self):
        order, _t = self._expired('SALE-CL-2', previous=['SALE-CL-OLD'])
        self._run(self._fake_payme({'SALE-CL-OLD'}, order.total_paid_by_buyer))
        order.refresh_from_db()
        self.assertEqual(order.status, 'paid')

    def test_error_on_any_id_leaves_pending(self):
        order, _t = self._expired('SALE-CL-3', previous=['SALE-CL-OLD3'])
        ok_unpaid = {'ok': True, 'found': True, 'status': 'pending', 'raw': {}, 'error': None}
        err = {'ok': False, 'found': False, 'status': None, 'raw': None, 'error': 'timeout'}

        def side(*, payme_sale_id=None, **_kw):
            return err if payme_sale_id == 'SALE-CL-OLD3' else ok_unpaid

        self._run(side)
        order.refresh_from_db()
        self.assertEqual(order.status, 'pending_payment')

    def test_all_ids_unpaid_cancels_and_checks_every_id(self):
        order, _t = self._expired('SALE-CL-4', previous=['SALE-CL-OLD4'])
        seen = []
        unpaid = {'ok': True, 'found': True, 'status': 'pending', 'raw': {}, 'error': None}

        def side(*, payme_sale_id=None, **_kw):
            seen.append(payme_sale_id)
            return unpaid

        self._run(side)
        order.refresh_from_db()
        self.assertEqual(order.status, 'cancelled')
        self.assertEqual(set(seen), {'SALE-CL-4', 'SALE-CL-OLD4'})

    def test_stuck_stored_success_finalizes_once_via_cron(self):
        """Order 135: payme_status='success' saved but order left pending_payment."""
        from users.models import SellerPayout

        order, ticket = self._expired('SALE-CL-135')
        Order.objects.filter(pk=order.pk).update(payme_status='success')
        order.refresh_from_db()
        paid = self._fake_payme({'SALE-CL-135'}, order.total_paid_by_buyer)
        self._run(paid)
        self._run(paid)  # second cron tick must be a no-op
        order.refresh_from_db()
        self.assertEqual(order.status, 'paid')
        self.assertEqual(SellerPayout.objects.filter(order=order).count(), 1)

    def test_stuck_stored_success_amount_mismatch_is_not_cancelled(self):
        """Never cancelled/released: a paid-but-mismatched sale is flagged needs_refund for staff."""
        order, _t = self._expired('SALE-CL-136')
        Order.objects.filter(pk=order.pk).update(payme_status='success')
        order.refresh_from_db()
        self._run(self._fake_payme({'SALE-CL-136'}, order.total_paid_by_buyer + 50))
        order.refresh_from_db()
        self.assertEqual(order.status, 'needs_refund')
        self.assertIn('amount_mismatch', order.needs_refund_reason)


@override_settings(**SETTINGS)
class DuplicateChargeTests(_SaleFixtureMixin, TestCase):
    def setUp(self):
        from django.contrib.auth import get_user_model

        get_user_model().objects.create_user(
            username='dup_staff', email='dup-staff@example.test', password='pass-12345', is_staff=True
        )
        self.order, self.ticket = self._make_pending_order('dc', 'SALE-DC-2')
        Order.objects.filter(pk=self.order.pk).update(payme_previous_sale_ids=['SALE-DC-1'])
        self.order.refresh_from_db()
        self.total = self.order.total_paid_by_buyer

    def _hook(self, sale):
        payload = {
            'merchant_order_id': str(self.order.id),
            'payme_sale_id': sale,
            'sale_price': int(self.total * 100),
            'currency': 'ILS',
            'status': 'completed',
        }
        _r, _s, body = payme_ipn_json_request(payload)
        with patch(
            'users.payme_views.confirm_payme_sale_status',
            side_effect=self._fake_payme({'SALE-DC-1', 'SALE-DC-2'}, self.total),
        ):
            return APIClient().generic('POST', '/api/payments/webhook/payme/', body, content_type='application/json')

    def test_second_paid_sale_on_paid_order_is_recorded_and_staff_notified_once(self):
        self._hook('SALE-DC-1')
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, 'paid')
        mail.outbox.clear()
        self._hook('SALE-DC-2')
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, 'paid')
        self.assertIn('SALE-DC-2', self.order.needs_refund_reason)
        staff_mails = [m for m in mail.outbox if 'dup-staff@example.test' in m.to]
        self.assertEqual(len(staff_mails), 1)
        self._hook('SALE-DC-2')
        self.assertEqual(len([m for m in mail.outbox if 'dup-staff@example.test' in m.to]), 1)
        self.assertEqual(self.order.needs_refund_reason.count('SALE-DC-2'), 1)

    def test_replay_of_the_paying_sale_is_not_flagged(self):
        self._hook('SALE-DC-1')
        mail.outbox.clear()
        self._hook('SALE-DC-1')
        self.order.refresh_from_db()
        self.assertEqual(self.order.needs_refund_reason, '')
        self.assertEqual(len(mail.outbox), 0)
