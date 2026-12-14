"""Brute-force protection on the Django admin login + login lockout reset on password reset."""
from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from users.views import _login_fail_key

LOGIN = '/admin/login/'


@override_settings(DEBUG=True, SECRET_KEY='test-secret-key-for-local')
class AdminLoginBruteForceTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create_superuser(
            username='boss', email='boss@example.com', password='Str0ng-pass-123!'
        )

    def _post(self, username='boss', password='bad', ip='10.0.0.1'):
        return Client().post(
            LOGIN, {'username': username, 'password': password, 'next': '/admin/'}, REMOTE_ADDR=ip,
        )

    def test_blocks_after_ten_failures_per_username(self):
        for i in range(10):
            self.assertEqual(self._post(ip=f'10.0.1.{i}').status_code, 200)
        resp = self._post(password='Str0ng-pass-123!', ip='10.0.9.9')
        self.assertEqual(resp.status_code, 429)
        self.assertIn('יותר מדי ניסיונות', resp.content.decode())

    def test_blocks_after_ten_failures_per_ip(self):
        for i in range(10):
            self.assertEqual(self._post(username=f'u{i}').status_code, 200)
        self.assertEqual(self._post(username='other').status_code, 429)

    def test_success_resets_username_counter(self):
        for _ in range(5):
            self._post()
        self.assertEqual(self._post(password='Str0ng-pass-123!').status_code, 302)
        for _ in range(9):
            self._post(ip='10.0.5.5')
        self.assertEqual(self._post(ip='10.0.6.6').status_code, 200)

    def test_get_not_blocked_and_other_paths_unaffected(self):
        for _ in range(10):
            self._post()
        self.assertEqual(Client().get(LOGIN, REMOTE_ADDR='10.0.0.1').status_code, 200)

    @override_settings(ADMIN_URL_PATH='ctl-panel/')
    def test_custom_path_is_checked(self):
        from safeticket.middleware import _is_admin_login_request
        from django.test import RequestFactory
        self.assertTrue(_is_admin_login_request(RequestFactory().post('/ctl-panel/login/')))
        self.assertFalse(_is_admin_login_request(RequestFactory().post('/admin/login/')))


@override_settings(DEBUG=True, SECRET_KEY='test-secret-key-for-local')
class PasswordResetClearsLockoutTests(TestCase):
    def test_confirm_clears_login_fail_counter(self):
        cache.clear()
        user = get_user_model().objects.create_user(
            username='fan1', email='fan1@example.com', password='Old-pass-12345!'
        )
        keys = [_login_fail_key('fan1'), _login_fail_key('fan1@example.com')]
        for k in keys:
            cache.set(k, 99, 900)
        resp = Client().post('/api/users/password-reset/confirm/', {
            'uid': urlsafe_base64_encode(force_bytes(user.pk)),
            'token': default_token_generator.make_token(user),
            'new_password': 'Brand-new-pass-987!',
            'new_password2': 'Brand-new-pass-987!',
        }, content_type='application/json')
        self.assertEqual(resp.status_code, 200, resp.content)
        for k in keys:
            self.assertIsNone(cache.get(k))
