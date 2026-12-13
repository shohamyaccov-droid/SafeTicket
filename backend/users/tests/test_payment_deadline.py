"""
Server-authoritative 10 minute payment deadline (C) and late successful payment policy (D).

Run: python manage.py test users.tests.test_payment_deadline -v 2
"""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework.test import APIClient

from services.payme_service import build_standard_generate_sale_body
from users.models import Artist, Event, Order, Ticket
from users.order_cleanup import cancel_abandoned_pending_payment_orders
from users.pricing import expected_buy_now_total
from users.tests.payme_ipn_test_helpers import PAYME_IPN_TEST_SETTINGS, payme_ipn_json_request
from users.ticket_status import PAYMENT_HOLD_MINUTES

User = get_user_model()

PAYME_OK_SETTINGS = {**PAYME_IPN_TEST_SETTINGS, 'DEBUG': True, 'PAYME_IS_SANDBOX': True}


def _iso(value):
    dt = parse_datetime(str(value))
    assert dt is not None, value
    return dt if not timezone.is_naive(dt) else timezone.make_aware(dt)


class _Base(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.seller = User.objects.create_user(
            username='dl_seller', email='dl-seller@example.test', password='Pass12345!', role='seller'
        )
        self.buyer = User.objects.create_user(
            username='dl_buyer',
            email='dl-buyer@example.test',
            password='Pass12345!',
            role='buyer',
            first_name='Buyer',
            last_name='Test',
            phone_number='0501234567',
        )
        self.staff = User.objects.create_user(
            username='dl_staff', email='dl-staff@example.test', password='Pass12345!', is_staff=True
        )
        artist = Artist.objects.create(name='Deadline Artist')
        self.event = Event.objects.create(
            artist=artist,
            name='Deadline Event',
            date=timezone.now() + timedelta(days=14),
            venue='Hall',
            city='Tel Aviv',
            country='IL',
        )

    def _ticket(self, **kwargs):
        defaults = dict(
            seller=self.seller,
            event=self.event,
            original_price=Decimal('100.00'),
            asking_price=Decimal('100.00'),
            pdf_file='tickets/pdfs/dl.pdf',
            status='active',
            verification_status='מאומת',
            available_quantity=1,
        )
        defaults.update(kwargs)
        return Ticket.objects.create(**defaults)

    def _checkout(self, ticket):
        self.client.force_authenticate(self.buyer)
        lock = self.client.post(f'/api/users/tickets/{ticket.id}/reserve/', {'quantity': 1}, format='json')
        self.assertEqual(lock.status_code, 200, lock.data)
        total = expected_buy_now_total(ticket.asking_price, 1)
        return self.client.post(
            '/api/users/orders/',
            {
                'ticket': ticket.id,
                'quantity': 1,
                'total_amount': str(total),
                'accepted_terms': True,
                'event_name': self.event.name,
            },
            format='json',
        )

    def _pending_order(self, ticket, *, deadline=None, sale_id='SALE-DL-1', **extra):
        total = expected_buy_now_total(ticket.asking_price, 1)
        return Order.objects.create(
            user=self.buyer,
            ticket=ticket,
            ticket_ids=[ticket.id],
            status='pending_payment',
            total_amount=total,
            total_paid_by_buyer=total,
            currency='ILS',
            quantity=1,
            payme_transaction_id=sale_id,
            payme_status='initialized',
            payment_confirm_token='tok-dl',
            payment_deadline=deadline,
            event_name=self.event.name,
            **extra,
        )


class PaymentDeadlineTests(_Base):
    def test_checkout_sets_deadline_once_and_exposes_server_fields(self):
        ticket = self._ticket()
        before = timezone.now()
        res = self._checkout(ticket)
        self.assertEqual(res.status_code, 201, res.data)
        order = Order.objects.get(pk=res.data['id'])
        self.assertIsNotNone(order.payment_deadline)
        delta = (order.payment_deadline - before).total_seconds()
        self.assertAlmostEqual(delta, PAYMENT_HOLD_MINUTES * 60, delta=10)
        self.assertEqual(_iso(res.data['payment_deadline']), order.payment_deadline)
        self.assertEqual(res.data['lock_expires_at'], res.data['payment_deadline'])
        self.assertAlmostEqual(
            (_iso(res.data['server_now']) - timezone.now()).total_seconds(), 0, delta=10
        )
        ticket.refresh_from_db()
        self.assertEqual(ticket.locked_until, order.payment_deadline)

    def test_reclick_pay_does_not_extend_deadline_or_ticket_lock(self):
        ticket = self._ticket()
        first = self._checkout(ticket)
        self.assertEqual(first.status_code, 201, first.data)
        order = Order.objects.get(pk=first.data['id'])
        earlier = timezone.now() + timedelta(minutes=3)
        Order.objects.filter(pk=order.pk).update(payment_deadline=earlier)
        Ticket.objects.filter(pk=ticket.pk).update(locked_until=earlier)

        total = expected_buy_now_total(ticket.asking_price, 1)
        again = self.client.post(
            '/api/users/orders/',
            {
                'ticket': ticket.id,
                'quantity': 1,
                'total_amount': str(total),
                'accepted_terms': True,
                'event_name': self.event.name,
            },
            format='json',
        )
        self.assertEqual(again.status_code, 201, again.data)
        self.assertEqual(again.data['id'], order.pk)
        order.refresh_from_db()
        ticket.refresh_from_db()
        self.assertEqual(order.payment_deadline, earlier)
        self.assertEqual(ticket.locked_until, earlier)
        self.assertEqual(_iso(again.data['payment_deadline']), earlier)
        self.assertEqual(_iso(again.data['lock_expires_at']), earlier)

    def test_legacy_order_without_deadline_gets_created_at_plus_ten_not_now(self):
        ticket = self._ticket(status='reserved', reserved_by=self.buyer, reserved_at=timezone.now())
        order = self._pending_order(ticket, deadline=None)
        Order.objects.filter(pk=order.pk).update(created_at=timezone.now() - timedelta(minutes=4))
        from users.views import _order_pending_checkout_response

        order.refresh_from_db()
        res = _order_pending_checkout_response(order, None)
        order.refresh_from_db()
        expected = order.created_at + timedelta(minutes=PAYMENT_HOLD_MINUTES)
        self.assertEqual(order.payment_deadline, expected)
        self.assertEqual(_iso(res.data['payment_deadline']), expected)

    def test_order_payment_status_returns_deadline_and_server_now(self):
        ticket = self._ticket(status='reserved', reserved_by=self.buyer, reserved_at=timezone.now())
        deadline = timezone.now() + timedelta(minutes=7)
        order = self._pending_order(ticket, deadline=deadline)
        self.client.force_authenticate(self.buyer)
        res = self.client.get(f'/api/users/orders/{order.id}/status/')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(_iso(res.data['payment_deadline']), deadline)
        self.assertAlmostEqual((_iso(res.data['server_now']) - timezone.now()).total_seconds(), 0, delta=10)

    def test_order_payment_status_deadline_null_when_unset(self):
        ticket = self._ticket(status='reserved', reserved_by=self.buyer, reserved_at=timezone.now())
        order = self._pending_order(ticket, deadline=None)
        self.client.force_authenticate(self.buyer)
        res = self.client.get(f'/api/users/orders/{order.id}/status/')
        self.assertIsNone(res.data['payment_deadline'])
        self.assertTrue(res.data['server_now'])

    @override_settings(PAYME_SELLER_ID='MPL-TEST', PAYME_API_KEY='MPL-TEST', PAYME_IS_SANDBOX=True)
    def test_init_response_has_deadline_and_does_not_move_it(self):
        ticket = self._ticket(status='reserved', reserved_by=self.buyer, reserved_at=timezone.now())
        deadline = timezone.now() + timedelta(minutes=4)
        order = self._pending_order(ticket, deadline=deadline, sale_id=None)
        self.client.force_authenticate(self.buyer)
        with patch(
            'users.payme_views.generate_payme_sale_for_order',
            return_value={'payme_sale_url': 'https://pay.example/x', 'transaction_id': 'SALE-INIT-1', 'raw': {}},
        ) as gen:
            res = self.client.post(
                '/api/users/payments/payme/init/',
                {
                    'order_id': order.id,
                    'success_url': 'https://x.test/ok',
                    'failure_url': 'https://x.test/fail',
                    'buyer_phone': '0501234567',
                },
                format='json',
            )
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(_iso(res.data['payment_deadline']), deadline)
        self.assertTrue(res.data['server_now'])
        order.refresh_from_db()
        self.assertEqual(order.payment_deadline, deadline)
        self.assertEqual(gen.call_count, 1)

    @override_settings(PAYME_SELLER_ID='MPL-TEST', PAYME_API_KEY='MPL-TEST', PAYME_IS_SANDBOX=True)
    def test_init_after_deadline_is_refused(self):
        ticket = self._ticket(status='reserved', reserved_by=self.buyer, reserved_at=timezone.now())
        order = self._pending_order(ticket, deadline=timezone.now() - timedelta(seconds=5), sale_id=None)
        self.client.force_authenticate(self.buyer)
        with patch('users.payme_views.generate_payme_sale_for_order') as gen:
            res = self.client.post(
                '/api/users/payments/payme/init/',
                {
                    'order_id': order.id,
                    'success_url': 'https://x.test/ok',
                    'failure_url': 'https://x.test/fail',
                    'buyer_phone': '0501234567',
                },
                format='json',
            )
        self.assertEqual(res.status_code, 409, res.data)
        self.assertEqual(res.data.get('code'), 'payment_deadline_passed')
        gen.assert_not_called()


@override_settings(PAYME_SELLER_ID='MPL-TEST', PAYME_API_KEY='MPL-TEST')
class ProductNameDeadlineTests(TestCase):
    def test_product_name_contains_jerusalem_time(self):
        deadline = timezone.datetime(2026, 7, 1, 12, 30, tzinfo=ZoneInfo('UTC'))  # 15:30 Asia/Jerusalem (IDT)
        body = build_standard_generate_sale_body(
            amount=Decimal('107.00'),
            ticket_name='TradeTix — Show',
            customer_email='b@example.test',
            order_id='5',
            payment_deadline=deadline,
        )
        self.assertEqual(body['product_name'], 'TradeTix — Show — לתשלום עד 15:30')

    def test_long_name_is_truncated_so_suffix_survives_within_255(self):
        deadline = timezone.datetime(2026, 1, 1, 10, 5, tzinfo=ZoneInfo('UTC'))  # 12:05 IST
        body = build_standard_generate_sale_body(
            amount=Decimal('107.00'),
            ticket_name='א' * 400,
            customer_email='b@example.test',
            order_id='5',
            payment_deadline=deadline,
        )
        self.assertLessEqual(len(body['product_name']), 255)
        self.assertTrue(body['product_name'].endswith(' — לתשלום עד 12:05'))

    def test_without_deadline_name_unchanged_and_no_new_keys(self):
        with_dl = build_standard_generate_sale_body(
            amount=Decimal('107.00'),
            ticket_name='Show',
            customer_email='b@example.test',
            order_id='5',
            payment_deadline=timezone.now(),
        )
        without = build_standard_generate_sale_body(
            amount=Decimal('107.00'), ticket_name='Show', customer_email='b@example.test', order_id='5'
        )
        self.assertEqual(without['product_name'], 'Show')
        self.assertEqual(set(with_dl), set(without))

    def test_generate_for_order_passes_deadline(self):
        from services.payme_service import generate_payme_sale_for_order

        deadline = timezone.now() + timedelta(minutes=10)
        order = Order(
            id=9,
            total_amount=Decimal('107.00'),
            total_paid_by_buyer=Decimal('107.00'),
            quantity=1,
            event_name='Show',
            currency='ILS',
            guest_email='g@example.test',
            payment_deadline=deadline,
        )
        with patch('services.payme_service.generate_payme_sale') as gen:
            gen.return_value = {}
            generate_payme_sale_for_order(
                order,
                buyer_email='g@example.test',
                success_url='https://x/ok',
                failure_url='https://x/no',
                buyer_name='A B',
                buyer_phone='0501234567',
                buyer_first_name='A',
            )
        self.assertEqual(gen.call_args.kwargs.get('payment_deadline'), deadline)


class DeadlineExpiryCleanupTests(_Base):
    def _expired(self, sale_id):
        ticket = self._ticket(
            status='reserved',
            reserved_by=self.buyer,
            reserved_at=timezone.now() - timedelta(minutes=11),
            locked_until=timezone.now() - timedelta(minutes=1),
        )
        order = self._pending_order(
            ticket, deadline=timezone.now() - timedelta(minutes=1), sale_id=sale_id
        )
        return order, ticket

    def _lookup(self, **result):
        base = {'ok': True, 'found': False, 'status': None, 'raw': {}, 'error': None}
        base.update(result)
        return patch('services.payme_service.confirm_payme_sale_status', return_value=base)

    def test_expired_order_cancelled_when_lookup_confirms_not_paid(self):
        order, ticket = self._expired('SALE-EXP-1')
        with self._lookup(found=True, status='pending', raw={'sale_status': 'pending'}) as spy:
            result = cancel_abandoned_pending_payment_orders(older_than_minutes=60)
        order.refresh_from_db()
        ticket.refresh_from_db()
        self.assertEqual(order.status, 'cancelled')
        self.assertEqual(ticket.status, 'active')
        self.assertEqual(result.cancelled, 1)
        self.assertEqual(spy.call_args.kwargs.get('payme_sale_id'), 'SALE-EXP-1')
        self.assertEqual(spy.call_args.kwargs.get('order_id'), order.id)

    def test_expired_order_left_pending_when_lookup_errors(self):
        order, ticket = self._expired('SALE-EXP-2')
        with self._lookup(ok=False, found=False, error='timeout'):
            result = cancel_abandoned_pending_payment_orders(older_than_minutes=60)
        order.refresh_from_db()
        ticket.refresh_from_db()
        self.assertEqual(order.status, 'pending_payment')
        self.assertEqual(ticket.status, 'reserved')
        self.assertEqual(result.cancelled, 0)

    def test_expired_order_not_cancelled_when_sale_is_actually_paid(self):
        order, ticket = self._expired('SALE-EXP-3')
        paid = {
            'found': True,
            'status': 'success',
            'raw': {
                'sale_status': 'completed',
                'sale_price': int(Decimal(order.total_paid_by_buyer) * 100),
            },
        }
        with self._lookup(**paid):
            result = cancel_abandoned_pending_payment_orders(older_than_minutes=60)
        order.refresh_from_db()
        self.assertNotEqual(order.status, 'cancelled')
        self.assertEqual(result.cancelled, 0)

    def test_expired_order_without_sale_id_cancelled_without_lookup(self):
        order, ticket = self._expired(None)
        with self._lookup() as spy:
            cancel_abandoned_pending_payment_orders(older_than_minutes=60)
        order.refresh_from_db()
        self.assertEqual(order.status, 'cancelled')
        spy.assert_not_called()

    def test_order_inside_deadline_is_not_cancelled(self):
        ticket = self._ticket(status='reserved', reserved_by=self.buyer, reserved_at=timezone.now())
        order = self._pending_order(ticket, deadline=timezone.now() + timedelta(minutes=5), sale_id=None)
        Order.objects.filter(pk=order.pk).update(created_at=timezone.now() - timedelta(hours=3))
        cancel_abandoned_pending_payment_orders(older_than_minutes=60)
        order.refresh_from_db()
        self.assertEqual(order.status, 'pending_payment')


@override_settings(**PAYME_OK_SETTINGS)
class LateSuccessfulPaymentTests(_Base):
    def _success_lookup(self, order):
        return {
            'ok': True,
            'found': True,
            'status': 'success',
            'raw': {
                'sale_payme_id': order.payme_transaction_id,
                'sale_status': 'completed',
                'sale_price': int(Decimal(order.total_paid_by_buyer) * 100),
            },
            'error': None,
        }

    def _webhook(self, order):
        payload = {
            'merchant_order_id': str(order.id),
            'payme_sale_id': order.payme_transaction_id,
            'transaction_id': order.payme_transaction_id,
            'sale_price': int(Decimal(order.total_paid_by_buyer) * 100),
            'currency': 'ILS',
            'status': 'completed',
        }
        _request, _signed, body = payme_ipn_json_request(payload)
        with patch('users.payme_views.confirm_payme_sale_status', return_value=self._success_lookup(order)):
            return APIClient().generic(
                'POST', '/api/payments/webhook/payme/', body, content_type='application/json'
            )

    def test_late_success_with_still_free_tickets_finalizes_normally(self):
        ticket = self._ticket(
            status='reserved',
            reserved_by=self.buyer,
            reserved_at=timezone.now() - timedelta(minutes=12),
            locked_until=timezone.now() - timedelta(minutes=2),
        )
        order = self._pending_order(ticket, deadline=timezone.now() - timedelta(minutes=2))
        res = self._webhook(order)
        self.assertEqual(res.status_code, 200, res.content)
        order.refresh_from_db()
        ticket.refresh_from_db()
        self.assertEqual(order.status, 'paid')
        self.assertEqual(ticket.status, 'sold')

    def test_late_success_after_release_back_to_active_finalizes(self):
        ticket = self._ticket(status='active')
        order = self._pending_order(
            ticket, deadline=timezone.now() - timedelta(minutes=2), sale_id='SALE-LATE-2'
        )
        Order.objects.filter(pk=order.pk).update(status='cancelled')
        order.refresh_from_db()
        res = self._webhook(order)
        self.assertEqual(res.status_code, 200, res.content)
        order.refresh_from_db()
        self.assertEqual(order.status, 'paid')

    def _resold_scenario(self, order_status):
        ticket = self._ticket(status='sold', available_quantity=0)
        other_buyer = User.objects.create_user(
            username='dl_other', email='dl-other@example.test', password='Pass12345!'
        )
        Order.objects.create(
            user=other_buyer,
            ticket=ticket,
            ticket_ids=[ticket.id],
            status='paid',
            total_amount=Decimal('107.00'),
            total_paid_by_buyer=Decimal('107.00'),
            quantity=1,
            payme_transaction_id='SALE-OTHER-WINNER',
        )
        order = self._pending_order(
            ticket, deadline=timezone.now() - timedelta(minutes=3), sale_id='SALE-LATE-RESOLD'
        )
        Order.objects.filter(pk=order.pk).update(status=order_status)
        order.refresh_from_db()
        return order, ticket

    def _assert_resold_needs_refund(self, order_status):
        mail.outbox.clear()
        order, ticket = self._resold_scenario(order_status)
        res = self._webhook(order)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertFalse(res.data.get('finalized'))
        self.assertEqual(res.data.get('reason'), 'needs_refund')
        order.refresh_from_db()
        ticket.refresh_from_db()
        self.assertEqual(order.status, 'needs_refund')
        self.assertIsNotNone(order.needs_refund_at)
        self.assertIn('SALE-LATE-RESOLD', order.needs_refund_reason)
        self.assertIn(str(order.total_paid_by_buyer), order.needs_refund_reason)
        self.assertEqual(ticket.status, 'sold')
        recipients = {addr for m in mail.outbox for addr in m.to}
        self.assertIn('dl-buyer@example.test', recipients)
        self.assertIn('dl-staff@example.test', recipients)
        buyer_mail = next(m for m in mail.outbox if 'dl-buyer@example.test' in m.to)
        body = buyer_mail.body + ''.join(a[0] for a in getattr(buyer_mail, 'alternatives', []))
        self.assertIn('החזר מלא', body)

    def test_late_success_with_resold_tickets_pending_order_marks_needs_refund_and_notifies(self):
        self._assert_resold_needs_refund('pending_payment')

    def test_late_success_with_resold_tickets_cancelled_order_marks_needs_refund_and_notifies(self):
        self._assert_resold_needs_refund('cancelled')

    def test_needs_refund_replay_is_idempotent_and_does_not_resend(self):
        order, _ticket = self._resold_scenario('pending_payment')
        self._webhook(order)
        sent = len(mail.outbox)
        res = self._webhook(order)
        self.assertEqual(res.status_code, 200, res.content)
        order.refresh_from_db()
        self.assertEqual(order.status, 'needs_refund')
        self.assertEqual(len(mail.outbox), sent)

    def test_poll_reconcile_late_resold_marks_needs_refund_and_status_shows_it(self):
        order, _ticket = self._resold_scenario('pending_payment')
        self.client.force_authenticate(self.buyer)
        with patch(
            'services.payme_service.confirm_payme_sale_status', return_value=self._success_lookup(order)
        ):
            res = self.client.get(f'/api/users/orders/{order.id}/status/')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data['status'], 'needs_refund')

    def test_admin_lists_needs_refund_filter(self):
        from django.contrib import admin as dj_admin

        from users.models import Order as OrderModel

        model_admin = dj_admin.site._registry[OrderModel]
        self.assertIn('status', model_admin.list_filter)
        self.assertIn('needs_refund_at', list(model_admin.list_display) + list(model_admin.list_filter))
