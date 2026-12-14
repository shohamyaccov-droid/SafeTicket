"""Free-text waitlist (no artist/event): subscribe API + notification on new events."""
from datetime import timedelta

from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from users.models import Artist, Event, TicketAlert, Venue
from users.signals import make_alert_unsubscribe_token

URL = '/api/alerts/subscribe/'


def _make_event(name, artist=None, status='פעיל'):
    venue = Venue.objects.get_or_create(name='Test Venue', city='Tel Aviv')[0]
    return Event.objects.create(
        artist=artist, name=name, date=timezone.now() + timedelta(days=30),
        venue='ישראל', venue_place=venue, city='Tel Aviv', category='concert', status=status,
    )


@override_settings(DEBUG=True, SECRET_KEY='test-secret-key-for-local', FRONTEND_ORIGIN='https://app.example.test')
class QueryAlertSubscribeTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()

    def _post(self, payload):
        return self.client.post(URL, payload, format='json')

    def test_subscribe_with_query_only(self):
        resp = self._post({'query': '  עומר   אדם  ', 'email': 'Fan@Example.com'})
        self.assertEqual(resp.status_code, 201, resp.content)
        alert = TicketAlert.objects.get()
        self.assertEqual(alert.query, 'עומר אדם')
        self.assertEqual(alert.email, 'fan@example.com')
        self.assertIsNone(alert.event_id)
        self.assertIsNone(alert.artist_id)
        self.assertEqual(resp.json()['alert']['query'], 'עומר אדם')

    def test_duplicate_query_is_idempotent(self):
        self._post({'query': 'Coldplay', 'email': 'a@example.com'})
        resp = self._post({'query': 'coldplay', 'email': 'a@example.com'})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(TicketAlert.objects.count(), 1)

    def test_query_too_long_or_blank_rejected(self):
        self.assertEqual(self._post({'query': 'x' * 121, 'email': 'a@example.com'}).status_code, 400)
        self.assertEqual(self._post({'query': '   ', 'email': 'a@example.com'}).status_code, 400)
        self.assertEqual(self._post({'email': 'a@example.com'}).status_code, 400)
        self.assertEqual(TicketAlert.objects.count(), 0)

    def test_query_ignored_when_artist_given(self):
        artist = Artist.objects.create(name='Someone')
        resp = self._post({'artist': artist.id, 'query': 'zzz', 'email': 'a@example.com'})
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertEqual(TicketAlert.objects.get().query, '')

    def test_per_email_cap_applies(self):
        for i in range(20):
            TicketAlert.objects.create(email='cap@example.com', query=f'q{i}')
        self.assertEqual(self._post({'query': 'q-extra', 'email': 'cap@example.com'}).status_code, 429)

    def test_subscribe_throttle_shared(self):
        with override_settings(REST_FRAMEWORK={
            **__import__('django.conf', fromlist=['settings']).settings.REST_FRAMEWORK,
            'DEFAULT_THROTTLE_RATES': {
                **__import__('django.conf', fromlist=['settings']).settings.REST_FRAMEWORK['DEFAULT_THROTTLE_RATES'],
                'alert_subscribe': '2/hour',
            },
        }):
            self.assertEqual(self._post({'query': 'aaa', 'email': 'a@example.com'}).status_code, 201)
            self.assertEqual(self._post({'query': 'bbb', 'email': 'a@example.com'}).status_code, 201)
            self.assertEqual(self._post({'query': 'ccc', 'email': 'a@example.com'}).status_code, 429)

    def test_short_query_rejected(self):
        self.assertEqual(self._post({'query': ' ab ', 'email': 'a@example.com'}).status_code, 400)
        self.assertEqual(TicketAlert.objects.count(), 0)

    def test_urls_domains_and_html_rejected(self):
        for q in ('visit http://evil.test now', 'go to www.evil', 'evil.com win', 'my.site.co.il',
                  'a<b>c script', 'x://y abc', 'hello>world'):
            resp = self._post({'query': q, 'email': 'a@example.com'})
            self.assertEqual(resp.status_code, 400, q)
        self.assertEqual(TicketAlert.objects.count(), 0)


@override_settings(DEBUG=True, SECRET_KEY='test-secret-key-for-local', FRONTEND_ORIGIN='https://app.example.test')
class QueryAlertNotifyTests(TestCase):
    def setUp(self):
        cache.clear()
        self.alert = TicketAlert.objects.create(email='fan@example.com', query='הדג נחש')
        self.artist_alert = TicketAlert.objects.create(email='x@example.com', query='MAROON')

    def test_new_event_name_match_notifies_once_with_unsub(self):
        with self.captureOnCommitCallbacks(execute=True):
            _make_event('הדג נחש - מופע חדש')
        self.assertEqual(len(mail.outbox), 1)
        msg = mail.outbox[0]
        self.assertEqual(msg.to, ['fan@example.com'])
        self.assertIn('/api/users/alerts/unsubscribe/', msg.body)
        self.alert.refresh_from_db()
        self.assertTrue(self.alert.notified)
        with self.captureOnCommitCallbacks(execute=True):
            _make_event('הדג נחש - הופעה שנייה')
        self.assertEqual(len(mail.outbox), 1)

    def test_artist_name_match_case_insensitive(self):
        artist = Artist.objects.create(name='Maroon 5')
        with self.captureOnCommitCallbacks(execute=True):
            _make_event('Live in Tel Aviv', artist=artist)
        self.assertEqual([m.to for m in mail.outbox], [['x@example.com']])

    def test_no_match_no_email(self):
        with self.captureOnCommitCallbacks(execute=True):
            _make_event('אירוע אחר לגמרי')
        self.assertEqual(len(mail.outbox), 0)

    def test_inactive_event_does_not_notify_until_activated(self):
        with self.captureOnCommitCallbacks(execute=True):
            event = _make_event('הדג נחש בקיסריה', status='נדחה')
        self.assertEqual(len(mail.outbox), 0)
        event.status = 'פעיל'
        with self.captureOnCommitCallbacks(execute=True):
            event.save()
        self.assertEqual(len(mail.outbox), 1)

    def test_unsubscribe_link_removes_alert(self):
        token = make_alert_unsubscribe_token(self.alert.pk)
        resp = self.client.get(f'/api/users/alerts/unsubscribe/{token}/')
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(TicketAlert.objects.filter(pk=self.alert.pk).exists())

    def test_email_never_contains_query(self):
        TicketAlert.objects.filter(pk=self.alert.pk).update(query='הדג')
        with self.captureOnCommitCallbacks(execute=True):
            _make_event('הדג נחש - מופע חדש')
        msg = mail.outbox[0]
        self.assertNotIn('"הדג"', msg.body)
        self.assertNotIn('לחיפוש שלך', msg.body)
        self.assertIn('עלה אירוע חדש שמתאים לחיפוש שלכם', msg.body)

    def test_injected_query_text_not_in_email(self):
        TicketAlert.objects.filter(pk=self.alert.pk).update(query='הדג CLAIMPRIZE')
        with self.captureOnCommitCallbacks(execute=True):
            _make_event('הדג CLAIMPRIZE מופע')
        self.assertEqual(len(mail.outbox), 1)
        self.assertNotIn('"הדג CLAIMPRIZE"', mail.outbox[0].body)

    def test_match_requires_word_start(self):
        TicketAlert.objects.all().delete()
        TicketAlert.objects.create(email='mid@example.com', query='agon')
        TicketAlert.objects.create(email='ok@example.com', query='drag')
        TicketAlert.objects.create(email='short@example.com', query='dr')
        with self.captureOnCommitCallbacks(execute=True):
            _make_event('Dragon Night')
        self.assertEqual([m.to for m in mail.outbox], [['ok@example.com']])
