import hashlib
import hmac
import json
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIRequestFactory, force_authenticate

from users.models import Artist, Event, Order, Ticket
from users.payme_views import payme_webhook
from users.pricing import expected_buy_now_total
from users.tests.payme_ipn_test_helpers import MockPayMeSaleConfirmMixin
from users.views import TicketViewSet, create_order


User = get_user_model()


def _signed_payme_request(payload, secret='whsec_test'):
    body = json.dumps(payload, separators=(',', ':')).encode('utf-8')
    signature = hmac.new(secret.encode('utf-8'), body, hashlib.sha256).hexdigest()
    return APIRequestFactory().post(
        '/api/payments/webhook/payme/',
        data=body,
        content_type='application/json',
        HTTP_X_PAYME_SIGNATURE=signature,
    )


class PaymentScaryCaseTests(MockPayMeSaleConfirmMixin, TestCase):
    def setUp(self):
        self.factory = APIRequestFactory()
        self.seller = User.objects.create_user(
            username='seller-scary',
            email='seller-scary@example.com',
            password='pass',
            role='seller',
        )
        self.buyer = User.objects.create_user(
            username='buyer-scary',
            email='buyer-scary@example.com',
            password='pass',
        )
        self.other_buyer = User.objects.create_user(
            username='buyer-attacker',
            email='buyer-attacker@example.com',
            password='pass',
        )
        self.artist = Artist.objects.create(name='Scary Artist')
        self.event = Event.objects.create(
            artist=self.artist,
            name='Scary Show',
            date=timezone.now() + timedelta(days=30),
            venue='Arena',
            city='Tel Aviv',
            country='IL',
        )

    def _ticket(self, **overrides):
        base = {
            'seller': self.seller,
            'event': self.event,
            'original_price': Decimal('100'),
            'asking_price': Decimal('100'),
            'pdf_file': 'tickets/pdfs/test.pdf',
            'status': 'reserved',
            'verification_status': 'מאומת',
            'available_quantity': 1,
            'reserved_by': self.buyer,
            'reserved_at': timezone.now(),
        }
        base.update(overrides)
        return Ticket.objects.create(**base)

    @override_settings(DEBUG=True, PAYME_IS_SANDBOX=True, PAYME_WEBHOOK_SECRET='whsec_test')
    def test_payme_duplicate_success_webhook_is_idempotent(self):
        ticket = self._ticket()
        order = Order.objects.create(
            user=self.buyer,
            ticket=ticket,
            ticket_ids=[ticket.id],
            status='pending_payment',
            total_amount=Decimal('115.00'),
            currency='ILS',
            quantity=1,
            payme_transaction_id='txn_dup_123',
            payme_status='initialized',
            payment_confirm_token='token',
        )
        payload = {
            'merchant_order_id': str(order.id),
            'transaction_id': 'txn_dup_123',
            'sale_price': 11500,
            'currency': 'ILS',
            'status': 'authorized',
        }

        first = payme_webhook(_signed_payme_request(payload))
        second = payme_webhook(_signed_payme_request(payload))

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        order.refresh_from_db()
        ticket.refresh_from_db()
        self.assertEqual(order.status, 'paid')
        self.assertIsNone(order.payment_confirm_token)
        self.assertEqual(ticket.status, 'sold')
        self.assertEqual(Order.objects.filter(pk=order.pk).count(), 1)

    @override_settings(DEBUG=True, PAYME_IS_SANDBOX=True, PAYME_WEBHOOK_SECRET='whsec_test')
    def test_paid_order_webhook_reconciles_unsold_ticket(self):
        ticket = self._ticket(status='active', reserved_by=None, reserved_at=None, available_quantity=1)
        order = Order.objects.create(
            user=self.buyer,
            ticket=ticket,
            ticket_ids=[ticket.id],
            status='paid',
            total_amount=Decimal('115.00'),
            currency='ILS',
            quantity=1,
            payme_transaction_id='txn_paid_reconcile',
            payme_status='success',
        )
        payload = {
            'merchant_order_id': str(order.id),
            'transaction_id': 'txn_paid_reconcile',
            'sale_price': 11500,
            'currency': 'ILS',
            'status': 'authorized',
        }

        response = payme_webhook(_signed_payme_request(payload))

        self.assertEqual(response.status_code, 200)
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, 'sold')
        self.assertEqual(ticket.available_quantity, 0)

    @override_settings(DEBUG=True, PAYME_IS_SANDBOX=True, PAYME_WEBHOOK_SECRET='whsec_test')
    def test_payme_finalize_failure_is_not_silent_success(self):
        ticket = self._ticket(reserved_at=timezone.now() - timedelta(hours=2))
        order = Order.objects.create(
            user=self.buyer,
            ticket=ticket,
            ticket_ids=[ticket.id],
            status='pending_payment',
            total_amount=Decimal('115.00'),
            currency='ILS',
            quantity=1,
            payme_transaction_id='txn_expired_reservation',
            payme_status='initialized',
            payment_confirm_token='token',
        )
        payload = {
            'merchant_order_id': str(order.id),
            'transaction_id': 'txn_expired_reservation',
            'sale_price': 11500,
            'currency': 'ILS',
            'status': 'authorized',
        }

        response = payme_webhook(_signed_payme_request(payload))

        # Policy D: PayMe confirmed the money after the hold lapsed, but the ticket is still
        # reserved by this very buyer (nobody else took it) -> finalize normally. The old
        # behaviour (bare 409, payment dropped) was the bug.
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data.get('finalized'))
        order.refresh_from_db()
        ticket.refresh_from_db()
        self.assertEqual(order.status, 'paid')
        self.assertEqual(ticket.status, 'sold')

    @override_settings(DEBUG=True, PAYME_IS_SANDBOX=True, PAYME_WEBHOOK_SECRET='whsec_test')
    def test_payme_late_success_with_taken_ticket_is_flagged_not_silently_dropped(self):
        ticket = self._ticket(
            reserved_at=timezone.now() - timedelta(hours=2),
            status='sold',
            available_quantity=0,
            reserved_by=None,
        )
        order = Order.objects.create(
            user=self.buyer,
            ticket=ticket,
            ticket_ids=[ticket.id],
            status='pending_payment',
            total_amount=Decimal('115.00'),
            currency='ILS',
            quantity=1,
            payme_transaction_id='txn_expired_resold',
            payme_status='initialized',
            payment_confirm_token='token',
        )
        payload = {
            'merchant_order_id': str(order.id),
            'transaction_id': 'txn_expired_resold',
            'sale_price': 11500,
            'currency': 'ILS',
            'status': 'authorized',
        }

        response = payme_webhook(_signed_payme_request(payload))

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.data.get('finalized'))
        self.assertEqual(response.data.get('reason'), 'needs_refund')
        order.refresh_from_db()
        self.assertEqual(order.status, 'needs_refund')

    def test_guest_release_attack_does_not_release_reservation(self):
        ticket = self._ticket(
            reserved_by=None,
            reservation_email='victim@example.com',
        )
        view = TicketViewSet.as_view({'post': 'release_reservation'})

        request = self.factory.post(
            f'/tickets/{ticket.id}/release_reservation/',
            {'email': 'attacker@example.com'},
            format='json',
        )
        response = view(request, pk=ticket.id)

        self.assertIn(response.status_code, (401, 403))
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, 'reserved')
        self.assertEqual(ticket.reservation_email, 'victim@example.com')

    def test_checkout_double_click_reuses_existing_pending_order(self):
        ticket = self._ticket()
        total = str(expected_buy_now_total(ticket.asking_price, 1))
        payload = {
            'ticket': ticket.id,
            'total_amount': total,
            'quantity': 1,
            'accepted_terms': True,
        }

        req1 = self.factory.post('/api/users/orders/', payload, format='json')
        force_authenticate(req1, user=self.buyer)
        res1 = create_order(req1)
        self.assertEqual(res1.status_code, 201)

        req2 = self.factory.post('/api/users/orders/', payload, format='json')
        force_authenticate(req2, user=self.buyer)
        res2 = create_order(req2)

        self.assertEqual(res2.status_code, 201)
        self.assertEqual(res2.data['id'], res1.data['id'])
        self.assertEqual(
            Order.objects.filter(user=self.buyer, status='pending_payment', ticket_ids=[ticket.id]).count(),
            1,
        )
