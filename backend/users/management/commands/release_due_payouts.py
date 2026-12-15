"""
Promote orders past the escrow threshold (event end + 36h) and release eligible
seller payouts into wallets.

Until now this only happened lazily when an admin opened the payouts list or a
seller opened their wallet. Run it from a scheduler (e.g. a Render cron job,
hourly) so sellers see released funds on time:

    python manage.py release_due_payouts

It uses exactly the same functions as those views, so every guard (dispute_open,
event status, PayMe re-verification) applies. It is idempotent.
"""
from django.core.management.base import BaseCommand

from users.payout_views import _promote_orders_past_escrow_threshold
from wallets.services import release_eligible_wallet_payouts


class Command(BaseCommand):
    help = 'Promote orders past escrow threshold and release eligible seller payouts (idempotent).'

    def handle(self, *args, **options):
        promoted = _promote_orders_past_escrow_threshold()
        released = release_eligible_wallet_payouts()
        self.stdout.write(self.style.SUCCESS(f'promoted={promoted} released={released}'))
