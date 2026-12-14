"""Security-review fixes: H1, C1, M1, M2, L1, M6."""
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from users.guest_order_tokens import build_guest_order_token
from users.models import Artist, Event, Order, Ticket
from users.pricing import expected_buy_now_total
from users.serializers import OrderSerializer, TicketSerializer

User = get_user_model()

UPGRADE_URL = '/api/users/me/upgrade-to-seller/'
LOGIN_URL = '/api/users/login/'
GUEST_URL = '/api/users/orders/guest/'
CREATE_ORDER_URL = '/api/users/orders/'


def _upgrade_payload(password):
    return {
        'phone_number': '0501234567',
        'account_holder_name': 'ישראל ישראלי',
        'id_number': '123456782',
        'bank_name_or_code': '10',
        'branch_number': '123',
        'account_number': '987654',
        'accepted_escrow_terms': True,
        'current_password': password,
    }


class _Base(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)


class SellerBankChangeLockoutTests(_Base):
    def setUp(self):
        super().setUp()
        self.client = APIClient()
        self.user = User.objects.create_user(
            username='h1-user', email='h1@example.test', password='right-pass-1', role='buyer',
        )
        self.client.force_authenticate(self.user)

    @mock.patch('users.throttles.SellerBankChangeScopedThrottle.allow_request', return_value=True)
    def test_five_wrong_passwords_then_429_even_with_correct_password(self, _allow):
        for _ in range(5):
            res = self.client.post(UPGRADE_URL, _upgrade_payload('wrong'), format='json')
            self.assertEqual(res.status_code, 400, res.content)
        res = self.client.post(UPGRADE_URL, _upgrade_payload('right-pass-1'), format='json')
        self.assertEqual(res.status_code, 429, res.content)
        self.user.refresh_from_db()
        self.assertEqual(self.user.role, 'buyer')
        self.assertIn('ניסיונות', res.data['detail'])

    def test_success_resets_counter(self):
        for _ in range(3):
            self.client.post(UPGRADE_URL, _upgrade_payload('wrong'), format='json')
        res = self.client.post(UPGRADE_URL, _upgrade_payload('right-pass-1'), format='json')
        self.assertEqual(res.status_code, 200, res.content)
        self.assertIsNone(cache.get(f'seller_bank_pw_fail:{self.user.pk}'))

    def test_scoped_throttle_limits_requests_per_hour(self):
        for _ in range(5):
            res = self.client.post(UPGRADE_URL, _upgrade_payload('right-pass-1'), format='json')
            self.assertEqual(res.status_code, 200, res.content)
        res = self.client.post(UPGRADE_URL, _upgrade_payload('right-pass-1'), format='json')
        self.assertEqual(res.status_code, 429)


class LoginAccountLockoutTests(_Base):
    def setUp(self):
        super().setUp()
        self.client = APIClient()
        self.user = User.objects.create_user(
            username='m6-user', email='m6@example.test', password='right-pass-1',
        )

    def test_ten_failures_lock_account_then_429(self):
        for _ in range(10):
            res = self.client.post(
                LOGIN_URL, {'username': 'm6-user', 'password': 'bad'}, format='json',
            )
            self.assertEqual(res.status_code, 401, res.content)
        res = self.client.post(
            LOGIN_URL, {'username': 'M6-User ', 'password': 'right-pass-1'}, format='json',
        )
        # Case-insensitive counter key; correct password still blocked while locked.
        self.assertEqual(res.status_code, 429, res.content)
        self.assertIn('ניסיונות', res.data['detail'])

    def test_other_account_unaffected(self):
        User.objects.create_user(username='m6-other', email='o@example.test', password='pw-12345')
        for _ in range(10):
            self.client.post(LOGIN_URL, {'username': 'm6-user', 'password': 'bad'}, format='json')
        res = self.client.post(
            LOGIN_URL, {'username': 'm6-other', 'password': 'pw-12345'}, format='json',
        )
        self.assertEqual(res.status_code, 200, res.content)

    def test_success_clears_counter(self):
        for _ in range(3):
            self.client.post(LOGIN_URL, {'username': 'm6-user', 'password': 'bad'}, format='json')
        res = self.client.post(
            LOGIN_URL, {'username': 'm6-user', 'password': 'right-pass-1'}, format='json',
        )
        self.assertEqual(res.status_code, 200, res.content)
        for _ in range(9):
            self.client.post(LOGIN_URL, {'username': 'm6-user', 'password': 'bad'}, format='json')
        res = self.client.post(
            LOGIN_URL, {'username': 'm6-user', 'password': 'right-pass-1'}, format='json',
        )
        self.assertEqual(res.status_code, 200, res.content)


class OrderSerializerPaymeIdTests(_Base):
    def test_payme_transaction_id_not_exposed(self):
        self.assertNotIn('payme_transaction_id', OrderSerializer().fields)
        self.assertIn('payme_status', OrderSerializer().fields)


class _TicketMixin:
    def make_ticket(self, **kw):
        seller = User.objects.create_user(
            username=f'sr-seller-{User.objects.count()}', email=f'sr{User.objects.count()}@example.test',
            password='pass-12345', role='seller',
        )
        artist, _ = Artist.objects.get_or_create(name='SR Artist')
        event, _ = Event.objects.get_or_create(
            name='SR Event',
            defaults={
                'artist': artist, 'date': timezone.now() + timedelta(days=20),
                'venue': 'ישראל', 'city': 'תל אביב', 'country': 'IL',
            },
        )
        defaults = dict(
            seller=seller, event=event, event_name=event.name, event_date=event.date,
            venue=event.venue, original_price=Decimal('100'), asking_price=Decimal('100'),
            available_quantity=1, status='active', verification_status='מאומת',
            pdf_file='tickets/sr.pdf',
        )
        defaults.update(kw)
        return Ticket.objects.create(**defaults)


class GuestPendingCheckoutOwnershipTests(_Base, _TicketMixin):
    EMAIL = 'victim@example.test'

    def setUp(self):
        super().setUp()
        self.client = APIClient()
        self.ticket = self.make_ticket(available_quantity=1)

    def _payload(self, **extra):
        data = {
            'guest_first_name': 'G', 'guest_last_name': 'B', 'guest_email': self.EMAIL,
            'guest_phone': '0501234567', 'ticket_id': self.ticket.id,
            'total_amount': str(expected_buy_now_total(Decimal('100'), 1)),
            'quantity': 1, 'event_name': 'SR Event', 'accepted_terms': True,
        }
        data.update(extra)
        return data

    def _first(self):
        res = self.client.post(GUEST_URL, self._payload(), format='json')
        self.assertEqual(res.status_code, 201, res.data)
        return res.data

    def test_resubmit_without_proof_gets_409_and_no_tokens(self):
        first = self._first()
        res = APIClient().post(GUEST_URL, self._payload(), format='json')
        self.assertEqual(res.status_code, 409, res.data)
        body = str(res.data)
        for leaked in ('payment_confirm_token', 'order_access_token', 'guest_order_token'):
            self.assertNotIn(leaked, res.data)
        self.assertNotIn(first['payment_confirm_token'], body)
        self.assertEqual(Order.objects.count(), 1)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, 'reserved')

    def test_resubmit_with_guest_order_token_returns_existing(self):
        first = self._first()
        res = self.client.post(
            GUEST_URL, self._payload(guest_order_token=first['guest_order_token']), format='json',
        )
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data['id'], first['id'])
        self.assertEqual(Order.objects.count(), 1)

    def test_resubmit_with_payment_confirm_token_returns_existing(self):
        first = self._first()
        res = self.client.post(
            GUEST_URL, self._payload(payment_confirm_token=first['payment_confirm_token']),
            format='json',
        )
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data['id'], first['id'])

    def test_token_for_other_order_rejected(self):
        first = self._first()
        bogus = build_guest_order_token(first['id'] + 999, self.EMAIL)
        res = self.client.post(GUEST_URL, self._payload(guest_order_token=bogus), format='json')
        self.assertEqual(res.status_code, 409, res.data)


class CreateOrderDoubleSubmitTests(_Base, _TicketMixin):
    def test_duplicate_submit_does_not_report_extended_hold(self):
        buyer = User.objects.create_user(
            username='m2-buyer', email='m2@example.test', password='pass-12345', role='buyer',
        )
        ticket = self.make_ticket(available_quantity=1)
        client = APIClient()
        client.force_authenticate(buyer)
        payload = {
            'ticket': ticket.id, 'ticket_id': ticket.id, 'quantity': 1, 'event_name': 'SR Event',
            'total_amount': str(expected_buy_now_total(Decimal('100'), 1)),
            'accepted_terms': True,
        }
        first = client.post(CREATE_ORDER_URL, payload, format='json')
        self.assertEqual(first.status_code, 201, getattr(first, 'data', first.content))
        order = Order.objects.get(pk=first.data['id'])
        deadline_before = order.payment_deadline
        with mock.patch('users.views.extend_payment_hold_for_ticket_ids') as ext:
            second = client.post(CREATE_ORDER_URL, payload, format='json')
        self.assertEqual(second.status_code, 201, getattr(second, 'data', second.content))
        ext.assert_not_called()
        self.assertEqual(second.data['id'], first.data['id'])
        self.assertEqual(Order.objects.count(), 1)
        order.refresh_from_db()
        self.assertEqual(order.payment_deadline, deadline_before)
        self.assertEqual(second.data['lock_expires_at'], deadline_before.isoformat())


class CreateOrderGroupRollbackTests(_Base, _TicketMixin):
    def test_group_reserve_failure_rolls_back_partial_reservations(self):
        buyer = User.objects.create_user(
            username='m1-buyer', email='m1@example.test', password='pass-12345', role='buyer',
        )
        t1 = self.make_ticket(listing_group_id='grp-m1')
        t2 = self.make_ticket(listing_group_id='grp-m1', seller=t1.seller)
        client = APIClient()
        client.force_authenticate(buyer)

        def _partial_then_fail(rows, **kw):
            Ticket.objects.filter(pk=rows[0].pk).update(status='reserved', reserved_by=buyer)
            raise ValueError('gone')

        with mock.patch('users.views._reserve_rows_for_pending_checkout', side_effect=_partial_then_fail):
            res = client.post(
                CREATE_ORDER_URL,
                {
                    'ticket': t1.id, 'ticket_id': t1.id, 'listing_group_id': 'grp-m1',
                    'quantity': 2, 'event_name': 'SR Event',
                    'total_amount': str(expected_buy_now_total(Decimal('100'), 2)),
                    'accepted_terms': True,
                },
                format='json',
            )
        self.assertEqual(res.status_code, 400, getattr(res, 'data', res.content))
        for t in (t1, t2):
            t.refresh_from_db()
            self.assertEqual(t.status, 'active')
            self.assertIsNone(t.reserved_by_id)


class ListingFrozenAskingPriceTests(_Base, _TicketMixin):
    def test_asking_price_is_frozen_field(self):
        self.assertIn('asking_price', TicketSerializer._FROZEN_LISTING_FIELDS)

    def test_asking_price_edit_blocked_when_listing_busy(self):
        from rest_framework import serializers as drf_serializers

        ticket = self.make_ticket()
        Order.objects.create(
            user=None, guest_email='x@example.test', ticket=ticket, quantity=1,
            total_amount=Decimal('107'), status='pending_payment', ticket_ids=[ticket.pk],
            event_name='SR Event',
        )
        ser = TicketSerializer(ticket, data={'asking_price': '5'}, partial=True)
        if ser.is_valid():
            with self.assertRaises(drf_serializers.ValidationError):
                ser.save()
        else:
            self.assertTrue(ser.errors)
        ticket.refresh_from_db()
        self.assertEqual(ticket.asking_price, Decimal('100'))
