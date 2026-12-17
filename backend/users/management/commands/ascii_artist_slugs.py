"""
Move artists whose public slug is still Hebrew (e.g. /artist/ישי-ריבו) to the ASCII
alias in users.seo.ARTIST_SLUG_ALIASES, and re-slug their events.

Dry run by default; pass --apply to write. Old Hebrew artist URLs keep resolving
(resolve_artist_by_identifier) and old event slugs are kept on Event.legacy_slug.
"""
from django.core.management.base import BaseCommand
from django.db import transaction

from users.models import Artist, Event
from users.seo import ARTIST_SLUG_ALIASES, _normalize_artist_name, ensure_unique_artist_slug


class Command(BaseCommand):
    help = 'Switch Hebrew artist slugs to their ASCII aliases (dry run unless --apply).'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true', help='Write the changes.')

    def handle(self, *args, **opts):
        apply = opts['apply']
        changed = 0
        for artist in Artist.objects.order_by('pk'):
            alias = ARTIST_SLUG_ALIASES.get(_normalize_artist_name(artist.name))
            if not alias or artist.slug == alias or (artist.slug or '').isascii():
                continue
            desired = ensure_unique_artist_slug(artist, alias)
            self.stdout.write(f'{artist.pk}: {artist.slug} -> {desired}')
            changed += 1
            if not apply:
                continue
            with transaction.atomic():
                Artist.objects.filter(pk=artist.pk).update(slug=desired)
                for event in Event.objects.filter(artist_id=artist.pk).order_by('pk'):
                    old = event.slug
                    event.save(update_fields=['slug', 'legacy_slug'])
                    if event.slug != old:
                        self.stdout.write(f'   event {event.pk}: {old} -> {event.slug}')
        mode = 'updated' if apply else 'would update (dry run; pass --apply)'
        self.stdout.write(self.style.SUCCESS(f'{changed} artists {mode}'))
