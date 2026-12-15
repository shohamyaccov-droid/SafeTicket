"""Hardening: seller ticket PATCH rules, logout token blacklist, webhook limits, reservation race."""
from datetime import timedelta
from decimal import Decimal

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from users.models import Artist, Event, Order, Ticket, User
from users.views import _release_pending_payment_group_reservations, _restore_order_held_inventory


def _event():
    return Event.objects.create(
        name='Hardening Event', artist=Artist.objects.create(name='Hardening Artist'),
        date=timezone.now() + timedelta(days=30), venue='Arena', city='Tel Aviv', country='IL',
    )


class TicketPatchRulesTests(TestCase):
    def setUp(self):
        self.seller = User.objects.create_user('patch_seller', 'patch_seller@example.test', 'pass-12345', role='seller')
        self.event = _event()
        self.client = APIClient()
        self.client.force_authenticate(self.seller)

    def _ticket(self, status, qty=1, **kw):
        return Ticket.objects.create(
            seller=self.seller, event=self.event, original_price=Decimal('100'), asking_price=Decimal('100'),
            status=status, available_quantity=qty, pdf_file='tickets/p.pdf', **kw,
        )

    def test_patch_sold_ticket_rejected(self):
        t = self._ticket('sold', qty=0)
        res = self.client.patch(f'/api/users/tickets/{t.pk}/', {'row_number': '5'}, format='json')
        self.assertEqual(res.status_code, 400)

    def test_patch_reserved_ticket_rejected(self):
        t = self._ticket('reserved', locked_until=timezone.now() + timedelta(minutes=5))
        res = self.client.patch(f'/api/users/tickets/{t.pk}/', {'row_number': '5'}, format='json')
        self.assertEqual(res.status_code, 400)

    def test_patch_active_ticket_with_pending_order_rejected(self):
        t = self._ticket('active', qty=3)
        Order.objects.create(guest_email='b@example.test', ticket=t, held_ticket=t, held_quantity=1,
                             ticket_ids=[t.pk], total_amount=Decimal('107'), quantity=1, status='pending_payment')
        res = self.client.patch(f'/api/users/tickets/{t.pk}/', {'row_number': '5'}, format='json')
        self.assertEqual(res.status_code, 400)

    def test_patch_non_pdf_file_rejected(self):
        t = self._ticket('active')
        bad = SimpleUploadedFile('evil.pdf', b'<html>not a pdf</html>', content_type='text/html')
        res = self.client.patch(f'/api/users/tickets/{t.pk}/', {'pdf_file': bad}, format='multipart')
        self.assertEqual(res.status_code, 400)

    def test_patch_verification_status_rejected(self):
        t = self._ticket('active')
        res = self.client.patch(f'/api/users/tickets/{t.pk}/', {'verification_status': 'מאומת'}, format='json')
        self.assertEqual(res.status_code, 400)

    def test_patch_active_ticket_valid_change_works(self):
        t = self._ticket('active')
        res = self.client.patch(f'/api/users/tickets/{t.pk}/', {'row_number': '7'}, format='json')
        self.assertEqual(res.status_code, 200, res.content)
        t.refresh_from_db()
        self.assertEqual(t.row_number, '7')


class LogoutBlacklistTests(TestCase):
    def test_refresh_fails_after_logout(self):
        user = User.objects.create_user('lo_user', 'lo_user@example.test', 'pass-12345')
        refresh = str(RefreshToken.for_user(user))
        client = APIClient()
        res = client.post('/api/users/token/refresh/', {'refresh': refresh}, format='json')
        self.assertEqual(res.status_code, 200, res.content)
        # Rotation blacklists the old token; use a fresh one for the logout check.
        refresh2 = str(RefreshToken.for_user(user))
        out = APIClient().post('/api/users/logout/', {'refresh': refresh2}, format='json')
        self.assertEqual(out.status_code, 200)
        res = APIClient().post('/api/users/token/refresh/', {'refresh': refresh2}, format='json')
        self.assertEqual(res.status_code, 401)

    def test_logout_with_garbage_token_still_ok(self):
        out = APIClient().post('/api/users/logout/', {'refresh': 'garbage'}, format='json')
        self.assertEqual(out.status_code, 200)


class PaymeWebhookLimitTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_oversized_body_413(self):
        res = APIClient().post(
            '/api/payments/webhook/payme/', data=b'a=' + b'x' * (300 * 1024),
            content_type='application/x-www-form-urlencoded',
        )
        self.assertEqual(res.status_code, 413)

    def test_throttled_after_limit(self):
        from django.conf import settings as dj_settings
        from django.test import override_settings

        client = APIClient()
        rf = dict(dj_settings.REST_FRAMEWORK)
        rf['DEFAULT_THROTTLE_RATES'] = {**rf.get('DEFAULT_THROTTLE_RATES', {}), 'payme_webhook': '5/minute'}
        with override_settings(REST_FRAMEWORK=rf):
            codes = [client.post('/api/payments/webhook/payme/', {}, format='json').status_code for _ in range(8)]
        self.assertIn(429, codes)
        cache.clear()


class ReservationRaceTests(TestCase):
    def setUp(self):
        self.seller = User.objects.create_user('rr_seller', 'rr_seller@example.test', 'pass-12345', role='seller')
        self.other = User.objects.create_user('rr_other', 'rr_other@example.test', 'pass-12345')
        self.event = _event()

    def _ticket(self, **kw):
        return Ticket.objects.create(
            seller=self.seller, event=self.event, original_price=Decimal('100'), asking_price=Decimal('100'),
            pdf_file='tickets/r.pdf', **kw,
        )

    def test_restore_held_inventory_increments_and_reactivates(self):
        t = self._ticket(status='reserved', available_quantity=2, reserved_by=self.other,
                         locked_until=timezone.now() + timedelta(minutes=5))
        order = Order.objects.create(guest_email='b@example.test', ticket=t, held_ticket=t, held_quantity=1,
                                     ticket_ids=[t.pk], total_amount=Decimal('107'), quantity=1,
                                     status='pending_payment')
        _restore_order_held_inventory(order)
        t.refresh_from_db()
        self.assertEqual(t.available_quantity, 3)
        self.assertEqual(t.status, 'active')
        self.assertIsNone(t.reserved_by)

    def test_release_skips_live_hold_of_other_buyer(self):
        t = self._ticket(status='reserved', available_quantity=1, reserved_by=self.other,
                         locked_until=timezone.now() + timedelta(minutes=5))
        order = Order.objects.create(guest_email='mine@example.test', ticket=t, ticket_ids=[t.pk],
                                     total_amount=Decimal('107'), quantity=1, status='pending_payment')
        _release_pending_payment_group_reservations([t.pk], order=order)
        t.refresh_from_db()
        self.assertEqual(t.status, 'reserved')
        self.assertEqual(t.reserved_by_id, self.other.pk)

    def test_release_frees_own_hold_and_expired_hold(self):
        own = self._ticket(status='reserved', available_quantity=1, reservation_email='mine@example.test',
                           locked_until=timezone.now() + timedelta(minutes=5))
        expired = self._ticket(status='reserved', available_quantity=1, reserved_by=self.other,
                               locked_until=timezone.now() - timedelta(minutes=5))
        order = Order.objects.create(guest_email='Mine@Example.test', ticket=own, ticket_ids=[own.pk, expired.pk],
                                     total_amount=Decimal('107'), quantity=2, status='pending_payment')
        _release_pending_payment_group_reservations([own.pk, expired.pk], order=order)
        own.refresh_from_db()
        expired.refresh_from_db()
        self.assertEqual(own.status, 'active')
        self.assertEqual(expired.status, 'active')
