"""
Payme sale <-> order binding (C1 cross-order replay) and status normalization (paid-on-back).

Run: python manage.py test users.tests.test_payme_sale_binding -v 2
"""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from services.payme_service import _find_matching_payme_item, confirm_payme_sale_status
from users.models import Artist, Event, Order, PayMeWebhookIdempotency, Ticket
from users.payments import (
    build_payme_webhook_idempotency_key,
    normalize_payme_webhook_status,
    reconcile_pending_payme_order_via_api,
)
from users.pricing import expected_buy_now_total
from users.tests.payme_ipn_test_helpers import PAYME_IPN_TEST_SETTINGS, payme_ipn_json_request

User = get_user_model()


class _SaleFixtureMixin:
    def _make_pending_order(self, label: str, sale_id: str | None, *, email: str | None = None):
        seller = User.objects.create_user(
            username=f'seller_{label}', email=f'seller-{label}@example.test', password='pass-12345', role='seller'
        )
        buyer = User.objects.create_user(
            username=f'buyer_{label}', email=email or f'buyer-{label}@example.test', password='pass-12345'
        )
        artist = Artist.objects.create(name=f'Artist {label}')
        event = Event.objects.create(
            artist=artist,
            name=f'Show {label}',
            date=timezone.now() + timedelta(days=21),
            venue='Arena',
            city='Tel Aviv',
            country='IL',
            status='פעיל',
        )
        ticket = Ticket.objects.create(
            seller=seller,
            event=event,
            original_price=Decimal('100.00'),
            asking_price=Decimal('100.00'),
            pdf_file=f'tickets/pdfs/{label}.pdf',
            status='reserved',
            verification_status='מאומת',
            available_quantity=1,
            reserved_by=buyer,
            reserved_at=timezone.now(),
            locked_until=timezone.now() + timedelta(minutes=10),
        )
        total = expected_buy_now_total(ticket.asking_price, 1)
        order = Order.objects.create(
            user=buyer,
            ticket=ticket,
            ticket_ids=[ticket.id],
            status='pending_payment',
            total_amount=total,
            total_paid_by_buyer=total,
            currency='ILS',
            quantity=1,
            payme_transaction_id=sale_id,
            payme_status='initialized',
            payment_confirm_token=f'tok-{label}',
        )
        return order, ticket

    @staticmethod
    def _fake_payme(paid_sale_ids, total):
        """PayMe stand-in: only the sale ids in ``paid_sale_ids`` are really paid."""

        def _lookup(*, payme_sale_id=None, payme_transaction_id=None, **_kw):
            for sid in (payme_sale_id, payme_transaction_id):
                if sid and str(sid) in paid_sale_ids:
                    return {
                        'ok': True,
                        'found': True,
                        'status': 'success',
                        'raw': {
                            'sale_payme_id': str(sid),
                            'sale_status': 'completed',
                            'sale_price': int(Decimal(total) * 100),
                        },
                        'error': None,
                    }
            return {'ok': True, 'found': False, 'status': None, 'raw': {'items': []}, 'error': None}

        return _lookup


@override_settings(**{**PAYME_IPN_TEST_SETTINGS, 'DEBUG': True, 'PAYME_IS_SANDBOX': True})
class CrossOrderReplayTests(_SaleFixtureMixin, TestCase):
    def setUp(self):
        self.order_a, self.ticket_a = self._make_pending_order('a', 'SALE-A')
        self.order_b, self.ticket_b = self._make_pending_order('b', 'SALE-B')
        self.total = self.order_a.total_paid_by_buyer

    def _post(self, payload):
        _request, _signed, body = payme_ipn_json_request(payload)
        return APIClient().generic(
            'POST', '/api/payments/webhook/payme/', body, content_type='application/json'
        )

    def test_sale_a_replayed_in_webhook_for_order_b_does_not_finalize_b(self):
        fake = self._fake_payme({'SALE-A'}, self.total)
        with patch('users.payme_views.confirm_payme_sale_status', side_effect=fake):
            # Buyer A really paid SALE-A. Attacker POSTs a webhook for order B that
            # carries SALE-A (the paid one) first and B's own id second.
            res = self._post(
                {
                    'merchant_order_id': str(self.order_b.id),
                    'payme_sale_id': 'SALE-A',
                    'transaction_id': 'SALE-B',
                    'sale_price': int(self.total * 100),
                    'currency': 'ILS',
                    'status': 'completed',
                }
            )
        self.order_b.refresh_from_db()
        self.ticket_b.refresh_from_db()
        self.assertEqual(self.order_b.status, 'pending_payment', res.content)
        self.assertEqual(self.ticket_b.status, 'reserved')
        self.assertFalse(res.data.get('finalized'), res.data)

    def test_nested_sale_a_and_sale_b_does_not_finalize_b(self):
        fake = self._fake_payme({'SALE-A'}, self.total)
        with patch('users.payme_views.confirm_payme_sale_status', side_effect=fake):
            res = self._post(
                {
                    'merchant_order_id': str(self.order_b.id),
                    'payme_sale_id': 'SALE-B',
                    'sale': {'payme_sale_id': 'SALE-A', 'id': 'SALE-A'},
                    'transaction': {'transaction_id': 'SALE-A'},
                    'sale_price': int(self.total * 100),
                    'currency': 'ILS',
                    'status': 'completed',
                }
            )
        self.order_b.refresh_from_db()
        self.assertEqual(self.order_b.status, 'pending_payment', res.content)
        self.assertFalse(res.data.get('finalized'), res.data)

    def test_webhook_confirm_uses_only_stored_sale_id(self):
        calls = []

        def _spy(**kwargs):
            calls.append(kwargs)
            return {'ok': True, 'found': False, 'status': None, 'raw': {}, 'error': None}

        with patch('users.payme_views.confirm_payme_sale_status', side_effect=_spy):
            self._post(
                {
                    'merchant_order_id': str(self.order_b.id),
                    'payme_sale_id': 'SALE-A',
                    'transaction_id': 'SALE-B',
                    'sale_price': int(self.total * 100),
                    'currency': 'ILS',
                    'status': 'completed',
                }
            )
        self.assertTrue(calls)
        for kwargs in calls:
            ids = {kwargs.get('payme_sale_id'), kwargs.get('payme_transaction_id')} - {None, ''}
            self.assertEqual(ids, {'SALE-B'}, kwargs)

    def test_genuine_webhook_for_own_sale_still_finalizes(self):
        fake = self._fake_payme({'SALE-B'}, self.total)
        with patch('users.payme_views.confirm_payme_sale_status', side_effect=fake):
            res = self._post(
                {
                    'merchant_order_id': str(self.order_b.id),
                    'payme_sale_id': 'SALE-B',
                    'transaction_id': 'SALE-B',
                    'sale_price': int(self.total * 100),
                    'currency': 'ILS',
                    'status': 'completed',
                }
            )
        self.order_b.refresh_from_db()
        self.assertEqual(self.order_b.status, 'paid', res.content)

    def test_generic_nested_id_is_not_a_sale_reference(self):
        from users.payments import verify_payme_webhook_request

        payload = {
            'merchant_order_id': str(self.order_b.id),
            'sale': {'id': 'SALE-B'},
            'currency': 'ILS',
        }
        ok, reason = verify_payme_webhook_request(None, payload=payload, order=self.order_b)
        self.assertFalse(ok)
        self.assertEqual(reason, 'transaction_id_mismatch')

    def test_idempotency_key_is_per_sale_not_per_order(self):
        key_a = build_payme_webhook_idempotency_key(self.order_a, {'payme_sale_id': 'SALE-B'})
        self.assertIn('SALE-A', key_a)
        self.assertNotIn('SALE-B', key_a)
        # Same sale -> same key regardless of which order object asks.
        self.order_b.payme_transaction_id = 'SALE-A'
        self.assertEqual(key_a, build_payme_webhook_idempotency_key(self.order_b, {}))

    def test_sale_bound_to_other_paid_order_is_detected(self):
        # The DB constraint now prevents two rows sharing an id; this guards legacy/racy data,
        # so probe the check with an in-memory order that claims A's sale id.
        from types import SimpleNamespace

        from users.payments import _sale_bound_to_other_paid_order

        Order.objects.filter(pk=self.order_a.pk).update(status='paid')
        clone = SimpleNamespace(pk=self.order_b.pk, payme_transaction_id='SALE-A')
        self.assertTrue(_sale_bound_to_other_paid_order(clone))
        self.assertFalse(_sale_bound_to_other_paid_order(self.order_b))
        self.assertFalse(_sale_bound_to_other_paid_order(self.order_a))


class DuplicatePaymeIdConstraintTests(_SaleFixtureMixin, TestCase):
    def test_duplicate_payme_transaction_id_rejected(self):
        self._make_pending_order('c', 'SALE-DUP')
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self._make_pending_order('d', 'SALE-DUP')

    def test_null_and_empty_ids_may_repeat(self):
        self._make_pending_order('e', None)
        self._make_pending_order('f', None)
        self._make_pending_order('g', '')
        self._make_pending_order('h', '')
        self.assertEqual(Order.objects.count(), 4)


class StrictItemMatchTests(SimpleTestCase):
    def test_single_item_for_other_sale_is_not_a_match(self):
        item = {'sale_payme_id': 'SALE-A', 'sale_status': 'completed'}
        self.assertIsNone(_find_matching_payme_item([item], {'SALE-B'}))

    def test_exact_match_wins(self):
        a = {'sale_payme_id': 'SALE-A', 'sale_status': 'completed'}
        b = {'sale_payme_id': 'SALE-B', 'sale_status': 'pending'}
        self.assertIs(_find_matching_payme_item([a, b], {'SALE-B'}), b)

    def test_item_merchant_order_id_must_equal_order(self):
        item = {'sale_payme_id': 'SALE-B', 'sale_status': 'completed', 'merchant_order_id': '999'}
        self.assertIsNone(_find_matching_payme_item([item], {'SALE-B'}, order_id=5))
        ok = {'sale_payme_id': 'SALE-B', 'sale_status': 'completed', 'merchant_order_id': '5'}
        self.assertIs(_find_matching_payme_item([ok], {'SALE-B'}, order_id=5), ok)

    @override_settings(
        PAYME_API_KEY='MPL-TEST-KEY',
        PAYME_SELLER_ID='MPL-TEST-KEY',
        PAYME_API_URL='https://live.payme.io/api',
        PAYME_GENERATE_SALE_URL='',
    )
    @patch('services.payme_service.requests.post')
    def test_confirm_with_mismatched_single_item_is_not_found(self, mock_post):
        resp = MagicMock()
        resp.status_code = 200
        resp.text = '{}'
        resp.json.return_value = {
            'status_code': 0,
            'items': [{'sale_payme_id': 'SALE-A', 'sale_status': 'completed'}],
        }
        mock_post.return_value = resp
        result = confirm_payme_sale_status(payme_sale_id='SALE-B')
        self.assertTrue(result['ok'])
        self.assertFalse(result['found'])
        self.assertIsNone(result['status'])


@override_settings(**{**PAYME_IPN_TEST_SETTINGS, 'DEBUG': True, 'PAYME_IS_SANDBOX': True})
class ReconcileStatusTests(_SaleFixtureMixin, TestCase):
    def setUp(self):
        self.order, self.ticket = self._make_pending_order('r', 'SALE-R')
        self.total = self.order.total_paid_by_buyer

    def _confirmed(self, **raw):
        raw.setdefault('sale_price', int(self.total * 100))
        status = raw.pop('_status', 'success')
        return {'ok': True, 'found': True, 'status': status, 'raw': raw, 'error': None}

    def _reconcile(self, confirmed):
        with patch('services.payme_service.confirm_payme_sale_status', return_value=confirmed):
            return reconcile_pending_payme_order_via_api(self.order)

    def test_not_completed_raw_status_with_status_code_zero_is_not_paid(self):
        confirmed = self._confirmed(
            _status='pending', sale_status='not_completed', status_code=0, status='not_completed'
        )
        order = self._reconcile(confirmed)
        order.refresh_from_db()
        self.assertEqual(order.status, 'pending_payment')

    def test_initial_raw_status_with_status_code_zero_is_not_paid(self):
        confirmed = self._confirmed(
            _status='pending', sale_status='initial', status_code=0, status='initial'
        )
        order = self._reconcile(confirmed)
        order.refresh_from_db()
        self.assertEqual(order.status, 'pending_payment')

    def test_lookup_status_wins_over_raw_item_contents(self):
        # confirm said "pending"; raw item must not be re-normalized into success.
        confirmed = self._confirmed(_status='pending', sale_status='completed', status='completed')
        order = self._reconcile(confirmed)
        order.refresh_from_db()
        self.assertEqual(order.status, 'pending_payment')

    def test_success_from_exact_lookup_finalizes(self):
        order = self._reconcile(self._confirmed(sale_status='completed'))
        order.refresh_from_db()
        self.assertEqual(order.status, 'paid')

    def test_reconcile_looks_up_stored_sale_id_only(self):
        with patch(
            'services.payme_service.confirm_payme_sale_status',
            return_value={'ok': True, 'found': False, 'status': None, 'raw': {}, 'error': None},
        ) as spy:
            reconcile_pending_payme_order_via_api(self.order)
        kwargs = spy.call_args.kwargs
        self.assertEqual(kwargs.get('payme_sale_id'), 'SALE-R')
        self.assertFalse(kwargs.get('payme_transaction_id'))
        self.assertEqual(kwargs.get('order_id'), self.order.id)


class NormalizeWebhookStatusTests(SimpleTestCase):
    def _norm(self, **payload):
        return normalize_payme_webhook_status(payload)[1]

    def test_non_success_tokens_are_never_success(self):
        for raw in (
            'not_completed',
            'not-completed',
            'incomplete',
            'uncompleted',
            'initial',
            'pending',
            'created',
            'initialized',
            'sale_pending',
            'sale_initial',
            'not_paid',
            'unpaid',
            'processing',
        ):
            self.assertNotEqual(self._norm(sale_status=raw), 'success', raw)

    def test_status_code_zero_is_not_success(self):
        self.assertNotEqual(self._norm(status_code=0), 'success')
        self.assertNotEqual(self._norm(status_code='0'), 'success')
        self.assertNotEqual(self._norm(status=0), 'success')

    def test_genuine_success_tokens_still_success(self):
        for raw in (
            'success',
            'succeeded',
            'completed',
            'complete',
            'paid',
            'captured',
            'capture',
            'sale',
            'ok',
            'approved',
            'sold',
            'sale-complete',
            'sale_complete',
            'sale_completed',
            'charge_succeeded',
            'payment_completed',
            'COMPLETED',
            'הושלם',
            'שולם',
            'מכירה',
        ):
            self.assertEqual(self._norm(sale_status=raw), 'success', raw)
        self.assertEqual(self._norm(notify_type='sale-complete', status=1), 'success')

    def test_failed_and_authorized_unchanged(self):
        self.assertEqual(self._norm(sale_status='sale_authorized'), 'authorized')
        self.assertEqual(self._norm(sale_status='authorized'), 'authorized')
        self.assertEqual(self._norm(sale_status='declined'), 'failed')
        self.assertEqual(self._norm(sale_status='sale_failed'), 'failed')


class ApiStatusNormalizerTests(SimpleTestCase):
    def test_numeric_zero_and_unpaid_words_are_not_success(self):
        from services.payme_service import _normalize_payme_api_status

        for raw in ('0', '00', 'initial', 'not_completed', 'created', 'pending', 'refunded'):
            self.assertNotEqual(_normalize_payme_api_status(raw), 'success', raw)
        for raw in ('completed', 'success', 'paid', 'captured', 'sale', 'validated'):
            self.assertEqual(_normalize_payme_api_status(raw), 'success', raw)
