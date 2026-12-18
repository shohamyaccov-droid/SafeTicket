from django.test import SimpleTestCase

from safeticket.sentry_setup import scrub_event


class SentryScrubTests(SimpleTestCase):
    def test_removes_bodies_cookies_tokens_and_email(self):
        event = {
            'request': {
                'data': {'password': 'x'}, 'cookies': {'access_token': 'y'}, 'query_string': 'token=z',
                'headers': {'Authorization': 'Bearer t', 'Cookie': 'c', 'Host': 'api.tradetix.co.il'},
            },
            'user': {'id': 7, 'email': 'buyer@example.test', 'ip_address': '1.2.3.4'},
        }
        out = scrub_event(event)
        self.assertEqual(out['request'], {'headers': {'Authorization': '[removed]', 'Cookie': '[removed]',
                                                       'Host': 'api.tradetix.co.il'}})
        self.assertEqual(out['user'], {'id': 7})

    def test_event_without_request_is_fine(self):
        self.assertEqual(scrub_event({'message': 'x'}), {'message': 'x'})
