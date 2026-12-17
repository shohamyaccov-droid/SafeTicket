"""Critical fixes: guest-order IDOR, email-only download, cookie CSRF, PayMe amount."""
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from users.models import Artist, Event, Order, Ticket
from users.tests.payme_ipn_test_helpers import PAYME_IPN_TEST_SETTINGS, payme_ipn_json_request
from users.payme_views import payme_webhook

User = get_user_model()


class GuestOrderIdorTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.seller = User.objects.create_user(
            username='idor-seller',
            email='idor-seller@example.test',
            password='pass-12345',
            role='seller',
        )
        self.event = Event.objects.create(
            artist=Artist.objects.create(name='IDOR Artist'),
            name='IDOR Show',
            date=timezone.now() + timedelta(days=5),
            venue='Arena',
            city='Tel Aviv',
            country='IL',
        )
        self.ticket = Ticket.objects.create(
            seller=self.seller,
            event=self.event,
            original_price=Decimal('100.00'),
            asking_price=Decimal('100.00'),
            status='sold',
            available_quantity=0,
            pdf_file=SimpleUploadedFile('t.pdf', b'%PDF-1.4 guest', content_type='application/pdf'),
        )
        self.order = Order.objects.create(
            user=None,
            guest_email='guest-buyer@example.test',
            ticket=self.ticket,
            ticket_ids=[self.ticket.pk],
            quantity=1,
            total_amount=Decimal('110.00'),
            status='paid',
            payme_status='success',
            event_name=self.event.name,
        )
        self.account = User.objects.create_user(
            username='idor-new',
            email='guest-buyer@example.test',
            password='pass-12345',
        )
        self.assertFalse(self.account.is_email_verified)

    def test_new_account_cannot_claim_guest_paid_order(self):
        self.client.force_authenticate(self.account)
        status_res = self.client.get(f'/api/users/orders/{self.order.pk}/status/')
        self.assertEqual(status_res.status_code, 404)
        self.assertNotIn('download_token', getattr(status_res, 'data', {}) or {})

        download = self.client.get(f'/api/users/orders/{self.order.pk}/tickets/download/')
        self.assertIn(download.status_code, (403, 404))
        self.assertFalse(download.content.startswith(b'%PDF'))

        pdf = self.client.get(f'/api/users/tickets/{self.ticket.pk}/download_pdf/')
        self.assertIn(pdf.status_code, (403, 404))

        dashboard = self.client.get('/api/users/dashboard/')
        self.assertEqual(dashboard.status_code, 200)
        purchase_ids = [row.get('id') for row in dashboard.data.get('purchases') or []]
        self.assertNotIn(self.order.pk, purchase_ids)

    def test_email_query_does_not_authorize_download_or_status(self):
        anon = APIClient()
        status_res = anon.get(
            f'/api/users/orders/{self.order.pk}/status/',
            {'email': 'guest-buyer@example.test'},
        )
        self.assertEqual(status_res.status_code, 404)
        body = status_res.content.decode()
        self.assertNotIn('download_token', body)

        download = anon.get(
            f'/api/users/orders/{self.order.pk}/tickets/download/',
            {'email': 'guest-buyer@example.test'},
        )
        self.assertIn(download.status_code, (403, 404))
        self.assertFalse(download.content.startswith(b'%PDF'))

    def test_verified_account_still_sees_guest_order(self):
        self.account.is_email_verified = True
        self.account.save(update_fields=['is_email_verified'])
        self.client.force_authenticate(self.account)
        res = self.client.get(f'/api/users/orders/{self.order.pk}/status/')
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.data.get('download_token'))


class CookieCsrfTests(TestCase):
    def test_cookie_payout_update_without_csrf_is_403(self):
        user = User.objects.create_user(
            username='csrf-seller',
            email='csrf-seller@example.test',
            password='pass-12345',
        )
        client = APIClient()
        warmup = client.get('/api/users/csrf/')
        self.assertEqual(warmup.status_code, 200)
        client.cookies['access_token'] = str(RefreshToken.for_user(user).access_token)
        denied = client.post(
            '/api/users/me/upgrade-to-seller/',
            {'phone_number': '0501234567', 'account_holder_name': 'Test', 'accepted_escrow_terms': True},
            format='json',
        )
        self.assertEqual(denied.status_code, 403)
        user.refresh_from_db()
        self.assertNotEqual(user.role, 'seller')

        allowed = client.post(
            '/api/users/me/upgrade-to-seller/',
            {
                'phone_number': '0501234567',
                'account_holder_name': 'Test User',
                'accepted_escrow_terms': True,
                'current_password': 'pass-12345',
                'payout_method': 'bank',
                'bank_name_or_code': '12',
                'branch_number': '123',
                'account_number': '123456',
            },
            format='json',
            HTTP_X_CSRFTOKEN=warmup.json()['csrfToken'],
        )
        self.assertNotEqual(allowed.status_code, 403, allowed.content)


@override_settings(**PAYME_IPN_TEST_SETTINGS)
class PayMeAmountMismatchTests(TestCase):
    def test_api_amount_mismatch_does_not_mark_order_paid(self):
        seller = User.objects.create_user(
            username='amt-seller',
            email='amt-seller@example.test',
            password='pass-12345',
            role='seller',
        )
        buyer = User.objects.create_user(
            username='amt-buyer',
            email='amt-buyer@example.test',
            password='pass-12345',
        )
        event = Event.objects.create(
            artist=Artist.objects.create(name='Amt Artist'),
            name='Amt Show',
            date=timezone.now() + timedelta(days=3),
            venue='Hall',
            city='Haifa',
            country='IL',
        )
        ticket = Ticket.objects.create(
            seller=seller,
            event=event,
            original_price=Decimal('100.00'),
            asking_price=Decimal('100.00'),
            status='reserved',
            available_quantity=1,
        )
        order = Order.objects.create(
            user=buyer,
            ticket=ticket,
            ticket_ids=[ticket.pk],
            quantity=1,
            total_amount=Decimal('110.00'),
            total_paid_by_buyer=Decimal('110.00'),
            currency='ILS',
            status='pending_payment',
            payme_transaction_id='SALE-AMT-1',
            payme_status='initialized',
        )
        payload = {
            'merchant_order_id': str(order.pk),
            'payme_sale_id': 'SALE-AMT-1',
            'transaction_id': 'SALE-AMT-1',
            'sale_price': 11000,
            'currency': 'ILS',
            'status': 'completed',
        }
        request, _signed, _body = payme_ipn_json_request(payload)
        with patch(
            'users.payme_views.confirm_payme_sale_status',
            return_value={
                'ok': True,
                'found': True,
                'status': 'success',
                'raw': {'sale_status': 'completed', 'sale_price': 100},
                'error': None,
            },
        ):
            response = payme_webhook(request)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.data.get('finalized'))
        self.assertEqual(response.data.get('reason'), 'payme_amount_mismatch')
        order.refresh_from_db()
        self.assertEqual(order.status, 'needs_refund')
        self.assertIn('amount_mismatch', order.needs_refund_reason)
        self.assertNotEqual(order.status, 'paid')
