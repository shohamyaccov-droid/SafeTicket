"""Client-IP helpers must honor NUM_PROXIES like DRF's get_ident."""
from django.test import SimpleTestCase, override_settings
from django.conf import settings

from users.consent import client_ip_from_meta, request_client_ip


def _rf(num_proxies):
    return override_settings(REST_FRAMEWORK={**settings.REST_FRAMEWORK, 'NUM_PROXIES': num_proxies})


class _Req:
    def __init__(self, meta):
        self.META = meta


class ClientIpNumProxiesTests(SimpleTestCase):
    META = {'HTTP_X_FORWARDED_FOR': '6.6.6.6, 203.0.113.9, 10.1.1.1', 'REMOTE_ADDR': '10.0.0.1'}

    def test_one_proxy_takes_rightmost(self):
        with _rf(1):
            self.assertEqual(client_ip_from_meta(self.META), '10.1.1.1')

    def test_two_proxies_takes_second_from_right(self):
        with _rf(2):
            self.assertEqual(client_ip_from_meta(self.META), '203.0.113.9')

    def test_more_proxies_than_hops_uses_leftmost(self):
        with _rf(5):
            self.assertEqual(client_ip_from_meta(self.META), '6.6.6.6')

    def test_zero_proxies_uses_remote_addr(self):
        with _rf(0):
            self.assertEqual(client_ip_from_meta(self.META), '10.0.0.1')

    def test_no_header_falls_back_to_remote_addr(self):
        with _rf(1):
            self.assertEqual(client_ip_from_meta({'REMOTE_ADDR': '10.0.0.1'}), '10.0.0.1')

    def test_none_keeps_legacy_leftmost(self):
        with _rf(None):
            self.assertEqual(client_ip_from_meta(self.META), '6.6.6.6')

    def test_spoofed_leftmost_ignored_in_consent_ip(self):
        with _rf(1):
            self.assertEqual(request_client_ip(_Req(self.META)), '10.1.1.1')
            self.assertIsNone(
                request_client_ip(_Req({'HTTP_X_FORWARDED_FOR': 'garbage', 'REMOTE_ADDR': '10.0.0.1'}))
            )
