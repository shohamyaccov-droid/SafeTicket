from django.core.management.base import BaseCommand, CommandError
from django.db.models import Count

from users.models import Order


class Command(BaseCommand):
    help = (
        'READ-ONLY. Print Order.payme_transaction_id values shared by more than one order. '
        'Run against production before deploying migration 0097 (unique constraint); '
        'exits non-zero when duplicates exist. Never modifies data.'
    )

    def handle(self, *args, **options):
        dupes = list(
            Order.objects.exclude(payme_transaction_id__isnull=True)
            .exclude(payme_transaction_id='')
            .values('payme_transaction_id')
            .annotate(n=Count('id'))
            .filter(n__gt=1)
            .order_by('-n', 'payme_transaction_id')
        )
        if not dupes:
            self.stdout.write(self.style.SUCCESS('No duplicate payme_transaction_id values. Safe to migrate.'))
            return
        self.stdout.write(self.style.ERROR(f'{len(dupes)} duplicated payme_transaction_id value(s):'))
        for row in dupes:
            sale_id = row['payme_transaction_id']
            self.stdout.write(f'  sale_id={sale_id} orders={row["n"]}')
            for order in Order.objects.filter(payme_transaction_id=sale_id).order_by('id'):
                self.stdout.write(
                    f'    order_id={order.pk} status={order.status} payme_status={order.payme_status} '
                    f'total={order.total_amount} created_at={order.created_at:%Y-%m-%d %H:%M}'
                )
        raise CommandError('Resolve duplicates manually before applying migration 0097.')
