"""Read-only money report: paid orders lacking a payout, refunds needing staff follow-up."""
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db.models import Q
from django.utils import timezone

from users.models import Order, SellerPayout
from users.payments import CLAWBACK_MARKER, PARTIAL_REFUND_MARKER


class Command(BaseCommand):
    help = (
        'Read-only report (changes nothing): paid/completed orders lacking a SellerPayout, refunded '
        'orders whose payout was transferred / needs clawback, old needs_refund orders, partial refunds.'
    )

    def add_arguments(self, parser):
        parser.add_argument('--needs-refund-days', type=int, default=3)

    def handle(self, *args, **options):
        orphans = list(
            Order.objects.filter(status__in=('paid', 'completed'), seller_payout__isnull=True)
            .order_by('id')
            .values_list('id', 'status', 'total_amount', 'currency', 'event_name', 'created_at')
        )
        if not orphans:
            self.stdout.write('No paid orders without a payout.')
        else:
            self.stdout.write(f'{len(orphans)} paid order(s) without SellerPayout:')
            for oid, st, total, cur, event, created in orphans:
                self.stdout.write(
                    f'  order #{oid} status={st} total={total} {cur} event="{event}" created={created:%Y-%m-%d %H:%M}'
                )

        clawback = list(
            Order.objects.filter(status='refunded')
            .filter(
                Q(needs_refund_reason__contains=CLAWBACK_MARKER)
                | Q(seller_payout__payout_status=SellerPayout.PayoutStatus.TRANSFERRED)
            )
            .order_by('id')
            .values_list('id', 'total_amount', 'currency', 'event_name')
            .distinct()
        )
        if clawback:
            self.stdout.write(f'{len(clawback)} refunded order(s) needing seller clawback:')
            for oid, total, cur, event in clawback:
                self.stdout.write(f'  clawback order #{oid} total={total} {cur} event="{event}"')

        cutoff = timezone.now() - timedelta(days=options['needs_refund_days'])
        old = list(
            Order.objects.filter(status='needs_refund')
            .filter(Q(needs_refund_at__lte=cutoff) | Q(needs_refund_at__isnull=True, updated_at__lte=cutoff))
            .order_by('id')
            .values_list('id', 'total_amount', 'currency', 'event_name')
        )
        if old:
            self.stdout.write(f'{len(old)} needs_refund order(s) older than {options["needs_refund_days"]} days:')
            for oid, total, cur, event in old:
                self.stdout.write(f'  needs_refund order #{oid} total={total} {cur} event="{event}"')

        partial = list(
            Order.objects.filter(needs_refund_reason__contains=PARTIAL_REFUND_MARKER)
            .exclude(status='refunded')
            .order_by('id')
            .values_list('id', 'total_amount', 'currency', 'event_name')
        )
        if partial:
            self.stdout.write(f'{len(partial)} order(s) with partial refund pending staff review:')
            for oid, total, cur, event in partial:
                self.stdout.write(f'  partial refund order #{oid} total={total} {cur} event="{event}"')
