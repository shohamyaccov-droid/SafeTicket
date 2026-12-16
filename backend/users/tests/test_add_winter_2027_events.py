from datetime import timedelta
from io import StringIO

from django.core.management import call_command
from django.conf import settings
from django.test import TestCase, override_settings

from users.management.commands.add_winter_2027_events import SHOWS
from users.models import Artist, Event


class AddWinter2027EventsTests(TestCase):
    def _run(self, *args):
        out = StringIO()
        call_command('add_winter_2027_events', *args, stdout=out)
        return out.getvalue()

    def test_dry_run_writes_nothing(self):
        before = Event.objects.count()
        out = self._run()
        self.assertIn('DRY RUN', out)
        self.assertEqual(Event.objects.count(), before)

    def test_apply_is_idempotent(self):
        before = Event.objects.count()
        self._run('--apply')
        self.assertEqual(Event.objects.count(), before + len(SHOWS))
        self._run('--apply')
        self.assertEqual(Event.objects.count(), before + len(SHOWS))

    def test_never_edits_existing_artist_or_event(self):
        show = SHOWS[0]
        artist = Artist.objects.create(name=show.artist, category='music', description='keep me')
        existing = Event.objects.create(
            artist=artist, name='Existing title', date=show.when + timedelta(hours=1),
            city='x', category='concert', status='פעיל', country='IL',
        )
        self._run('--apply')
        artist.refresh_from_db()
        existing.refresh_from_db()
        self.assertEqual(artist.description, 'keep me')
        self.assertEqual(existing.name, 'Existing title')
        self.assertEqual(Event.objects.filter(artist=artist, date=show.when).count(), 0)

    def test_dates_are_in_window_and_future_facing(self):
        for show in SHOWS:
            self.assertTrue(
                (2026, 12, 22) <= (show.year, show.month, show.day) <= (2027, 2, 24), show
            )


_TEST_STORAGES = {
    **settings.STORAGES,
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
}


@override_settings(STORAGES=_TEST_STORAGES)
class ImportWinter2027AdminViewTests(TestCase):
    url = '/admin/users/event/import-winter-2027/'

    def setUp(self):
        from django.contrib.auth import get_user_model
        from django.urls import reverse

        self.url = reverse('admin:users_event_import_winter_2027')
        User = get_user_model()
        self.su = User.objects.create_superuser('boss', 'boss@example.com', 'x-Pass-12345')
        self.staff = User.objects.create_user('staffer', 'st@example.com', 'x-Pass-12345', is_staff=True)

    def test_get_is_preview_only(self):
        self.client.force_login(self.su)
        before = Event.objects.count()
        res = self.client.get(self.url)
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'DRY RUN')
        self.assertEqual(Event.objects.count(), before)

    def test_post_adds_events_once(self):
        self.client.force_login(self.su)
        before = Event.objects.count()
        res = self.client.post(self.url)
        self.assertEqual(res.status_code, 302)
        self.assertEqual(Event.objects.count(), before + len(SHOWS))
        self.client.post(self.url)
        self.assertEqual(Event.objects.count(), before + len(SHOWS))

    def test_non_superuser_staff_cannot_import(self):
        self.client.force_login(self.staff)
        before = Event.objects.count()
        res = self.client.post(self.url)
        self.assertEqual(res.status_code, 302)
        self.assertNotIn('import-winter', res['Location'])
        self.assertEqual(Event.objects.count(), before)

    def test_anonymous_redirected_to_login(self):
        before = Event.objects.count()
        res = self.client.post(self.url)
        self.assertEqual(res.status_code, 302)
        self.assertIn('login', res['Location'])
        self.assertEqual(Event.objects.count(), before)

    def test_csrf_required(self):
        from django.test import Client

        client = Client(enforce_csrf_checks=True)
        client.force_login(self.su)
        before = Event.objects.count()
        res = client.post(self.url)
        self.assertEqual(res.status_code, 403)
        self.assertEqual(Event.objects.count(), before)
