from datetime import datetime
from io import StringIO

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from users.models import Artist, Event
from users.seo import resolve_artist_by_identifier


class AsciiArtistSlugTests(TestCase):
    def _hebrew_artist(self, name, slug):
        a = Artist.objects.create(name=name)
        Artist.objects.filter(pk=a.pk).update(slug=slug)  # legacy Hebrew slug as in prod
        a.refresh_from_db()
        return a

    def test_dry_run_changes_nothing(self):
        a = self._hebrew_artist('ישי ריבו', 'ישי-ריבו')
        out = StringIO()
        call_command('ascii_artist_slugs', stdout=out)
        a.refresh_from_db()
        self.assertEqual(a.slug, 'ישי-ריבו')
        self.assertIn('ishay-ribo', out.getvalue())

    def test_apply_moves_artist_and_event_and_old_urls_still_resolve(self):
        a = self._hebrew_artist('פול טראנק', 'פול-טראנק')
        ev = Event.objects.create(
            artist=a, name='פול טראנק - סטנדאפ', date=timezone.make_aware(datetime(2027, 2, 11, 21, 0)),
            venue='היכל', city='תל אביב', country='IL',
        )
        Event.objects.filter(pk=ev.pk).update(slug='event-2027-02-11', legacy_slug=None)
        call_command('ascii_artist_slugs', '--apply', stdout=StringIO())
        a.refresh_from_db()
        ev.refresh_from_db()
        self.assertEqual(a.slug, 'paul-trunk')
        self.assertEqual(ev.slug, 'paul-trunk-2027-02-11')
        self.assertEqual(ev.legacy_slug, 'event-2027-02-11')
        self.assertEqual(resolve_artist_by_identifier('פול-טראנק').pk, a.pk)
        self.assertEqual(resolve_artist_by_identifier('paul-trunk').pk, a.pk)

    def test_single_word_hebrew_slug_resolves(self):
        a = self._hebrew_artist('מור', 'mor-singer')
        self.assertEqual(resolve_artist_by_identifier('מור').pk, a.pk)

    def test_unknown_hebrew_slug_is_404(self):
        from django.http import Http404

        with self.assertRaises(Http404):
            resolve_artist_by_identifier('לא-קיים')
