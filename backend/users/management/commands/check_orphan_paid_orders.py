"""Read-only report: paid/completed orders that have no SellerPayout row."""
from django.core.management.base import BaseCommand

from users.models import Order


class Command(BaseCommand):
    help = 'List paid/completed orders lacking a SellerPayout (read-only; changes nothing).'

    def handle(self, *args, **options):
        orphans = list(
            Order.objects.filter(status__in=('paid', 'completed'), seller_payout__isnull=True)
            .order_by('id')
            .values_list('id', 'status', 'total_amount', 'currency', 'event_name', 'created_at')
        )
        if not orphans:
            self.stdout.write('No paid orders without a payout.')
            return
        self.stdout.write(f'{len(orphans)} paid order(s) without SellerPayout:')
        for oid, st, total, cur, event, created in orphans:
            self.stdout.write(f'  order #{oid} status={st} total={total} {cur} event="{event}" created={created:%Y-%m-%d %H:%M}')
