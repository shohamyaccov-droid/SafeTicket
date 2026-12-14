"""Forgot-password flow: generic request, one-time token confirm, throttles."""
import re

from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from users.password_reset import GENERIC_RESET_MESSAGE

User = get_user_model()

REQUEST_URL = '/api/users/password-reset/'
CONFIRM_URL = '/api/users/password-reset/confirm/'


@override_settings(FRONTEND_ORIGIN='https://app.example.test')
class PasswordResetTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.user = User.objects.create_user(
            username='resetme', email='reset@example.com', password='OldPass-12345',
        )

    def _uid_token(self):
        return (
            urlsafe_base64_encode(force_bytes(self.user.pk)),
            default_token_generator.make_token(self.user),
        )

    def test_unknown_and_known_email_get_same_response(self):
        known = self.client.post(REQUEST_URL, {'email': 'reset@example.com'}, format='json')
        unknown = self.client.post(REQUEST_URL, {'email': 'nobody@example.com'}, format='json')
        self.assertEqual(known.status_code, 200)
        self.assertEqual(unknown.status_code, 200)
        self.assertEqual(known.json(), unknown.json())
        self.assertEqual(known.json()['message'], GENERIC_RESET_MESSAGE)
        self.assertEqual(len(mail.outbox), 1)

    def test_empty_or_invalid_email_still_generic_200(self):
        for payload in ({}, {'email': ''}, {'email': 'not-an-email'}):
            resp = self.client.post(REQUEST_URL, payload, format='json')
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.json()['message'], GENERIC_RESET_MESSAGE)
        self.assertEqual(len(mail.outbox), 0)

    def test_inactive_user_gets_no_email(self):
        self.user.is_active = False
        self.user.save()
        resp = self.client.post(REQUEST_URL, {'email': 'reset@example.com'}, format='json')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(mail.outbox), 0)

    def test_email_contains_frontend_link_that_confirms(self):
        self.client.post(REQUEST_URL, {'email': 'RESET@example.com'}, format='json')
        self.assertEqual(len(mail.outbox), 1)
        body = mail.outbox[0].body
        match = re.search(r'https://app\.example\.test/reset-password/([^/\s]+)/([^/\s]+)', body)
        self.assertIsNotNone(match, body)
        resp = self.client.post(CONFIRM_URL, {
            'uid': match.group(1), 'token': match.group(2),
            'new_password': 'Brand-New-Pass-77', 'new_password2': 'Brand-New-Pass-77',
        }, format='json')
        self.assertEqual(resp.status_code, 200, resp.content)

    def test_token_works_once(self):
        uid, token = self._uid_token()
        payload = {
            'uid': uid, 'token': token,
            'new_password': 'Brand-New-Pass-77', 'new_password2': 'Brand-New-Pass-77',
        }
        first = self.client.post(CONFIRM_URL, payload, format='json')
        self.assertEqual(first.status_code, 200, first.content)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('Brand-New-Pass-77'))
        second = self.client.post(CONFIRM_URL, {
            **payload, 'new_password': 'Another-Pass-88', 'new_password2': 'Another-Pass-88',
        }, format='json')
        self.assertEqual(second.status_code, 400)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('Brand-New-Pass-77'))

    def test_invalid_token_or_uid_400(self):
        uid, _token = self._uid_token()
        for payload in (
            {'uid': uid, 'token': 'bad-token'},
            {'uid': 'zzz', 'token': 'abc-123'},
            {'uid': urlsafe_base64_encode(force_bytes(999999)), 'token': 'abc-123'},
            {'uid': '', 'token': ''},
        ):
            resp = self.client.post(CONFIRM_URL, {
                **payload, 'new_password': 'Brand-New-Pass-77', 'new_password2': 'Brand-New-Pass-77',
            }, format='json')
            self.assertEqual(resp.status_code, 400, payload)
            self.assertEqual(resp.json()['code'], 'invalid_token')
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('OldPass-12345'))

    def test_password_validators_and_mismatch(self):
        uid, token = self._uid_token()
        weak = self.client.post(CONFIRM_URL, {
            'uid': uid, 'token': token, 'new_password': '123', 'new_password2': '123',
        }, format='json')
        self.assertEqual(weak.status_code, 400)
        self.assertIn('new_password', weak.json())
        mismatch = self.client.post(CONFIRM_URL, {
            'uid': uid, 'token': token,
            'new_password': 'Brand-New-Pass-77', 'new_password2': 'Different-Pass-99',
        }, format='json')
        self.assertEqual(mismatch.status_code, 400)
        self.assertIn('new_password2', mismatch.json())
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('OldPass-12345'))

    def test_confirm_blacklists_outstanding_refresh_tokens(self):
        from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken

        RefreshToken.for_user(self.user)
        uid, token = self._uid_token()
        resp = self.client.post(CONFIRM_URL, {
            'uid': uid, 'token': token,
            'new_password': 'Brand-New-Pass-77', 'new_password2': 'Brand-New-Pass-77',
        }, format='json')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(BlacklistedToken.objects.filter(token__user=self.user).count(), 1)

    def test_request_throttled_per_ip(self):
        for i in range(5):
            resp = self.client.post(REQUEST_URL, {'email': f'u{i}@example.com'}, format='json')
            self.assertEqual(resp.status_code, 200)
        resp = self.client.post(REQUEST_URL, {'email': 'u99@example.com'}, format='json')
        self.assertEqual(resp.status_code, 429)

    def test_request_throttled_per_email_across_ips(self):
        for i in range(5):
            resp = self.client.post(
                REQUEST_URL, {'email': 'victim@example.com'}, format='json',
                REMOTE_ADDR=f'198.51.100.{i + 1}',
            )
            self.assertEqual(resp.status_code, 200)
        resp = self.client.post(
            REQUEST_URL, {'email': 'Victim@Example.com'}, format='json', REMOTE_ADDR='198.51.100.77',
        )
        self.assertEqual(resp.status_code, 429)
