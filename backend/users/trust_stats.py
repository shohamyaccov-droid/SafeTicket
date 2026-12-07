"""Public trust counters. Counts only. No money, no identities, no invented scores."""
from django.db.models import Q
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from users.models import Order, SellerPayout

# A handful of rows reads like a placeholder. Hide the metric until the sample is real.
MIN_COMPLETED_ORDERS = 10
MIN_ENTRY_SAMPLE = 10

FULFILLED_STATUSES = ('paid', 'completed')
REFUND_Q = (
    Q(payme_status__icontains='refund')
    | Q(payme_status__icontains='chargeback')
    | Q(payme_status__icontains='cancel')
)


def _count_metric(count, minimum):
    if count < minimum:
        return {'available': False}
    return {'available': True, 'value': int(count)}


def _rate_metric(success, sample, minimum):
    if sample < minimum or success <= 0 or success > sample:
        return {'available': False}
    tenths = (int(success) * 1000) // int(sample)
    if tenths <= 0:
        return {'available': False}
    value = tenths // 10 if tenths % 10 == 0 else tenths / 10
    return {'available': True, 'value': value, 'sample_size': int(sample)}


def _fulfilled_orders():
    return Order.objects.filter(status__in=FULFILLED_STATUSES).exclude(REFUND_Q)


def public_trust_stats():
    """
    completed_orders: paid purchases that were not refunded.
    successful_entry: share of those purchases whose escrow window has closed
    and whose seller payout was not cancelled. This is the stored outcome
    (no separate gate-scan table).
    verified_reviews: not stored in the database (review mail goes to Trustpilot
    and Google). Always unavailable — never a made-up average.
    """
    now = timezone.now()
    fulfilled = _fulfilled_orders()
    completed_count = fulfilled.count()

    settled = fulfilled.filter(
        payout_eligible_date__isnull=False,
        payout_eligible_date__lte=now,
    )
    sample = settled.count()
    failed = SellerPayout.objects.filter(
        order_id__in=settled.values('id'),
        payout_status=SellerPayout.PayoutStatus.CANCELLED,
    ).count()
    success = max(sample - failed, 0)

    return {
        'completed_orders': _count_metric(completed_count, MIN_COMPLETED_ORDERS),
        'successful_entry': _rate_metric(success, sample, MIN_ENTRY_SAMPLE),
        'verified_reviews': {'available': False},
    }


def _csrf_passthrough(view):
    view.csrf_exempt = True
    return view


@_csrf_passthrough
@api_view(['GET'])
@permission_classes([AllowAny])
def trust_stats_view(request):
    return Response(
        public_trust_stats(),
        status=200,
        headers={'Cache-Control': 'public, max-age=60'},
    )
