from django.core.management.base import BaseCommand
from django.utils import timezone

from users.indexnow import catalog_indexnow_urls, notify_indexnow
from users.models import Event


class Command(BaseCommand):
    help = 'Submit upcoming event URLs and GEO landing pages to IndexNow.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Print the URL list without calling IndexNow.',
        )

    def handle(self, *args, **options):
        now = timezone.now()
        events = (
            Event.objects.filter(status='פעיל', date__gte=now)
            .exclude(slug__isnull=True)
            .exclude(slug='')
            .only('id', 'slug', 'venue', 'city', 'name')
            .order_by('date')
        )
        urls = catalog_indexnow_urls(events)
        self.stdout.write(f'{len(urls)} URLs')
        if options['dry_run']:
            for url in urls:
                self.stdout.write(url)
            return
        notify_indexnow(urls)
        self.stdout.write(self.style.SUCCESS('IndexNow submit finished (no-op when INDEXNOW_ENABLED is off).'))
