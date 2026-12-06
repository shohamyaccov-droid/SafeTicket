from django.core.management.base import BaseCommand

from users.review_requests import send_due_review_requests


class Command(BaseCommand):
    help = 'Email one Trustpilot review request per completed order, 48 hours to 14 days after the event.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='List recipients without sending email or writing timestamps.',
        )

    def handle(self, *args, **options):
        dry_run = bool(options['dry_run'])
        summary = send_due_review_requests(dry_run=dry_run)
        label = 'Would send' if dry_run else 'Sent'
        self.stdout.write(
            f'{label} buyer={summary["buyers"]} seller={summary["sellers"]} skipped={summary["skipped"]}'
        )
