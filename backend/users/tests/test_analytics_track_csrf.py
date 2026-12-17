"""Analytics beacon must work for logged-in visitors (sendBeacon sends the JWT cookie but no CSRF header)."""
import copy

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from users.authentication import ACCESS_TOKEN_COOKIE
from users.models import AnalyticsEvent

URL = '/api/users/analytics/track/'
PAYLOAD = {'session_id': 'sess-1', 'path': '/event/1', 'event_type': 'page_view'}


class AnalyticsTrackCsrfTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create_user(
            username='beacon_user', email='beacon@example.com', password='x-Pass-12345'
        )

    def _cookie_client(self):
        client = APIClient(enforce_csrf_checks=True)
        client.cookies[ACCESS_TOKEN_COOKIE] = str(RefreshToken.for_user(self.user).access_token)
        return client

    def test_logged_in_cookie_without_csrf_header_is_accepted(self):
        res = self._cookie_client().post(URL, PAYLOAD, format='json')
        self.assertEqual(res.status_code, 204)
        ev = AnalyticsEvent.objects.get()
        self.assertEqual(ev.path, '/event/1')
        self.assertIsNone(ev.user)

    def test_anonymous_is_accepted(self):
        res = APIClient(enforce_csrf_checks=True).post(URL, PAYLOAD, format='json')
        self.assertEqual(res.status_code, 204)
        self.assertEqual(AnalyticsEvent.objects.count(), 1)

    def test_cookie_auth_still_enforces_csrf_elsewhere(self):
        """The fix is scoped to the analytics view; other cookie mutations still need CSRF."""
        res = self._cookie_client().post('/api/users/logout/', {}, format='json')
        self.assertEqual(res.status_code, 403)

    def test_per_ip_throttle(self):
        rf = copy.deepcopy(settings.REST_FRAMEWORK)
        rf['DEFAULT_THROTTLE_RATES'] = dict(rf['DEFAULT_THROTTLE_RATES'], analytics_track='3/minute')
        with override_settings(REST_FRAMEWORK=rf):
            client = APIClient()
            codes = [client.post(URL, PAYLOAD, format='json').status_code for _ in range(4)]
        self.assertEqual(codes, [204, 204, 204, 429])

    def test_oversized_event_data_is_dropped(self):
        big = {'k': 'x' * 5000}
        res = APIClient().post(URL, dict(PAYLOAD, event_data=big), format='json')
        self.assertEqual(res.status_code, 204)
        self.assertEqual(AnalyticsEvent.objects.get().event_data, {})

    def test_huge_body_is_dropped_before_parsing(self):
        huge = {'k': 'x' * 20000}
        res = APIClient().post(URL, dict(PAYLOAD, event_data=huge), format='json')
        self.assertEqual(res.status_code, 204)
        self.assertEqual(AnalyticsEvent.objects.count(), 0)
