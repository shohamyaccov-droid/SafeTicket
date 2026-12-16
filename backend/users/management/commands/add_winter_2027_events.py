"""
Add winter 2026-27 Israeli concerts to the catalog (22.12.2026 - 24.02.2027).

Source: public listings checked on 16.12.2026 (dates, times and venues; every
weekday cross-checked against the calendar). Verify against the official box
office before relying on a date.

Safe by design:
- Dry run unless --apply is passed.
- Additive only: never edits or deletes an existing artist, venue or event.
  An event is skipped when the same artist already has an event within 3 hours
  of that start time.
- Artists and venues are looked up by exact name and created only if missing.

Usage:
  python manage.py add_winter_2027_events            # preview
  python manage.py add_winter_2027_events --apply    # write
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.core.management.base import BaseCommand
from django.db import connection, transaction

from users.models import Artist, Event, Venue

TZ_IL = ZoneInfo('Asia/Jerusalem')
LEGACY_VENUE_CHOICES = {'היכל מנורה מבטחים', 'פיס ארנה ירושלים'}
INTERNATIONAL = {'Engelbert Humperdinck'}


@dataclass(frozen=True)
class Show:
    artist: str
    name: str
    year: int
    month: int
    day: int
    hour: int
    minute: int
    venue: str
    city: str
    hot: bool = False

    @property
    def when(self) -> datetime:
        return datetime(self.year, self.month, self.day, self.hour, self.minute, tzinfo=TZ_IL)


SHOWS: tuple[Show, ...] = (
    Show('אביתר בנאי', 'אביתר בנאי - בית החייל תל אביב', 2026, 12, 22, 20, 30, 'בית החייל תל אביב', 'תל אביב', hot=False),
    Show('אושר כהן', 'אושר כהן - היכל מנורה מבטחים', 2026, 12, 22, 21, 0, 'היכל מנורה מבטחים', 'תל אביב', hot=True),
    Show('אושר כהן', 'אושר כהן - היכל מנורה מבטחים', 2026, 12, 23, 21, 0, 'היכל מנורה מבטחים', 'תל אביב', hot=True),
    Show('עמיר בניון', 'עמיר בניון - זאפה הרצליה', 2026, 12, 24, 21, 30, 'זאפה הרצליה', 'הרצליה', hot=False),
    Show('אושר כהן', 'אושר כהן - היכל מנורה מבטחים', 2026, 12, 24, 21, 0, 'היכל מנורה מבטחים', 'תל אביב', hot=True),
    Show('אריאל זילבר', 'אריאל זילבר - זאפה חיפה', 2026, 12, 24, 21, 30, 'זאפה חיפה', 'חיפה', hot=False),
    Show('אופק אדנק', 'אופק אדנק - היכל מנורה מבטחים', 2026, 12, 29, 20, 45, 'היכל מנורה מבטחים', 'תל אביב', hot=True),
    Show('אופק אדנק', 'אופק אדנק - היכל מנורה מבטחים', 2026, 12, 30, 20, 45, 'היכל מנורה מבטחים', 'תל אביב', hot=True),
    Show('אביב גפן', 'אביב גפן - היכל התרבות תל אביב, אולם לאוי', 2026, 12, 30, 21, 0, 'היכל התרבות תל אביב, אולם לאוי', 'תל אביב', hot=False),
    Show('ישי ריבו', 'ישי ריבו - אולם מופעים גבעת ברנר, ברנרוק', 2026, 12, 31, 21, 0, 'אולם מופעים גבעת ברנר, ברנרוק', 'גבעת ברנר', hot=True),
    Show('שלמה ארצי', 'שלמה ארצי - היכל מנורה מבטחים', 2026, 12, 31, 21, 0, 'היכל מנורה מבטחים', 'תל אביב', hot=True),
    Show('מירי מסיקה', 'מירי מסיקה וקרן פלס - היכל מנורה מבטחים', 2027, 1, 2, 20, 30, 'היכל מנורה מבטחים', 'תל אביב', hot=False),
    Show('עופר לוי', 'עופר לוי - היכל מנורה מבטחים', 2027, 1, 5, 20, 45, 'היכל מנורה מבטחים', 'תל אביב', hot=False),
    Show('ישי ריבו', 'ישי ריבו - מיוזיק סיטי', 2027, 1, 6, 21, 0, 'מיוזיק סיטי', 'באר שבע', hot=True),
    Show('איתי לוי', 'איתי לוי - היכל מנורה מבטחים', 2027, 1, 7, 20, 45, 'היכל מנורה מבטחים', 'תל אביב', hot=True),
    Show('ישי ריבו', 'ישי ריבו - אקספו תל אביב, ביתן 2', 2027, 1, 7, 21, 0, 'אקספו תל אביב, ביתן 2', 'תל אביב', hot=True),
    Show('אהוד בנאי', 'אהוד בנאי - אולם מופעים גבעת ברנר, ברנרוק', 2027, 1, 7, 21, 0, 'אולם מופעים גבעת ברנר, ברנרוק', 'גבעת ברנר', hot=False),
    Show('ישי ריבו', 'ישי ריבו - אקספו תל אביב, ביתן 2', 2027, 1, 9, 21, 30, 'אקספו תל אביב, ביתן 2', 'תל אביב', hot=True),
    Show('אגם בוחבוט', 'אגם בוחבוט - היכל מנורה מבטחים', 2027, 1, 13, 20, 45, 'היכל מנורה מבטחים', 'תל אביב', hot=True),
    Show('אגם בוחבוט', 'אגם בוחבוט - היכל מנורה מבטחים', 2027, 1, 14, 20, 45, 'היכל מנורה מבטחים', 'תל אביב', hot=True),
    Show('מוניקה סקס', 'מוניקה סקס - זאפה חיפה', 2027, 1, 14, 21, 30, 'זאפה חיפה', 'חיפה', hot=False),
    Show('מירי מסיקה', 'מירי מסיקה - אולם מופעים גבעת ברנר, ברנרוק', 2027, 1, 14, 21, 0, 'אולם מופעים גבעת ברנר, ברנרוק', 'גבעת ברנר', hot=False),
    Show('גידי גוב', 'גידי גוב - זאפה ירושלים', 2027, 1, 15, 13, 30, 'זאפה ירושלים', 'ירושלים', hot=False),
    Show('עילי בוטנר', 'עילי בוטנר - זאפה תל אביב, מידטאון', 2027, 1, 15, 14, 0, 'זאפה תל אביב, מידטאון', 'תל אביב', hot=False),
    Show('עילי בוטנר', 'עילי בוטנר - זאפה תל אביב, מידטאון', 2027, 1, 15, 21, 30, 'זאפה תל אביב, מידטאון', 'תל אביב', hot=False),
    Show('אביתר בנאי', 'אביתר בנאי - אולם מופעים גבעת ברנר, ברנרוק', 2027, 1, 19, 21, 0, 'אולם מופעים גבעת ברנר, ברנרוק', 'גבעת ברנר', hot=False),
    Show('הפרויקט של רביבו', 'הפרויקט של רביבו - רידינג 3', 2027, 1, 19, 21, 30, 'רידינג 3', 'תל אביב', hot=False),
    Show('שלמה ארצי', 'שלמה ארצי - היכל התרבות תל אביב, אולם לאוי', 2027, 1, 22, 13, 0, 'היכל התרבות תל אביב, אולם לאוי', 'תל אביב', hot=True),
    Show('Engelbert Humperdinck', 'Engelbert Humperdinck - היכל התרבות תל אביב, אולם לאוי', 2027, 1, 25, 20, 30, 'היכל התרבות תל אביב, אולם לאוי', 'תל אביב', hot=False),
    Show('מושיק עפיה', 'מושיק עפיה - היכל מנורה מבטחים', 2027, 1, 26, 20, 45, 'היכל מנורה מבטחים', 'תל אביב', hot=False),
    Show('Engelbert Humperdinck', 'Engelbert Humperdinck - היכל התרבות תל אביב, אולם לאוי', 2027, 1, 26, 20, 30, 'היכל התרבות תל אביב, אולם לאוי', 'תל אביב', hot=False),
    Show('אביתר בנאי', 'אביתר בנאי - אודיטוריום חיפה', 2027, 1, 27, 20, 30, 'אודיטוריום חיפה', 'חיפה', hot=False),
    Show('יובל דיין', 'יובל דיין - זאפה הרצליה', 2027, 1, 28, 21, 30, 'זאפה הרצליה', 'הרצליה', hot=False),
    Show('בניה ברבי', 'בניה ברבי - זאפה חיפה', 2027, 1, 28, 21, 30, 'זאפה חיפה', 'חיפה', hot=False),
    Show('מאור כהן', 'מאור כהן - זאפה הרצליה', 2027, 1, 29, 14, 0, 'זאפה הרצליה', 'הרצליה', hot=False),
    Show('אביתר בנאי', 'אביתר בנאי - בית החייל תל אביב', 2027, 2, 2, 20, 30, 'בית החייל תל אביב', 'תל אביב', hot=False),
    Show('איתי לוי', 'איתי לוי - פיס ארנה ירושלים', 2027, 2, 4, 20, 45, 'פיס ארנה ירושלים', 'ירושלים', hot=True),
    Show('עידן רייכל', 'עידן רייכל - בנייני האומה', 2027, 2, 4, 20, 30, 'בנייני האומה', 'ירושלים', hot=False),
    Show('אביתר בנאי', 'אביתר בנאי - תיאטרון ירושלים, אולם שרובר', 2027, 2, 4, 21, 0, 'תיאטרון ירושלים, אולם שרובר', 'ירושלים', hot=False),
    Show('דני סנדרסון', 'דני סנדרסון - האנגר 11', 2027, 2, 5, 13, 30, 'האנגר 11', 'תל אביב', hot=False),
    Show('רביד פלוטניק', 'רביד פלוטניק - רידינג 3', 2027, 2, 6, 21, 0, 'רידינג 3', 'תל אביב', hot=False),
    Show('מור', 'מור - היכל מנורה מבטחים', 2027, 2, 9, 20, 45, 'היכל מנורה מבטחים', 'תל אביב', hot=True),
    Show('מור', 'מור - היכל מנורה מבטחים', 2027, 2, 10, 20, 45, 'היכל מנורה מבטחים', 'תל אביב', hot=True),
    Show('רביד פלוטניק', 'רביד פלוטניק - רידינג 3', 2027, 2, 10, 21, 0, 'רידינג 3', 'תל אביב', hot=False),
    Show('מור', 'מור - היכל מנורה מבטחים', 2027, 2, 11, 20, 45, 'היכל מנורה מבטחים', 'תל אביב', hot=True),
    Show('פול טראנק', 'פול טראנק - זאפה חיפה', 2027, 2, 11, 21, 30, 'זאפה חיפה', 'חיפה', hot=False),
    Show('דני סנדרסון', 'דני סנדרסון - אולם מופעים גבעת ברנר, ברנרוק', 2027, 2, 12, 21, 30, 'אולם מופעים גבעת ברנר, ברנרוק', 'גבעת ברנר', hot=False),
    Show('רביד פלוטניק', 'רביד פלוטניק - רידינג 3', 2027, 2, 13, 21, 0, 'רידינג 3', 'תל אביב', hot=False),
    Show('איתי לוי', 'איתי לוי - היכל מנורה מבטחים', 2027, 2, 13, 21, 15, 'היכל מנורה מבטחים', 'תל אביב', hot=True),
    Show('רביד פלוטניק', 'רביד פלוטניק - מרכז הקונגרסים חיפה', 2027, 2, 18, 21, 0, 'מרכז הקונגרסים חיפה', 'חיפה', hot=False),
    Show('רביד פלוטניק', 'רביד פלוטניק - רידינג 3', 2027, 2, 20, 21, 0, 'רידינג 3', 'תל אביב', hot=False),
    Show('עדן בן זקן', 'עדן בן זקן - היכל מנורה מבטחים', 2027, 2, 22, 20, 45, 'היכל מנורה מבטחים', 'תל אביב', hot=True),
    Show('עדן בן זקן', 'עדן בן זקן - היכל מנורה מבטחים', 2027, 2, 23, 20, 45, 'היכל מנורה מבטחים', 'תל אביב', hot=True),
    Show('עדן בן זקן', 'עדן בן זקן - היכל מנורה מבטחים', 2027, 2, 24, 20, 45, 'היכל מנורה מבטחים', 'תל אביב', hot=True),
)


class Command(BaseCommand):
    help = 'Add winter 2026-27 concerts (dry run unless --apply). Never edits existing rows.'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true', help='Write to the database.')

    def handle(self, *args, **options):
        apply = options['apply']
        if not apply:
            self.stdout.write(self.style.WARNING('תצוגה מקדימה (DRY RUN): לא נשמר כלום. להוספה: --apply'))

        created = skipped = 0
        new_artists: set[str] = set()
        new_venues: set[tuple[str, str]] = set()

        with transaction.atomic():
            if apply and connection.vendor == 'postgresql':
                # Serialize concurrent runs (double click, two admins): the second waits,
                # then sees the first run's rows and skips them.
                with connection.cursor() as cur:
                    cur.execute('SELECT pg_advisory_xact_lock(%s)', [742027])
            for show in SHOWS:
                artist = Artist.objects.filter(name=show.artist).order_by('pk').first()
                if artist is not None:
                    window = (show.when - timedelta(hours=3), show.when + timedelta(hours=3))
                    if Event.objects.filter(artist=artist, date__range=window).exists():
                        skipped += 1
                        self.stdout.write(f'  כבר קיים, מדלג: {show.name} {show.when:%d.%m.%Y %H:%M}')
                        continue
                elif apply:
                    artist = Artist.objects.create(
                        name=show.artist,
                        category='music',
                        is_international=show.artist in INTERNATIONAL,
                    )
                    new_artists.add(show.artist)
                else:
                    new_artists.add(show.artist)

                venue_place = Venue.objects.filter(name=show.venue, city=show.city).order_by('pk').first()
                if venue_place is None:
                    new_venues.add((show.venue, show.city))
                    if apply:
                        venue_place = Venue.objects.create(name=show.venue, city=show.city)

                if apply:
                    Event.objects.create(
                        artist=artist,
                        name=show.name,
                        date=show.when,
                        venue=show.venue if show.venue in LEGACY_VENUE_CHOICES else 'ישראל',
                        venue_place=venue_place,
                        city=show.city,
                        category='concert',
                        status='פעיל',
                        country='IL',
                        high_demand=show.hot,
                    )
                created += 1
                flag = ' [מבוקש]' if show.hot else ''
                self.stdout.write(f'  חדש: {show.name} {show.when:%d.%m.%Y %H:%M}, {show.city}{flag}')

        verb = 'נוספו' if apply else 'יתווספו'
        self.stdout.write(self.style.SUCCESS(
            f'{verb} {created} הופעות, {skipped} כבר קיימות. '
            f'אמנים חדשים: {len(new_artists)}. אולמות חדשים: {len(new_venues)}.'
        ))
        if new_artists:
            self.stdout.write('אמנים חדשים: ' + ', '.join(sorted(new_artists)))
