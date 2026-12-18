"""Security hardening batch: guest offers, listing edits, lockout scope, masking, PDF active content."""
import json
from datetime import timedelta
from decimal import Decimal
from io import BytesIO

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone
from pypdf import PdfWriter
from pypdf.generic import DictionaryObject, NameObject, TextStringObject
from rest_framework.test import APIClient

from users.models import Artist, Event, Offer, Order, Ticket, User
from users.serializers import mask_payout_details
from users.ticket_download_tokens import _MAX_AGE_SECONDS
from users.views import HE_OFFER_LOGIN_REQUIRED, HE_PDF_ACTIVE_CONTENT, _pdf_has_active_content


def _event(country='IL'):
    return Event.objects.create(
        name='Hardening Show', artist=Artist.objects.create(name=f'Hard Artist {country}{Event.objects.count()}'),
        date=timezone.now() + timedelta(days=30), venue='Arena', city='Tel Aviv', country=country,
    )


def _ticket(seller, event, status='active', **kw):
    return Ticket.objects.create(
        seller=seller, event=event, original_price=Decimal('100'), asking_price=Decimal('100'),
        status=status, available_quantity=1, pdf_file='tickets/p.pdf', **kw,
    )


class GuestOfferHijackTests(TestCase):
    def setUp(self):
        self.seller = User.objects.create_user('go_seller', 'go_seller@example.test', 'pass-12345', role='seller')
        self.buyer = User.objects.create_user('go_buyer', 'go_buyer@example.test', 'pass-12345')
        self.ticket = _ticket(self.seller, _event())
        now = timezone.now()
        self.offer = Offer.objects.create(
            buyer=self.buyer, ticket=self.ticket, amount=Decimal('90'), quantity=1, status='accepted',
            expires_at=now + timedelta(hours=48), accepted_at=now, checkout_expires_at=now + timedelta(hours=24),
        )
        self.api = APIClient()

    def test_guest_checkout_with_offer_id_requires_login(self):
        res = self.api.post('/api/users/orders/guest/', {
            'offer_id': self.offer.id, 'guest_email': self.buyer.email, 'ticket_id': self.ticket.id,
        }, format='json')
        self.assertEqual(res.status_code, 401, res.content)
        self.assertEqual(res.data['error'], HE_OFFER_LOGIN_REQUIRED)

    def test_reserve_with_offer_id_requires_login(self):
        res = self.api.post(f'/api/users/tickets/{self.ticket.id}/reserve/', {
            'offer_id': self.offer.id, 'email': self.buyer.email,
        }, format='json')
        self.assertEqual(res.status_code, 401, res.content)
        self.assertEqual(res.data['error'], HE_OFFER_LOGIN_REQUIRED)

    def test_reserve_without_offer_still_works_for_guest(self):
        res = self.api.post(f'/api/users/tickets/{self.ticket.id}/reserve/', {
            'email': 'someone@example.test',
        }, format='json')
        self.assertNotEqual(res.status_code, 401, res.content)


class ListingEditAfterApprovalTests(TestCase):
    def setUp(self):
        self.seller = User.objects.create_user('le_seller', 'le_seller@example.test', 'pass-12345', role='seller')
        self.event = _event()
        self.api = APIClient()
        self.api.force_authenticate(self.seller)

    def _update(self, ticket, **payload):
        return self.api.patch(f'/api/users/tickets/{ticket.id}/update-price/', payload, format='json')

    def test_price_update_cannot_exceed_face_value(self):
        t = _ticket(self.seller, self.event)
        res = self._update(t, listing_price='150')
        self.assertEqual(res.status_code, 400, res.content)
        t.refresh_from_db()
        self.assertEqual(t.asking_price, Decimal('100'))

    def test_price_update_lowers_asking_but_keeps_face_value(self):
        t = _ticket(self.seller, self.event)
        res = self._update(t, listing_price='80')
        self.assertEqual(res.status_code, 200, res.content)
        t.refresh_from_db()
        self.assertEqual(t.asking_price, Decimal('80'))
        self.assertEqual(t.original_price, Decimal('100'))
        # and may be raised back up to (not above) the face value
        self.assertEqual(self._update(t, listing_price='100').status_code, 200)

    def test_price_update_rejects_huge_number_without_500(self):
        t = _ticket(self.seller, self.event)
        for value in ('1e30', '99999999999999999999999', '100001'):
            res = self._update(t, listing_price=value)
            self.assertEqual(res.status_code, 400, (value, res.content))
        res = self._update(t, listing_price='NaN')
        self.assertEqual(res.status_code, 400, res.content)

    def test_price_update_blocked_by_paid_order(self):
        t = _ticket(self.seller, self.event)
        buyer = User.objects.create_user('le_buyer', 'le_buyer@example.test', 'pass-12345')
        Order.objects.create(user=buyer, ticket=t, ticket_ids=[t.pk], quantity=1,
                             total_amount=Decimal('107'), status='paid')
        res = self._update(t, listing_price='80')
        self.assertEqual(res.status_code, 409, res.content)
        self.assertEqual(res.data['error'], 'לא ניתן לשנות מחיר בזמן שכרטיס בתהליך רכישה')

    def test_patch_cannot_change_event_after_approval(self):
        t = _ticket(self.seller, self.event)
        other = _event()
        res = self.api.patch(f'/api/users/tickets/{t.pk}/', {'event_id': other.pk}, format='json')
        self.assertEqual(res.status_code, 400, res.content)
        t.refresh_from_db()
        self.assertEqual(t.event_id, self.event.pk)

    def test_patch_can_change_event_while_pending_approval(self):
        t = _ticket(self.seller, self.event, status='pending_approval')
        other = _event()
        res = self.api.patch(f'/api/users/tickets/{t.pk}/', {'event_id': other.pk}, format='json')
        self.assertEqual(res.status_code, 200, res.content)

    def test_patch_cannot_raise_price_above_face_after_approval(self):
        t = _ticket(self.seller, self.event)
        res = self.api.patch(f'/api/users/tickets/{t.pk}/', {'original_price': '500', 'listing_price': '500'},
                             format='json')
        self.assertEqual(res.status_code, 400, res.content)
        t.refresh_from_db()
        self.assertEqual(t.asking_price, Decimal('100'))
        self.assertEqual(t.original_price, Decimal('100'))

    def test_pdf_files_count_is_clamped(self):
        # A huge count must not spin a giant loop / 500; request fails normally (no files).
        res = self.api.post('/api/users/tickets/', {'pdf_files_count': '99999999', 'event_id': self.event.pk},
                            format='multipart')
        self.assertLess(res.status_code, 500, res.content)
        res = self.api.post('/api/users/tickets/', {'pdf_files_count': '-5', 'event_id': self.event.pk},
                            format='multipart')
        self.assertLess(res.status_code, 500, res.content)


class LoginLockoutScopeTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user('lock_victim', 'lock_victim@example.test', 'Right-pass-123')

    def _login(self, password, ip):
        return APIClient().post('/api/users/login/', {'username': 'lock_victim', 'password': password},
                                format='json', REMOTE_ADDR=ip)

    def test_attacker_ip_does_not_lock_out_victim_elsewhere(self):
        for _ in range(10):
            self.assertEqual(self._login('wrong', '10.1.1.1').status_code, 401)
        self.assertEqual(self._login('wrong', '10.1.1.1').status_code, 429)
        res = self._login('Right-pass-123', '10.2.2.2')
        self.assertEqual(res.status_code, 200, res.content)

    def test_global_backstop_stops_guessing_ips_but_not_the_owner(self):
        for i in range(50):
            self._login('wrong', f'10.3.{i // 200}.{i % 200 + 1}')
        # A new address that starts guessing is cut off after a few misses (well before 10).
        for _ in range(3):
            self.assertEqual(self._login('wrong', '10.8.8.8').status_code, 401)
        self.assertEqual(self._login('Right-pass-123', '10.8.8.8').status_code, 429)
        # The real owner, from an address with no misses of its own, still gets in.
        res = self._login('Right-pass-123', '10.9.9.9')
        self.assertEqual(res.status_code, 200, res.content)


class PayoutMaskingTests(TestCase):
    def test_mask_helper(self):
        raw = json.dumps({'account_number': '123456789', 'bank_name_or_code': '12', 'id_number': '012345678'})
        data = json.loads(mask_payout_details(raw))
        self.assertEqual(data['account_number'], '****6789')
        self.assertEqual(data['id_number'], '****5678')
        self.assertEqual(data['bank_name_or_code'], '12')
        self.assertEqual(mask_payout_details(''), '')
        self.assertEqual(mask_payout_details('not json'), '')

    def test_profile_does_not_expose_full_account_number(self):
        user = User.objects.create_user('mask_u', 'mask_u@example.test', 'pass-12345', role='seller')
        user.payout_details = json.dumps({'account_number': '987654321'})
        user.save()
        api = APIClient()
        api.force_authenticate(user)
        res = api.get('/api/users/profile/')
        self.assertEqual(res.status_code, 200, res.content)
        self.assertNotIn('987654321', res.content.decode())
        self.assertIn('****4321', res.content.decode())
        user.refresh_from_db()
        self.assertIn('987654321', user.payout_details)


class RemovedEndpointsTests(TestCase):
    def test_verify_email_route_is_gone(self):
        res = APIClient().post('/api/users/verify-email/', {'email': 'a@b.test', 'otp': '123456'}, format='json')
        self.assertEqual(res.status_code, 404)

    def test_sms_request_returns_501_and_stores_no_code(self):
        res = APIClient().post('/api/users/sms/request/', {'phone': '0501234567'}, format='json')
        self.assertEqual(res.status_code, 501)
        self.assertFalse(res.data['sent'])


class MiscLimitsTests(TestCase):
    def test_download_token_outlives_early_purchases(self):
        # The link is emailed at purchase; tickets are often bought months before the show.
        self.assertEqual(_MAX_AGE_SECONDS, 60 * 60 * 24 * 90)

    def test_contact_message_length_capped(self):
        api = APIClient()
        ok = api.post('/api/users/contact-messages/', {'name': 'x', 'email': 'x@example.test', 'message': 'a' * 5000},
                      format='json')
        self.assertEqual(ok.status_code, 201, ok.content)
        bad = api.post('/api/users/contact-messages/', {'name': 'x', 'email': 'x@example.test', 'message': 'a' * 5001},
                       format='json')
        self.assertEqual(bad.status_code, 400, bad.content)


def _pdf_bytes(mutator=None):
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    if mutator:
        mutator(writer)
    buf = BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _upload(data, name='t.pdf'):
    return SimpleUploadedFile(name, data, content_type='application/pdf')


class PdfActiveContentTests(TestCase):
    def test_clean_pdf_passes(self):
        self.assertFalse(_pdf_has_active_content(_upload(_pdf_bytes())))

    def test_open_action_javascript_detected(self):
        self.assertTrue(_pdf_has_active_content(_upload(_pdf_bytes(lambda w: w.add_js('app.alert(1)')))))

    def test_launch_action_detected_even_in_structure(self):
        def add_launch(w):
            action = DictionaryObject({
                NameObject('/S'): NameObject('/Launch'),
                NameObject('/F'): TextStringObject('cmd.exe'),
            })
            w._root_object[NameObject('/OpenAction')] = w._add_object(action)
        self.assertTrue(_pdf_has_active_content(_upload(_pdf_bytes(add_launch))))

    def test_garbage_does_not_crash(self):
        self.assertFalse(_pdf_has_active_content(_upload(b'%PDF-1.4\ngarbage')))

    def test_upload_endpoint_rejects_active_pdf(self):
        seller = User.objects.create_user('pdf_seller', 'pdf_seller@example.test', 'pass-12345', role='seller')
        event = _event()
        api = APIClient()
        api.force_authenticate(seller)
        res = api.post('/api/users/tickets/', {
            'event_id': event.pk, 'original_price': '100', 'listing_price': '100', 'available_quantity': 1,
            'il_legal_declaration': 'true', 'pdf_file': _upload(_pdf_bytes(lambda w: w.add_js('app.alert(1)'))),
        }, format='multipart')
        self.assertEqual(res.status_code, 400, res.content)
        self.assertEqual(res.data['error'], HE_PDF_ACTIVE_CONTENT)
