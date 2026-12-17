#!/usr/bin/env python
"""
Master seed for production: artists (remote images), events, venues/cities, admin user, QA superuser.

Also resets ADMIN_EMAIL password to ADMIN_TEMP_PASSWORD (see constant below) — change it after login;
the value is not printed to logs.

Dedicated QA user (QA_USER_EMAIL / QA_USER_PASSWORD): staff + superuser for /admin and E2E; password is not printed.

Uses get_or_create / update_or_create — safe to re-run (idempotent).

Images: Artist.image / cover_image are ImageFields; remote URLs are downloaded once via HTTP
(Unsplash CDN — allowed for hotlinking; we store a copy in MEDIA for Django).

How to run on Render (pick one)
--------------------------------
A) One-time start command (then revert to gunicorn-only):
   python seed_production.py && gunicorn safeticket.wsgi --bind 0.0.0.0:$PORT ...

B) Dashboard → Web Service → Shell (Basic+ plans):
   cd backend && python seed_production.py
   Uses DATABASE_URL from the service — prunes legacy placeholder events, re-seeds artists,
   the 4 launch shows + inventory, and 2 high_demand waitlist events (no tickets).

C) One-off local run against production DB:
   DATABASE_URL='postgres://...' python seed_production.py
   (from backend/ with venv activated)

After a successful seed, remove seed_production.py from Start Command if you used (A).

Production refresh (Render, after deploy)
---------------------------------------
1. Open Render Dashboard → your **Web Service** (e.g. safeticket-api) → **Shell** (requires paid instance).
2. Run:
       cd backend
       python seed_production.py
   The process uses the service `DATABASE_URL`. It prunes legacy placeholder events (incl. Coldplay /
   Taylor Swift / Hamilton / Real Madrid style names and old Hebrew demo rows), re-syncs the four launch
   shows + QA inventory, and upserts two high_demand waitlist events (no tickets).
3. Optional: verify in Django admin → Events / Ticket alerts.

**Stadium geometry refresh (Bloomfield / Menora / Eyal Golan rows)** — one-off; does **not** run on every boot:

    cd backend && python manage.py prune_stadium_catalog --reseed

Deletes events whose artist is אייל גולן or whose name/venue mentions בלומפילד or מנורה, clears Django cache,
then runs the same catalog seed as below (`_seed_all(skip_prune=True)` + inventory assertions).

This does **not** delete user accounts or paid orders; it **does** delete Events (and cascaded tickets)
that match the prune rules — take a DB backup before running if you have custom events you need to keep.
"""
from __future__ import annotations

import os
import sys

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'safeticket.settings')

import django
from django.conf import settings as django_settings

# Standalone script needs setup; `manage.py migrate` already configured Django before importing this module.
if not django_settings.configured:
    django.setup()


def _seed_log(msg: str) -> None:
    """Windows consoles often use cp1252 — migrations must not crash on Hebrew log output."""
    try:
        print(msg, flush=True)
    except UnicodeEncodeError:
        sys.stdout.buffer.write((msg + os.linesep).encode('utf-8', errors='replace'))
        sys.stdout.buffer.flush()


from datetime import datetime, timezone as dt_timezone
from decimal import Decimal
from zoneinfo import ZoneInfo
import uuid

import requests
from django.core.files.base import ContentFile
from django.db import OperationalError, transaction
from django.utils import timezone

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password

from users.models import Artist, Event, Ticket, Venue, VenueSection

User = get_user_model()
_seed_historical_apps = None


def _user_model():
    """Live User during normal seed; historical User model during data migrations."""
    if _seed_historical_apps is not None:
        return _seed_historical_apps.get_model('users', 'User')
    return User


def _seed_model(name: str, live_model):
    """Live model during normal seed; historical model during data migrations."""
    if _seed_historical_apps is not None:
        return _seed_historical_apps.get_model('users', name)
    return live_model


def _artist_model():
    return _seed_model('Artist', Artist)


def _event_model():
    return _seed_model('Event', Event)


def _ticket_model():
    return _seed_model('Ticket', Ticket)


def _venue_model():
    return _seed_model('Venue', Venue)


def _venue_section_model():
    return _seed_model('VenueSection', VenueSection)


ADMIN_EMAIL = 'shohamyaccov@gmail.com'
# Passwords MUST come from env — never hardcode production credentials in the repo.
ADMIN_TEMP_PASSWORD = (os.environ.get('SEED_ADMIN_TEMP_PASSWORD') or '').strip()

# Dedicated QA account for automated E2E (Django admin + API); idempotent when password env is set.
QA_USER_EMAIL = 'qa_bot@safeticket.com'
QA_USER_USERNAME = 'qa_bot'
QA_USER_PASSWORD = (
    os.environ.get('SEED_QA_PASSWORD')
    or os.environ.get('QA_PASSWORD')
    or ''
).strip()

IL_TZ = ZoneInfo('Asia/Jerusalem')


def _il_dt(year: int, month: int, day: int, hour: int, minute: int) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=IL_TZ)


def _launch_pdf_file(name: str) -> ContentFile:
    body = b'%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n'
    return ContentFile(body, name=name)


# Headliner artists only (launch inventory + waitlist lead magnets).
SEED_ARTISTS: list[dict] = [
    {
        'name': 'בן צור',
        'genre': 'מזרחית',
        'description': 'אמן ישראלי.',
        'image': 'https://images.unsplash.com/photo-1540039155633-ebb4a7940fd9?auto=format&fit=crop&w=800&q=80',
        'cover_image': 'https://images.unsplash.com/photo-1514525253161-7a46d19cd819?auto=format&fit=crop&w=1600&q=80',
    },
    {
        'name': 'איתי לוי',
        'genre': 'מזרחית',
        'description': 'זמר ישראלי.',
        'image': 'https://images.unsplash.com/photo-1516450360452-9312f5e86fc7?auto=format&fit=crop&w=800&q=80',
        'cover_image': 'https://images.unsplash.com/photo-1501612780327-45045589102c?auto=format&fit=crop&w=1600&q=80',
    },
    {
        'name': 'עומר אדם',
        'genre': 'פופ / מזרחית',
        'description': 'אמן ישראלי מוביל.',
        'image': 'https://images.unsplash.com/photo-1514525253161-7a46d19cd819?auto=format&fit=crop&w=800&q=80',
        'cover_image': 'https://images.unsplash.com/photo-1470229722913-7c0e2dbbafd3?auto=format&fit=crop&w=1600&q=80',
    },
    {
        'name': 'אייל גולן',
        'genre': 'מזרחית',
        'description': 'זמר ואמן ישראלי.',
        'image': 'https://images.unsplash.com/photo-1470229722913-7c0e2dbbafd3?auto=format&fit=crop&w=800&q=80',
        'cover_image': 'https://images.unsplash.com/photo-1501281668745-f7f57925c3b4?auto=format&fit=crop&w=1600&q=80',
    },
    {
        'name': 'עדן חסון',
        'genre': 'פופ',
        'description': 'זמרת ישראלית.',
        'image': 'https://images.unsplash.com/photo-1459749411175-04bf5292ceea?auto=format&fit=crop&w=800&q=80',
        'cover_image': 'https://images.unsplash.com/photo-1514525253161-7a46d19cd819?auto=format&fit=crop&w=1600&q=80',
    },
]

# Official launch headliners (inventory required for homepage marketplace feed).
SEED_LAUNCH_EVENTS: list[dict] = [
    {
        'name': 'איתי לוי - אמפי MAX',
        'date': _il_dt(2026, 5, 28, 20, 45),
        'venue': 'ישראל',
        'venue_struct': ('אמפי MAX (לייב פארק)', 'ראשון לציון'),
        'city': 'ראשון לציון',
        'category': 'concert',
        'artist_name': 'איתי לוי',
        'prices': [229, 269],
        'event_image': 'https://images.unsplash.com/photo-1516450360452-9312f5e86fc7?auto=format&fit=crop&w=1400&q=85',
    },
    {
        'name': 'עדן חסון - היכל מנורה',
        'date': _il_dt(2026, 6, 25, 20, 45),
        'venue': 'היכל מנורה מבטחים',
        'venue_struct': ('היכל מנורה מבטחים', 'תל אביב'),
        'city': 'תל אביב',
        'category': 'concert',
        'artist_name': 'עדן חסון',
        'prices': [199, 299, 399],
        'event_image': 'https://images.unsplash.com/photo-1459749411175-04bf5292ceea?auto=format&fit=crop&w=1400&q=85',
    },
]

VENUE_SECTIONS: dict[tuple[str, str], list[str]] = {
    ('היכל מנורה מבטחים', 'תל אביב'): [
        *[f'{n} תחתון' for n in range(1, 13)],
        *[f'{n} עליון' for n in range(1, 13)],
    ],
    ('אצטדיון בלומפילד', 'תל אביב'): [
        *[str(n) for n in range(201, 210)],
        *[str(n) for n in range(214, 217)],
        *[str(n) for n in range(221, 230)],
        *[str(n) for n in range(234, 237)],
        *[str(n) for n in range(301, 339)],
        *[str(n) for n in range(404, 407)],
        *[str(n) for n in range(419, 432)],
        # Concert layout (BloomfieldConcertMap) — same venue, category=concert
        *[f'A{n}' for n in range(1, 7)],
        *[f'B{n}' for n in range(1, 6)],
        *[f'C{n}' for n in range(1, 6)],
        *[str(n) for n in range(101, 107)],
        *[str(n) for n in range(42, 48)],
        *[f'{n}A' for n in range(70, 81)],
        *[f'{n}B' for n in range(71, 81)],
    ],
    ('פיס ארנה ירושלים', 'ירושלים'): [
        *[str(n) for n in range(101, 123)],
        *[str(n) for n in range(301, 331)],
    ],
}

# High-demand “coming soon” rows — no tickets; drives homepage waitlist CTA.
SEED_WAITLIST_EVENTS: list[dict] = [
    {
        'name': 'גמר גביע המדינה בכדורגל',
        'date': _il_dt(2026, 5, 25, 20, 0),
        'venue': 'סמי עופר',
        'venue_struct': ('אצטדיון סמי עופר', 'חיפה'),
        'city': 'חיפה',
        'category': 'sport',
        'artist_name': None,
        'home_team': None,
        'away_team': None,
        'tournament': 'גביע המדינה',
        'event_image': 'https://images.unsplash.com/photo-1574629810360-7efbbe195018?auto=format&fit=crop&w=1400&q=85',
    },
]

_LEGACY_EVENT_NAME_SUBSTRINGS = (
    'coldplay',
    'taylor swift',
    'hamilton',
    'real madrid',
    'eras tour',
    'music of the spheres',
    'the eras',
)

_LEGACY_EVENT_NAMES_EXACT = {
    'מכבי תל אביב VS הפועל תל אביב',
    'עומר אדם - היכל מנורה מבטחים',
    'עומר אדם',
    'הצגה: שומרי הסף — תיאטרון הבימה',
    'פסטיבל קיץ תל אביב — ליין אמנים',
    'סטנדאפ: לילה של צחוק',
}


def prune_stadium_catalog_refresh_targets(*, dry_run: bool = False) -> list[dict]:
    """
    One-off catalog reset: remove events tied to Eyal Golan, Bloomfield, or Menora so the next
    seed_production / launch seed recreates rows with fresh ticket listing_group_ids and UI mapping.

    Does NOT run automatically on every seed — use management command `prune_stadium_catalog` on Render shell.

    Tickets and TicketAlerts CASCADE with Event. Clears Django cache after delete (LocMem in default settings).
    """
    from django.core.cache import cache

    from users.production_safety import refuse_destructive

    if not dry_run:
        refuse_destructive('prune_stadium_catalog_refresh_targets')

    matches: list[dict] = []
    for ev in Event.objects.select_related('artist', 'venue_place').all().iterator():
        artist = (ev.artist.name if ev.artist else '') or ''
        name = (ev.name or '') or ''
        venue = (ev.venue or '') or ''
        vp_name = (ev.venue_place.name if ev.venue_place else '') or ''
        blob_lower = f'{artist} {name} {venue} {vp_name}'.lower()
        hay_he = f'{artist} {name} {venue} {vp_name}'
        hit = False
        reasons: list[str] = []
        if 'אייל גולן' in artist or 'eyal golan' in blob_lower:
            hit = True
            reasons.append('artist_eyal_golan')
        if 'בלומפילד' in hay_he or 'bloomfield' in blob_lower:
            hit = True
            reasons.append('venue_bloomfield')
        if 'מנורה' in hay_he or 'menora' in blob_lower or 'מבטחים' in hay_he:
            hit = True
            reasons.append('venue_menora')
        if hit:
            matches.append(
                {
                    'id': ev.pk,
                    'name': name,
                    'date': ev.date,
                    'reasons': reasons,
                }
            )

    if dry_run:
        _seed_log(f'[seed] stadium prune (dry-run): would delete {len(matches)} events: {[m["id"] for m in matches]}')
        return matches

    deleted_ids = [m['id'] for m in matches]
    if deleted_ids:
        from users.catalog_cleanup import delete_events

        delete_events(Event.objects.filter(pk__in=deleted_ids))
        _seed_log(f'[seed] stadium prune: deleted {len(deleted_ids)} events (ids={deleted_ids})')
    else:
        _seed_log('[seed] stadium prune: no matching events')

    try:
        cache.clear()
        _seed_log('[seed] Django cache cleared after stadium prune')
    except Exception as ex:
        _seed_log(f'[seed] cache.clear() skipped: {ex!r}')

    return matches


def prune_legacy_placeholder_events() -> None:
    """Remove old demo / duplicate catalog rows before re-seeding (production-safe names only)."""
    from users.production_safety import is_production_locked

    # Nuclear block: never prune placeholders in production / non-DEBUG.
    if is_production_locked():
        _seed_log('[seed] prune_legacy_placeholder_events: skipped (production safety lock)')
        return

    from users.models import Order

    # Never prune when the marketplace already has order history — deleting Events can
    # cascade tickets and erase live inventory referenced by paid/pending checkouts.
    if Order.objects.exists():
        _seed_log('[seed] prune_legacy_placeholder_events: skipped (orders exist — refusing destructive prune)')
        return

    from users.catalog_cleanup import delete_events

    deleted = 0
    for ev in Event.objects.all().iterator():
        name = (ev.name or '').strip()
        low = name.lower()
        if any(s in low for s in _LEGACY_EVENT_NAME_SUBSTRINGS):
            delete_events(Event.objects.filter(pk=ev.pk))
            deleted += 1
            continue
        if name in _LEGACY_EVENT_NAMES_EXACT:
            delete_events(Event.objects.filter(pk=ev.pk))
            deleted += 1
    if deleted:
        _seed_log(f'[seed] pruned {deleted} legacy / placeholder events')


def _download_to_imagefield(instance, field_name: str, url: str) -> None:
    field = getattr(instance, field_name)
    if field and field.name:
        return
    try:
        r = requests.get(
            url,
            timeout=25,
            headers={'User-Agent': 'TradeTix-Seed/1.0 (+https://tradetix.local)'},
        )
        r.raise_for_status()
        ext = 'jpg'
        ct = (r.headers.get('content-type') or '').lower()
        if 'png' in ct:
            ext = 'png'
        elif 'webp' in ct:
            ext = 'webp'
        fname = f'seed_{field_name}_{instance.pk or "new"}.{ext}'
        field.save(fname, ContentFile(r.content), save=True)
    except Exception as ex:
        # Avoid UnicodeEncodeError on Windows consoles when `instance` repr contains Hebrew.
        _seed_log(
            f'  [seed] skip {field_name} pk={getattr(instance, "pk", None)} model={instance.__class__.__name__}: {ex!r}'
        )
        err = str(ex).lower()
        if 'signature' in err or 'invalid' in err or 'cloudinary' in err:
            _seed_log(
                '  [seed] Cloudinary/media hint: verify CLOUDINARY_URL (or CLOUDINARY_* env) matches '
                'the dashboard; see safeticket.settings CLOUDINARY_STORAGE.'
            )


def seed_admin() -> None:
    qs = _user_model().objects.filter(email__iexact=ADMIN_EMAIL)
    if not qs.exists():
        _seed_log(f'[seed] WARNING: no user {ADMIN_EMAIL!r} — register first, then re-run seed.')
        return
    u = qs.first()
    update_fields = ['is_superuser', 'is_staff', 'role']
    if ADMIN_TEMP_PASSWORD:
        u.password = make_password(ADMIN_TEMP_PASSWORD)
        update_fields.insert(0, 'password')
    else:
        _seed_log(
            '[seed] admin password unchanged (set SEED_ADMIN_TEMP_PASSWORD to reset)'
        )
    u.is_superuser = True
    u.is_staff = True
    u.role = 'seller'
    u.save(update_fields=update_fields)
    _seed_log(f'[seed] admin OK: {u.username} (staff, superuser, seller)')


def seed_qa_user() -> None:
    """
    Ensure QA bot user exists with staff/superuser.
    Password is set only when SEED_QA_PASSWORD / QA_PASSWORD is present in the environment.
    Never runs on production (see production_safety.qa_bot_allowed).
    """
    from users.production_safety import qa_bot_allowed

    if not qa_bot_allowed():
        _seed_log('[seed] QA user skipped (production lock / ALLOW_QA_BOT not set)')
        return
    u, created = _user_model().objects.update_or_create(
        username=QA_USER_USERNAME,
        defaults={
            'email': QA_USER_EMAIL,
            'is_staff': True,
            'is_superuser': True,
            'role': 'seller',
            'is_email_verified': True,
        },
    )
    if QA_USER_PASSWORD:
        u.password = make_password(QA_USER_PASSWORD)
        u.save(update_fields=['password'])
    elif created:
        _seed_log(
            '[seed] QA user created without password — set SEED_QA_PASSWORD and re-run seed'
        )
    action = 'created' if created else 'updated'
    _seed_log(
        f'[seed] QA user {action}: {QA_USER_USERNAME} <{QA_USER_EMAIL}> (staff, superuser, seller; password not printed)'
    )


def seed_artists() -> None:
    ArtistModel = _artist_model()
    for row in SEED_ARTISTS:
        name = row['name']
        artist, created = ArtistModel.objects.get_or_create(
            name=name,
            defaults={
                'description': row.get('description') or '',
                'genre': row.get('genre') or '',
            },
        )
        if not created:
            artist.description = row.get('description') or artist.description
            artist.genre = row.get('genre') or artist.genre
            artist.save(update_fields=['description', 'genre'])
        _download_to_imagefield(artist, 'image', row['image'])
        if row.get('cover_image'):
            _download_to_imagefield(artist, 'cover_image', row['cover_image'])
        status = 'created' if created else 'updated'
        _seed_log(f'[seed] artist {status}: {name}')


def seed_launch_events_and_tickets() -> None:
    """Official launch shows + verified listing inventory (feed requires active tickets)."""
    seller = _user_model().objects.filter(username=QA_USER_USERNAME).first()
    if not seller:
        _seed_log('[seed] launch inventory skipped — QA user missing')
        return

    ArtistModel = _artist_model()
    EventModel = _event_model()
    TicketModel = _ticket_model()
    VenueModel = _venue_model()
    VenueSectionModel = _venue_section_model()
    artists_by_name = {a.name: a for a in ArtistModel.objects.all()}

    for row in SEED_LAUNCH_EVENTS:
        vname, vcity = row['venue_struct']
        venue_obj, _ = VenueModel.objects.get_or_create(name=vname, city=vcity)
        for section_name in VENUE_SECTIONS.get((vname, vcity), []):
            VenueSectionModel.objects.get_or_create(venue=venue_obj, name=section_name)
        artist = artists_by_name.get(row['artist_name'])
        if not artist:
            _seed_log(f'[seed] launch event skipped (no artist): {row["name"]}')
            continue
        defaults = {
            'venue': row['venue'],
            'city': row['city'],
            'category': row['category'],
            'status': 'פעיל',
            'artist': artist,
            'home_team': None,
            'away_team': None,
            'tournament': None,
            'country': 'IL',
            'venue_place': venue_obj,
            'high_demand': True,
        }
        ev, created = EventModel.objects.update_or_create(
            name=row['name'],
            date=row['date'],
            defaults=defaults,
        )
        _download_to_imagefield(ev, 'image', row['event_image'])
        action = 'created' if created else 'updated'
        _seed_log(f'[seed] launch event {action}: {ev.name} @ {ev.date}')

        for price in row['prices']:
            dec_price = Decimal(price)
            row_key = f'launch-tier-{price}'
            existing = TicketModel.objects.filter(event=ev, seller_id=seller.pk, seat_row=row_key).first()
            if existing:
                if existing.original_price != dec_price:
                    existing.original_price = dec_price
                    existing.asking_price = dec_price
                    existing.save(update_fields=['original_price', 'asking_price', 'updated_at'])
                continue
            t = TicketModel(
                seller_id=seller.pk,
                event=ev,
                event_name=ev.name,
                event_date=ev.date,
                venue=ev.venue,
                original_price=dec_price,
                asking_price=dec_price,
                available_quantity=2,
                verification_status='מאומת',
                status='active',
                seat_row=row_key,
                listing_group_id=str(uuid.uuid4()),
                pdf_file=_launch_pdf_file(f'launch_e{ev.id}_{price}.pdf'),
            )
            t.save()
            _seed_log(f'[seed] launch ticket: event={ev.id} price={price} NIS')


def seed_waitlist_events() -> None:
    """High-demand upcoming events with intentionally no listings — waitlist / lead capture."""
    ArtistModel = _artist_model()
    EventModel = _event_model()
    VenueModel = _venue_model()
    artists_by_name = {a.name: a for a in ArtistModel.objects.all()}
    for row in SEED_WAITLIST_EVENTS:
        an = row.get('artist_name')
        artist = artists_by_name.get(an) if an else None
        vname, vcity = row['venue_struct']
        venue_obj, _ = VenueModel.objects.get_or_create(name=vname, city=vcity)
        defaults = {
            'venue': row['venue'],
            'city': row['city'],
            'category': row['category'],
            'status': 'פעיל',
            'artist': artist,
            'home_team': row.get('home_team') or None,
            'away_team': row.get('away_team') or None,
            'tournament': row.get('tournament') or None,
            'country': 'IL',
            'venue_place': venue_obj,
            'high_demand': True,
        }
        ev, created = EventModel.objects.update_or_create(
            name=row['name'],
            date=row['date'],
            defaults=defaults,
        )
        if row.get('event_image'):
            _download_to_imagefield(ev, 'image', row['event_image'])
        action = 'created' if created else 'updated'
        _seed_log(f'[seed] waitlist event {action}: {ev.name} @ {ev.date} (no tickets)')


def _expected_catalog_event_names() -> frozenset:
    return frozenset(r['name'] for r in SEED_LAUNCH_EVENTS) | frozenset(r['name'] for r in SEED_WAITLIST_EVENTS)


def assert_catalog_event_inventory() -> None:
    """
    Post-condition for production catalog: launch + waitlist events from this module only,
    launch rows have active ticket stock, waitlist rows have zero tickets and high_demand.
    """
    from django.db.models import Sum

    EventModel = _event_model()
    TicketModel = _ticket_model()
    expected = _expected_catalog_event_names()
    n_expected = len(expected)
    n_ev = EventModel.objects.count()
    if n_ev != n_expected:
        raise RuntimeError(f'Catalog seed: expected exactly {n_expected} events, found {n_ev}')
    got_names = frozenset(EventModel.objects.values_list('name', flat=True))
    if got_names != expected:
        raise RuntimeError(
            f'Catalog seed: event name set mismatch.\nExpected: {sorted(expected)}\nGot: {sorted(got_names)}'
        )

    for row in SEED_LAUNCH_EVENTS:
        ev = EventModel.objects.filter(name=row['name'], date=row['date']).first()
        if not ev:
            raise RuntimeError(f'Catalog seed: missing launch event {row["name"]!r}')
        listed = (
            TicketModel.objects.filter(event=ev, status='active').aggregate(s=Sum('available_quantity'))['s'] or 0
        )
        if listed < 1:
            raise RuntimeError(f'Catalog seed: launch event {row["name"]!r} has no active ticket quantity')

    for row in SEED_WAITLIST_EVENTS:
        ev = EventModel.objects.filter(name=row['name'], date=row['date']).first()
        if not ev:
            raise RuntimeError(f'Catalog seed: missing waitlist event {row["name"]!r}')
        if not ev.high_demand:
            raise RuntimeError(f'Catalog seed: waitlist event {row["name"]!r} must have high_demand=True')
        if TicketModel.objects.filter(event=ev).exists():
            raise RuntimeError(f'Catalog seed: waitlist event {row["name"]!r} must have zero tickets')


@transaction.atomic
def _seed_all(*, skip_prune: bool = False) -> None:
    if not skip_prune:
        prune_legacy_placeholder_events()
    seed_admin()
    seed_qa_user()
    _seed_log(
        '[seed] skipping Unsplash/launch/waitlist catalog — owned by seed_client_catalog '
        '(copyright-safe, no extra artists, no images)'
    )
    _seed_log(f'[seed] done: {_artist_model().objects.count()} artists, {_event_model().objects.count()} events total in DB')


def run_after_total_wipe(historical_apps=None) -> None:
    """
    Rebuild catalog after all Event/Ticket rows were removed (e.g. data migration).
    Skips prune — DB is already clean.

    Historical migration 0046 still expects the launch/waitlist inventory.
    Runtime boot uses seed_client_catalog instead (see start_render.sh).

    Pass ``historical_apps`` from RunPython so User queries match the migration-era schema.
    """
    global _seed_historical_apps
    prev = _seed_historical_apps
    _seed_historical_apps = historical_apps
    try:
        seed_admin()
        seed_qa_user()
        seed_artists()
        seed_launch_events_and_tickets()
        seed_waitlist_events()
        assert_catalog_event_inventory()
    finally:
        _seed_historical_apps = prev


def main() -> int:
    _seed_log('[seed] starting seed_production.py')
    try:
        _seed_all(skip_prune=False)
    except OperationalError as e:
        # Render: transient DNS / DB cold-start must NOT prevent Gunicorn from booting (502 for all traffic).
        _seed_log(f'[seed] WARNING: seed skipped — DB unavailable: {e}')
        return 0
    return 0


if __name__ == '__main__':
    sys.exit(main())
