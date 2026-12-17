from django.core.management.base import BaseCommand

from users.buyer_event_reminders import DEFAULT_WINDOW_HOURS, send_due_buyer_event_reminders


class Command(BaseCommand):
    help = (
        'Email each buyer of a paid/completed order one reminder before the event: date, time, venue, '
        'signed download link, event-day tips and support WhatsApp. Idempotent per order '
        '(Order.buyer_reminder_sent_at). Suggested schedule: hourly (e.g. cron "15 * * * *") '
        f'with the default --window-hours {DEFAULT_WINDOW_HOURS}, so every buyer gets it roughly a day ahead. '
        'Not scheduled in render.yaml; add a cron job there when ready.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='List recipients without sending email or writing timestamps.',
        )
        parser.add_argument(
            '--window-hours',
            type=float,
            default=DEFAULT_WINDOW_HOURS,
            help=f'Remind for events starting within this many hours from now (default {DEFAULT_WINDOW_HOURS}).',
        )

    def handle(self, *args, **options):
        dry_run = bool(options['dry_run'])
        window = float(options['window_hours'])
        if window <= 0:
            self.stderr.write('--window-hours must be positive')
            return
        summary = send_due_buyer_event_reminders(dry_run=dry_run, window_hours=window)
        label = 'Would send' if dry_run else 'Sent'
        if dry_run:
            for order_id, _recipient in summary['recipients']:
                self.stdout.write(f'[DRY-RUN] order #{order_id}')
        self.stdout.write(
            f'{label} {summary["sent"]} buyer reminders; failed={summary["failed"]} skipped={summary["skipped"]}'
        )
