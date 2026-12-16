from datetime import timedelta
from io import StringIO

from django.core.management import call_command
from django.test import TestCase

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
