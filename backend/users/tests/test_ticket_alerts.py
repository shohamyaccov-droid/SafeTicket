"""
Tests for TicketAlert subscribe API (event + artist scopes) and quantity matching.
"""

from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from users.models import Artist, Event, Ticket, TicketAlert, Venue
from users.ticket_alert_matching import (
    alert_matches_desired_quantity,
    listing_available_quantity,
    prioritize_alerts,
)

User = get_user_model()


@override_settings(DEBUG=True, SECRET_KEY='test-secret-key-for-local')
class TicketAlertSubscribeTests(TestCase):
    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        self.client = APIClient()
        self.artist = Artist.objects.create(name='Test Artist')
        self.venue = Venue.objects.create(name='Test Venue', city='Tel Aviv')
        self.event = Event.objects.create(
            artist=self.artist,
            name='Test Show',
            date=timezone.now() + timedelta(days=30),
            venue='ישראל',
            venue_place=self.venue,
            city='Tel Aviv',
            category='concert',
            status='פעיל',
        )
        self.user = User.objects.create_user(
            username='alertuser',
            email='user@example.com',
            password='testpass123',
        )

    def _subscribe(self, payload, user=None):
        if user is not None:
            self.client.force_authenticate(user=user)
        else:
            self.client.force_authenticate(user=None)
        return self.client.post('/api/alerts/subscribe/', payload, format='json')

    def test_subscribe_event_alert_success(self):
        resp = self._subscribe({'event': self.event.id, 'email': 'fan@example.com'})
        self.assertEqual(resp.status_code, 201, getattr(resp, 'data', resp.content))
        alert = TicketAlert.objects.get(event=self.event, email='fan@example.com')
        self.assertIsNone(alert.artist_id)
        self.assertFalse(alert.notified)
        self.assertIsNone(alert.desired_quantity)

    def test_subscribe_with_desired_quantity(self):
        resp = self._subscribe(
            {'event': self.event.id, 'email': 'qty@example.com', 'desired_quantity': 2}
        )
        self.assertEqual(resp.status_code, 201, getattr(resp, 'data', resp.content))
        alert = TicketAlert.objects.get(event=self.event, email='qty@example.com')
        self.assertEqual(alert.desired_quantity, 2)
        self.assertEqual(resp.data['alert']['desired_quantity'], 2)

    def test_subscribe_zero_quantity_means_any(self):
        resp = self._subscribe(
            {'event': self.event.id, 'email': 'any@example.com', 'desired_quantity': 0}
        )
        self.assertEqual(resp.status_code, 201)
        alert = TicketAlert.objects.get(event=self.event, email='any@example.com')
        self.assertIsNone(alert.desired_quantity)

    def test_resubscribe_updates_desired_quantity(self):
        self._subscribe({'event': self.event.id, 'email': 'upd@example.com', 'desired_quantity': 1})
        resp = self._subscribe(
            {'event': self.event.id, 'email': 'upd@example.com', 'desired_quantity': 4}
        )
        self.assertEqual(resp.status_code, 200)
        alert = TicketAlert.objects.get(event=self.event, email='upd@example.com')
        self.assertEqual(alert.desired_quantity, 4)

    def test_subscribe_artist_alert_success(self):
        resp = self._subscribe({'artist': self.artist.id, 'email': 'fan@example.com'})
        self.assertEqual(resp.status_code, 201)
        alert = TicketAlert.objects.get(artist=self.artist, email='fan@example.com', event__isnull=True)
        self.assertIsNone(alert.event_id)

    def test_subscribe_requires_event_or_artist(self):
        resp = self._subscribe({'email': 'fan@example.com'})
        self.assertEqual(resp.status_code, 400)

    def test_subscribe_rejects_both_event_and_artist(self):
        resp = self._subscribe(
            {'event': self.event.id, 'artist': self.artist.id, 'email': 'fan@example.com'}
        )
        self.assertEqual(resp.status_code, 400)

    def test_subscribe_idempotent_for_same_event_email(self):
        self._subscribe({'event': self.event.id, 'email': 'fan@example.com'})
        resp = self._subscribe({'event': self.event.id, 'email': 'fan@example.com'})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(TicketAlert.objects.filter(event=self.event, email='fan@example.com').count(), 1)

    def test_subscribe_rejects_when_event_has_active_tickets(self):
        Ticket.objects.create(
            seller=self.user,
            event=self.event,
            original_price=Decimal('100.00'),
            asking_price=Decimal('100.00'),
            available_quantity=2,
            status='active',
        )
        resp = self._subscribe({'event': self.event.id, 'email': 'fan@example.com'})
        self.assertEqual(resp.status_code, 400)

    def test_authenticated_user_email_default(self):
        resp = self._subscribe({'event': self.event.id}, user=self.user)
        self.assertEqual(resp.status_code, 201, getattr(resp, 'data', resp.content))
        alert = TicketAlert.objects.get(event=self.event, email='user@example.com')
        self.assertEqual(alert.user_id, self.user.pk)

    def test_subscribe_multiple_event_ids_saves_m2m(self):
        other = Event.objects.create(
            artist=self.artist,
            name='Test Show 2',
            date=timezone.now() + timedelta(days=32),
            venue='ישראל',
            venue_place=self.venue,
            city='Tel Aviv',
            category='concert',
            status='פעיל',
        )
        resp = self._subscribe(
            {
                'event': self.event.id,
                'event_ids': [self.event.id, other.id],
                'email': 'multi@example.com',
                'full_name': 'ישראל ישראלי',
                'phone': '0501234567',
            }
        )
        self.assertEqual(resp.status_code, 201, getattr(resp, 'data', resp.content))
        alert = TicketAlert.objects.get(email='multi@example.com')
        self.assertEqual(alert.full_name, 'ישראל ישראלי')
        self.assertCountEqual(
            list(alert.watched_events.values_list('id', flat=True)),
            [self.event.id, other.id],
        )
        self.assertCountEqual(resp.data['alert']['watched_event_ids'], [self.event.id, other.id])

    def test_legacy_users_alerts_route(self):
        resp = self.client.post(
            '/api/users/alerts/',
            {'event': self.event.id, 'email': 'legacy@example.com'},
            format='json',
        )
        self.assertIn(resp.status_code, (200, 201))


@override_settings(DEBUG=True, SECRET_KEY='test-secret-key-for-local')
class TicketAlertQuantityMatchingTests(TestCase):
    def setUp(self):
        self.artist = Artist.objects.create(name='Match Artist')
        self.venue = Venue.objects.create(name='Match Venue', city='Tel Aviv')
        self.event = Event.objects.create(
            artist=self.artist,
            name='Match Show',
            date=timezone.now() + timedelta(days=20),
            venue='ישראל',
            venue_place=self.venue,
            city='Tel Aviv',
            category='concert',
            status='פעיל',
        )
        self.seller = User.objects.create_user(
            username='seller_alert',
            email='seller@example.com',
            password='testpass123',
        )

    def test_unit_match_helpers(self):
        self.assertTrue(alert_matches_desired_quantity(None, 1))
        self.assertTrue(alert_matches_desired_quantity(0, 1))
        self.assertTrue(alert_matches_desired_quantity(2, 2))
        self.assertTrue(alert_matches_desired_quantity(2, 5))
        self.assertFalse(alert_matches_desired_quantity(2, 1))
        self.assertFalse(alert_matches_desired_quantity(5, 4))

    def test_wanting_two_not_notified_for_single_ticket(self):
        any_alert = TicketAlert.objects.create(
            event=self.event,
            email='any@example.com',
            desired_quantity=None,
        )
        want_two = TicketAlert.objects.create(
            event=self.event,
            email='two@example.com',
            desired_quantity=2,
        )
        with self.captureOnCommitCallbacks(execute=True):
            Ticket.objects.create(
                seller=self.seller,
                event=self.event,
                original_price=Decimal('100.00'),
                asking_price=Decimal('100.00'),
                available_quantity=1,
                status='active',
            )
        any_alert.refresh_from_db()
        want_two.refresh_from_db()
        self.assertTrue(any_alert.notified)
        self.assertFalse(want_two.notified)

    def test_wanting_two_notified_when_listing_has_two(self):
        want_two = TicketAlert.objects.create(
            event=self.event,
            email='two@example.com',
            desired_quantity=2,
        )
        with self.captureOnCommitCallbacks(execute=True):
            Ticket.objects.create(
                seller=self.seller,
                event=self.event,
                original_price=Decimal('100.00'),
                asking_price=Decimal('100.00'),
                available_quantity=2,
                status='active',
            )
        want_two.refresh_from_db()
        self.assertTrue(want_two.notified)

    def test_m2m_watched_event_notifies_without_fk_match(self):
        other = Event.objects.create(
            artist=self.artist,
            name='Other Show',
            date=timezone.now() + timedelta(days=22),
            venue='ישראל',
            venue_place=self.venue,
            city='Tel Aviv',
            category='concert',
            status='פעיל',
        )
        alert = TicketAlert.objects.create(
            event=other,
            email='watch@example.com',
            desired_quantity=None,
        )
        alert.watched_events.set([self.event.id, other.id])
        with self.captureOnCommitCallbacks(execute=True):
            Ticket.objects.create(
                seller=self.seller,
                event=self.event,
                original_price=Decimal('100.00'),
                asking_price=Decimal('100.00'),
                available_quantity=1,
                status='active',
            )
        alert.refresh_from_db()
        self.assertTrue(alert.notified)

    def test_prioritize_specific_over_any(self):
        any_alert = TicketAlert.objects.create(
            event=self.event,
            email='any@example.com',
            desired_quantity=None,
        )
        want_two = TicketAlert.objects.create(
            event=self.event,
            email='two@example.com',
            desired_quantity=2,
        )
        ordered = prioritize_alerts([any_alert, want_two])
        self.assertEqual(ordered[0].email, 'two@example.com')
        self.assertEqual(ordered[1].email, 'any@example.com')

    def test_listing_group_quantity_sums(self):
        group = 'group-alert-qty-1'
        t1 = Ticket.objects.create(
            seller=self.seller,
            event=self.event,
            original_price=Decimal('100.00'),
            asking_price=Decimal('100.00'),
            available_quantity=1,
            status='active',
            listing_group_id=group,
        )
        with self.captureOnCommitCallbacks(execute=True):
            Ticket.objects.create(
                seller=self.seller,
                event=self.event,
                original_price=Decimal('100.00'),
                asking_price=Decimal('100.00'),
                available_quantity=1,
                status='active',
                listing_group_id=group,
            )
        self.assertEqual(listing_available_quantity(t1), 2)


@override_settings(DEBUG=True, SECRET_KEY='test-secret-key-for-local')
class BloomfieldMapLegendLayoutTests(TestCase):
    """Ensure map legend CSS does not overlay seating (absolute positioning removed)."""

    def test_bloomfield_legend_not_absolute_overlay(self):
        from pathlib import Path

        repo_root = Path(__file__).resolve().parents[3]
        css_path = repo_root / 'frontend' / 'src' / 'components' / 'BloomfieldStadiumMap.css'
        css = css_path.read_text(encoding='utf-8')
        legend_block = css.split('.bloomfield-map-legend {', 1)[1].split('}', 1)[0]
        self.assertNotIn('position: absolute', legend_block)
        self.assertIn('position: static', legend_block)

        jsx_path = repo_root / 'frontend' / 'src' / 'components' / 'BloomfieldStadiumMap.jsx'
        jsx = jsx_path.read_text(encoding='utf-8')
        self.assertIn('bloomfield-map-shell', jsx)
        # The legend now lives in the shared MapFooter (VenueMapChrome), rendered after the map root.
        legend_idx = jsx.index('<MapFooter')
        root_close = jsx.rindex('bloomfield-map-root')
        self.assertGreater(legend_idx, root_close, 'Legend must render after map root closes')
        chrome = (repo_root / 'frontend' / 'src' / 'components' / 'VenueMapChrome.jsx').read_text(encoding='utf-8')
        footer_src = chrome.split('export function MapFooter', 1)[1]
        self.assertIn('MapLegend', footer_src.split('\nexport ', 1)[0])


@override_settings(
    DEBUG=True,
    SECRET_KEY='test-secret-key-for-local',
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    FRONTEND_ORIGIN='https://example.test',
    PUBLIC_API_ORIGIN='https://api.example.test',
)
class TicketAlertEmailTests(TestCase):
    def setUp(self):
        self.seller = User.objects.create_user(
            username='alertseller', email='seller@example.com', password='x12345678'
        )
        self.event = Event.objects.create(
            name='Mail Show',
            date=timezone.now() + timedelta(days=30),
            venue='ישראל',
            city='Tel Aviv',
            category='concert',
            status='פעיל',
        )

    def _make_ticket(self):
        return Ticket.objects.create(
            seller=self.seller,
            event=self.event,
            original_price=Decimal('100.00'),
            asking_price=Decimal('100.00'),
            available_quantity=2,
            status='active',
        )

    def test_matching_alert_gets_one_email_and_notified(self):
        from django.core import mail

        alert = TicketAlert.objects.create(event=self.event, email='fan@example.com')
        with self.captureOnCommitCallbacks(execute=True):
            self._make_ticket()
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['fan@example.com'])
        self.assertIn('Mail Show', mail.outbox[0].subject)
        self.assertIn(f'https://example.test/event/{self.event.slug}', mail.outbox[0].body)
        alert.refresh_from_db()
        self.assertTrue(alert.notified)
        self.assertIsNotNone(alert.notified_at)

    def test_non_matching_alert_gets_no_email(self):
        from django.core import mail

        alert = TicketAlert.objects.create(
            event=self.event, email='big@example.com', desired_quantity=5
        )
        with self.captureOnCommitCallbacks(execute=True):
            self._make_ticket()
        self.assertEqual(len(mail.outbox), 0)
        alert.refresh_from_db()
        self.assertFalse(alert.notified)

    def test_send_failure_leaves_notified_false(self):
        from unittest import mock

        alert = TicketAlert.objects.create(event=self.event, email='fail@example.com')
        with mock.patch('users.signals.send_mail', side_effect=OSError('smtp down')):
            with self.captureOnCommitCallbacks(execute=True):
                self._make_ticket()
        alert.refresh_from_db()
        self.assertFalse(alert.notified)
        self.assertIsNone(alert.notified_at)


    def test_pending_approval_then_active_sends_one_email(self):
        from django.core import mail

        TicketAlert.objects.create(event=self.event, email='wait@example.com')
        with self.captureOnCommitCallbacks(execute=True):
            ticket = Ticket.objects.create(
                seller=self.seller, event=self.event,
                original_price=Decimal('100.00'), asking_price=Decimal('100.00'),
                available_quantity=1, status='pending_approval',
            )
        self.assertEqual(len(mail.outbox), 0)
        with self.captureOnCommitCallbacks(execute=True):
            ticket.status = 'active'
            ticket.save(update_fields=['status', 'updated_at'])
        self.assertEqual(len(mail.outbox), 1)
        # Re-saving an already-active ticket does not email again.
        with self.captureOnCommitCallbacks(execute=True):
            ticket.save()
        self.assertEqual(len(mail.outbox), 1)

    def test_non_active_transition_sends_nothing(self):
        from django.core import mail

        TicketAlert.objects.create(event=self.event, email='wait@example.com')
        ticket = self._make_ticket()
        mail.outbox.clear()
        TicketAlert.objects.update(notified=False, notified_at=None)
        with self.captureOnCommitCallbacks(execute=True):
            ticket.status = 'reserved'
            ticket.save()
        self.assertEqual(len(mail.outbox), 0)

    def test_duplicate_callbacks_send_exactly_one_email(self):
        from django.core import mail
        from users.signals import _send_alert_email

        alert = TicketAlert.objects.create(event=self.event, email='dup@example.com')
        _send_alert_email(alert.pk, self.event)
        _send_alert_email(alert.pk, self.event)
        self.assertEqual(len(mail.outbox), 1)

    def test_event_and_artist_scope_dedup(self):
        from django.core import mail

        artist = Artist.objects.create(name='Dedup Artist')
        self.event.artist = artist
        self.event.save()
        alert = TicketAlert.objects.create(event=self.event, email='both@example.com')
        alert.watched_events.add(self.event)
        TicketAlert.objects.create(artist=artist, email='artist@example.com')
        with self.captureOnCommitCallbacks(execute=True):
            self._make_ticket()
        self.assertEqual(sorted(m.to[0] for m in mail.outbox), ['artist@example.com', 'both@example.com'])

    def test_failure_log_has_no_email_address(self):
        from unittest import mock

        alert = TicketAlert.objects.create(event=self.event, email='secret.person@example.com')
        exc = OSError('refused for secret.person@example.com')
        with mock.patch('users.signals.send_mail', side_effect=exc):
            with self.assertLogs('users.signals', level='ERROR') as cm:
                with self.captureOnCommitCallbacks(execute=True):
                    self._make_ticket()
        out = '\n'.join(cm.output)
        self.assertNotIn('secret.person', out)
        self.assertIn(f'alert_id={alert.pk}', out)
        self.assertIn('OSError', out)
        alert.refresh_from_db()
        self.assertFalse(alert.notified)
        self.assertIsNone(alert.notified_at)

    def test_subject_newlines_sanitized_and_unsubscribe_footer(self):
        from django.core import mail

        self.event.name = 'Show\r\nBcc: evil@example.com ' + 'x' * 200
        self.event.save()
        TicketAlert.objects.create(event=self.event, email='fan@example.com')
        with self.captureOnCommitCallbacks(execute=True):
            self._make_ticket()
        subject = mail.outbox[0].subject
        self.assertNotIn('\n', subject)
        self.assertNotIn('\r', subject)
        self.assertLess(len(subject), 140)
        self.assertIn('לא רוצים לקבל עדכונים על האירוע הזה? להסרה: https://api.example.test/api/users/alerts/unsubscribe/', mail.outbox[0].body)

    def test_batch_cap(self):
        from django.core import mail
        from unittest import mock

        for i in range(5):
            TicketAlert.objects.create(event=self.event, email=f'u{i}@example.com')
        with mock.patch('users.signals.ALERT_BATCH_CAP', 3):
            with self.assertLogs('users.signals', level='WARNING'):
                with self.captureOnCommitCallbacks(execute=True):
                    self._make_ticket()
        self.assertEqual(len(mail.outbox), 3)


@override_settings(
    DEBUG=True,
    SECRET_KEY='test-secret-key-for-local',
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    FRONTEND_ORIGIN='https://example.test',
)
class TicketAlertAbuseControlTests(TestCase):
    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        self.client = APIClient()
        self.artists = [Artist.objects.create(name=f'A{i}') for i in range(25)]

    def _post(self, artist, email='cap@example.com'):
        return self.client.post(
            '/api/alerts/subscribe/', {'artist': artist.pk, 'email': email}, format='json'
        )

    def test_per_email_cap(self):
        from unittest import mock
        from users import views

        with mock.patch.object(views, 'MAX_ACTIVE_ALERTS_PER_EMAIL', 2):
            self.assertEqual(self._post(self.artists[0]).status_code, 201)
            self.assertEqual(self._post(self.artists[1]).status_code, 201)
            res = self._post(self.artists[2])
            self.assertEqual(res.status_code, 429)
            self.assertIn('התראות', res.json()['error'])
            # Re-subscribing to an existing target is still fine.
            self.assertEqual(self._post(self.artists[0]).status_code, 200)

    def test_subscribe_throttle(self):
        codes = [self._post(self.artists[i % 25], email=f't{i}@example.com').status_code for i in range(11)]
        self.assertEqual(codes[:10].count(429), 0)
        self.assertEqual(codes[10], 429)

    def test_unsubscribe_valid_token_deletes_alert(self):
        from users.signals import make_alert_unsubscribe_token

        alert = TicketAlert.objects.create(artist=self.artists[0], email='u@example.com')
        res = self.client.get(f'/api/users/alerts/unsubscribe/{make_alert_unsubscribe_token(alert.pk)}/')
        self.assertEqual(res.status_code, 200)
        self.assertIn('הוסרת', res.content.decode())
        self.assertFalse(TicketAlert.objects.filter(pk=alert.pk).exists())

    def test_unsubscribe_tampered_token_400(self):
        from users.signals import make_alert_unsubscribe_token

        alert = TicketAlert.objects.create(artist=self.artists[0], email='u@example.com')
        token = make_alert_unsubscribe_token(alert.pk)
        for bad in (token[:-2] + 'zz', 'garbage', token.split(':')[0]):
            res = self.client.get(f'/api/users/alerts/unsubscribe/{bad}/')
            self.assertEqual(res.status_code, 400)
            self.assertEqual(res.content, b'')
        self.assertTrue(TicketAlert.objects.filter(pk=alert.pk).exists())
