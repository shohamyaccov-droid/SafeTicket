"""Security fixes from docs/REVIEW-2026-12-14.md section 2 (items 5-9)."""
import os
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import signing
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone
from rest_framework.request import Request
from rest_framework.settings import api_settings
from rest_framework.test import APIClient, APIRequestFactory

from users import production_safety
from users.guest_order_tokens import build_guest_order_token, verify_guest_order_token
from users.models import Artist, Event, Order, Ticket
from users.serializers import TicketSerializer

User = get_user_model()


def _make_ticket(seller, **kw):
    artist, _ = Artist.objects.get_or_create(name='Audit Artist')
    event, _ = Event.objects.get_or_create(
        name='Audit Show',
        defaults={
            'artist': artist,
            'date': timezone.now() + timedelta(days=10),
            'venue': 'ישראל',
            'city': 'תל אביב',
            'country': 'IL',
        },
    )
    defaults = dict(
        seller=seller,
        event=event,
        original_price=Decimal('100'),
        asking_price=Decimal('100'),
        status='active',
        available_quantity=2,
        verification_status='מאומת',
        pdf_file='tickets/pdfs/audit.pdf',
    )
    defaults.update(kw)
    return Ticket.objects.create(**defaults)


class GuestOrderTokenTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        seller = User.objects.create_user(username='gt-seller', email='gt-s@example.test', password='pass', role='seller')
        self.ticket = _make_ticket(seller, status='sold')
        self.order = Order.objects.create(
            user=None,
            guest_email='Guest-Receipt@example.test',
            ticket=self.ticket,
            quantity=1,
            total_amount=Decimal('107.00'),
            status='paid',
            ticket_ids=[self.ticket.pk],
            event_name='Audit Show',
        )
        self.url = f'/api/users/orders/{self.order.pk}/receipt/'

    def test_token_roundtrip_and_binding(self):
        tok = build_guest_order_token(self.order.pk, 'A@b.c')
        self.assertTrue(verify_guest_order_token(tok, self.order.pk, 'a@B.c'))
        self.assertFalse(verify_guest_order_token(tok, self.order.pk + 1, 'a@b.c'))
        self.assertFalse(verify_guest_order_token(tok, self.order.pk, 'x@b.c'))
        self.assertFalse(verify_guest_order_token('', self.order.pk, 'a@b.c'))

    def test_token_expires_after_30_days(self):
        tok = build_guest_order_token(self.order.pk, 'a@b.c')
        with mock.patch('django.core.signing.time.time', return_value=__import__('time').time() + 31 * 86400):
            self.assertFalse(verify_guest_order_token(tok, self.order.pk, 'a@b.c'))

    def test_token_with_other_salt_rejected(self):
        tok = signing.dumps({'o': self.order.pk, 'e': 'a@b.c'}, salt='other')
        self.assertFalse(verify_guest_order_token(tok, self.order.pk, 'a@b.c'))

    def test_receipt_email_only_is_401(self):
        res = self.client.get(self.url, {'email': self.order.guest_email})
        self.assertEqual(res.status_code, 401)

    def test_receipt_wrong_token_is_404(self):
        bad = build_guest_order_token(self.order.pk, 'someone@else.test')
        res = self.client.get(self.url, {'email': self.order.guest_email, 'token': bad})
        self.assertEqual(res.status_code, 404)

    def test_receipt_valid_token_ok(self):
        tok = build_guest_order_token(self.order.pk, self.order.guest_email)
        res = self.client.get(self.url, {'email': self.order.guest_email, 'token': tok})
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()['order_id'], self.order.pk)

    def test_authenticated_owner_needs_no_token(self):
        buyer = User.objects.create_user(username='gt-buyer', email='gt-b@example.test', password='pass')
        self.order.user = buyer
        self.order.save(update_fields=['user'])
        self.client.force_authenticate(buyer)
        res = self.client.get(self.url)
        self.assertEqual(res.status_code, 200, res.content)


class TicketEditLockTests(TestCase):
    def setUp(self):
        self.seller = User.objects.create_user(username='edit-s', email='edit-s@example.test', password='pass', role='seller')
        self.client = APIClient()
        self.client.force_authenticate(self.seller)

    def _patch(self, ticket, data, **kw):
        data = {'il_legal_declaration': 'true', **data}
        return self.client.patch(f'/api/users/tickets/{ticket.pk}/', data, format='multipart', **kw)

    def _pdf(self):
        return SimpleUploadedFile('new.pdf', b'%PDF-1.4\n%%EOF\n', content_type='application/pdf')

    def test_sold_ticket_price_and_quantity_frozen(self):
        t = _make_ticket(self.seller, status='sold')
        res = self._patch(t, {'original_price': '1.00', 'available_quantity': '5'})
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn('לא ניתן לערוך', str(res.json()))
        t.refresh_from_db()
        self.assertEqual(t.original_price, Decimal('100'))

    def test_ticket_with_paid_order_frozen_even_if_active(self):
        t = _make_ticket(self.seller)
        Order.objects.create(
            user=None, guest_email='x@example.test', ticket=t, quantity=1,
            total_amount=Decimal('107'), status='paid', ticket_ids=[t.pk], event_name='Audit Show',
        )
        res = self._patch(t, {'original_price': '1.00'})
        self.assertEqual(res.status_code, 400, res.content)

    def test_live_reservation_frozen(self):
        t = _make_ticket(self.seller, status='reserved', locked_until=timezone.now() + timedelta(minutes=5))
        res = self._patch(t, {'original_price': '1.00'})
        self.assertEqual(res.status_code, 400, res.content)

    def test_pdf_swap_after_approval_blocked(self):
        t = _make_ticket(self.seller, status='active')
        res = self._patch(t, {'pdf_file': self._pdf(), 'original_price': '100.00'})
        self.assertIn('לאחר אישור', str(res.json()))
        self.assertEqual(res.status_code, 400, res.content)
        t.refresh_from_db()
        self.assertEqual(t.pdf_file.name, 'tickets/pdfs/audit.pdf')

    def test_pending_ticket_still_editable(self):
        t = _make_ticket(self.seller, status='pending_approval', verification_status='ממתין לאישור')
        res = self._patch(t, {'original_price': '90.00'})
        self.assertEqual(res.status_code, 200, res.content)
        t.refresh_from_db()
        self.assertEqual(t.original_price, Decimal('90.00'))

    def test_non_owner_still_403(self):
        other = User.objects.create_user(username='edit-o', email='edit-o@example.test', password='pass')
        t = _make_ticket(self.seller)
        self.client.force_authenticate(other)
        res = self._patch(t, {'original_price': '1.00'})
        self.assertEqual(res.status_code, 403)

    def test_serializer_blocks_direct_update_on_sold(self):
        t = _make_ticket(self.seller, status='sold')
        from rest_framework.exceptions import ValidationError

        with self.assertRaises(ValidationError):
            TicketSerializer().update(t, {'original_price': Decimal('5.00')})
        t.refresh_from_db()
        self.assertEqual(t.original_price, Decimal('100'))


class NumProxiesTests(SimpleTestCase):
    def test_setting_wired_into_rest_framework(self):
        from django.conf import settings
        self.assertIn('NUM_PROXIES', settings.REST_FRAMEWORK)
        self.assertEqual(settings.REST_FRAMEWORK['NUM_PROXIES'], settings.NUM_PROXIES)

    def test_throttle_ident_uses_num_proxies(self):
        from users.throttles import AuthLoginScopedThrottle

        rf = APIRequestFactory()
        req = Request(rf.get('/', HTTP_X_FORWARDED_FOR='6.6.6.6, 1.2.3.4', REMOTE_ADDR='10.0.0.1'))
        with override_settings(REST_FRAMEWORK={**__import__('django.conf', fromlist=['settings']).settings.REST_FRAMEWORK, 'NUM_PROXIES': 1}):
            self.assertEqual(AuthLoginScopedThrottle().get_ident(req), '1.2.3.4')

    def _reload_value(self, env, debug):
        # Mirror the settings expression without re-importing settings.
        raw = (env or '').strip()
        if raw:
            try:
                return max(int(raw), 0)
            except ValueError:
                return None if debug else 1
        return None if debug else 1

    def test_settings_source_has_env_logic(self):
        from pathlib import Path
        from django.conf import settings
        text = (Path(settings.BASE_DIR) / 'safeticket' / 'settings.py').read_text(encoding='utf-8')
        self.assertIn("os.environ.get('NUM_PROXIES')", text)
        self.assertIn("'NUM_PROXIES': NUM_PROXIES", text)

    def test_render_yaml_documents_num_proxies(self):
        from pathlib import Path
        from django.conf import settings
        text = (Path(settings.BASE_DIR).parent / 'render.yaml').read_text(encoding='utf-8')
        self.assertIn('key: NUM_PROXIES', text)


class QaBotGateTests(TestCase):
    def test_locked_production_never_allows(self):
        with mock.patch.object(production_safety, 'is_production_locked', return_value=True):
            with override_settings(DEBUG=True):
                with mock.patch.dict(os.environ, {'ALLOW_QA_BOT': '1'}):
                    self.assertFalse(production_safety.qa_bot_allowed())

    def test_unlocked_requires_debug_or_env(self):
        with mock.patch.object(production_safety, 'is_production_locked', return_value=False), \
                mock.patch.object(production_safety, '_running_tests', return_value=False):
            with override_settings(DEBUG=False):
                with mock.patch.dict(os.environ, {'ALLOW_QA_BOT': ''}):
                    self.assertFalse(production_safety.qa_bot_allowed())
                with mock.patch.dict(os.environ, {'ALLOW_QA_BOT': '1'}):
                    self.assertTrue(production_safety.qa_bot_allowed())
            with override_settings(DEBUG=True):
                self.assertTrue(production_safety.qa_bot_allowed())

    def test_seed_qa_user_skipped_when_not_allowed(self):
        import sys
        sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parents[2]))
        try:
            import seed_production
        finally:
            sys.path.pop(0)
        # Ticket.seller is PROTECT: remove the bot's listings (and their offers) first.
        from users.catalog_cleanup import delete_tickets
        delete_tickets(Ticket.objects.filter(seller__username='qa_bot'))
        User.objects.filter(username='qa_bot').delete()
        with mock.patch.object(production_safety, 'qa_bot_allowed', return_value=False):
            seed_production.seed_qa_user()
        self.assertFalse(User.objects.filter(username='qa_bot').exists())
        with mock.patch.object(production_safety, 'qa_bot_allowed', return_value=True):
            seed_production.seed_qa_user()
        self.assertTrue(User.objects.filter(username='qa_bot', is_superuser=True).exists())


class GuestCheckoutResponseTokenTests(TestCase):
    def test_pending_response_includes_guest_order_token_for_guest_only(self):
        from users.views import _order_pending_checkout_response

        seller = User.objects.create_user(username='gr-seller', email='gr-s@example.test', password='pass', role='seller')
        ticket = _make_ticket(seller, status='reserved')
        guest = Order.objects.create(
            user=None, guest_email='gr@example.test', ticket=ticket, quantity=1,
            total_amount=Decimal('107'), status='pending_payment', ticket_ids=[ticket.pk], event_name='Audit Show',
        )
        req = APIRequestFactory().post('/')
        data = _order_pending_checkout_response(guest, req).data
        self.assertTrue(verify_guest_order_token(data['guest_order_token'], guest.pk, 'gr@example.test'))
        buyer = User.objects.create_user(username='gr-buyer', email='gr-b@example.test', password='pass')
        owned = Order.objects.create(
            user=buyer, ticket=ticket, quantity=1, total_amount=Decimal('107'),
            status='pending_payment', ticket_ids=[ticket.pk], event_name='Audit Show',
        )
        self.assertNotIn('guest_order_token', _order_pending_checkout_response(owned, req).data)
