from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt, ensure_csrf_cookie
from django.middleware.csrf import get_token
from django.core.management import call_command

from rest_framework import generics, status, viewsets
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.throttling import ScopedRateThrottle
from .throttles import (
    AnalyticsTrackScopedThrottle,
    AlertSubscribeScopedThrottle,
    AlertUnsubscribeScopedThrottle,
    AuthLoginScopedThrottle,
    AuthRegisterScopedThrottle,
    CheckoutMutationScopedThrottle,
    CheckoutReserveScopedThrottle,
    OffersMutationScopedThrottle,
    PublicCatalogScopedThrottle,
    SellerBankChangeScopedThrottle,
    SmsVerificationScopedThrottle,
)
from .querysets import (
    EVENT_CATALOG_SELECT_RELATED,
    TICKET_CATALOG_SELECT_RELATED,
    annotate_active_tickets_total,
    annotate_waitlist_count,
    event_venue_sections_prefetch,
)
from rest_framework.decorators import api_view, authentication_classes, permission_classes, action, throttle_classes
from rest_framework.permissions import AllowAny, IsAuthenticated, IsAuthenticatedOrReadOnly
from rest_framework.response import Response
from rest_framework.exceptions import APIException, AuthenticationFailed, PermissionDenied
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView
from rest_framework_simplejwt.serializers import TokenRefreshSerializer
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
from django.contrib.auth import get_user_model
from django.shortcuts import get_object_or_404
from django.http import Http404, HttpResponse, JsonResponse
from django.views.decorators.http import require_GET
from django.db.models import F, Q, Count, Sum, Exists, OuterRef, Value, Prefetch, DecimalField, IntegerField
from django.db.models.functions import Coalesce
from decimal import Decimal, InvalidOperation
from django.db import IntegrityError, transaction
from django.core.files.base import ContentFile
import io
import re
import logging
import zipfile
from collections import defaultdict
import secrets
import traceback
import uuid
from pypdf import PdfReader, PdfWriter
from .cart_identity import (
    anonymous_reservation_email_q,
    anonymous_reservation_matches,
    cart_token_email,
    stored_anonymous_reservation_email,
)

logger = logging.getLogger(__name__)

# Hide internal checkout test artists from browse/recommended discovery.
DISCOVERY_EXCLUDED_ARTIST_NAMES = (
    'אמן בדיקת Checkout א',
    'אמן בדיקת Checkout ב',
    'א Checkout אמן בדיקת',
    'ב Checkout אמן בדיקת',
)

# Sell artist dropdown: music festivals (e.g. NEXT 2026) share the concert/festival flow.
SELL_MUSIC_EVENT_CATEGORIES = ('concert', 'festival')


def parse_sell_event_categories(query_params):
    """Map Sell-page category filters to Event.category values.

    Concert listings include festivals so acts like NEXT appear under הופעות.
    """
    raw = query_params.get('category') if query_params is not None else None
    if raw in (None, '', 'all'):
        return SELL_MUSIC_EVENT_CATEGORIES
    cats = []
    for part in str(raw).split(','):
        c = part.strip().lower()
        if not c:
            continue
        if c in ('sport', 'sports'):
            cats.extend(('sport', 'football', 'basketball'))
        elif c in ('concert', 'music'):
            cats.extend(SELL_MUSIC_EVENT_CATEGORIES)
        elif c == 'festival':
            cats.extend(SELL_MUSIC_EVENT_CATEGORIES)
        else:
            cats.append(c)
    return tuple(dict.fromkeys(cats)) or SELL_MUSIC_EVENT_CATEGORIES


def csrf_required(view):
    """
    API endpoints are authenticated via JWT (Authorization/Cookie), not Django sessions.
    On cross-origin iOS Safari, CSRF cookies can be blocked by ITP and cause false 403s.
    Keep these DRF endpoints CSRF-exempt and rely on auth/permissions/throttles instead.
    """
    view.csrf_exempt = True
    return view


def _purchase_orders_for_user(user):
    """Paid purchases owned by account or purchased with the same email.

    Keep this aligned with user_can_access_ticket_pdf so the dashboard shows
    every ticket the signed-in buyer is allowed to download.
    """
    return Order.objects.filter(_buyer_order_scope(user), status__in=['paid', 'completed'])


def _buyer_order_scope(user):
    """Orders owned by the account, or bought as guest with the same verified email."""
    email = (getattr(user, 'email', None) or '').strip().lower()
    scope = Q(user=user)
    if email and getattr(user, 'is_email_verified', False):
        scope |= Q(guest_email__iexact=email)
    return scope


BUYER_REFUND_ORDER_STATUSES = ('needs_refund', 'refunded')


def _refund_orders_for_user(user):
    """Buyer orders that were (or are being) refunded. Never grants PDF access."""
    return (
        Order.objects.filter(_buyer_order_scope(user), status__in=BUYER_REFUND_ORDER_STATUSES)
        .select_related('ticket__event', 'ticket__event__artist')
    )


def _checkout_expected_breakdown(*, ticket, order_quantity, negotiated_offer=None, coupon_code: str = ''):
    """
    Server-authoritative checkout lines: ticket_price, platform_fee, total_to_pay.
    
    CRITICAL FOR PRICE INTEGRITY:
    - Always reads ticket.asking_price DIRECTLY from the most up-to-date database state
    - This ensures that if a seller changes the price via the on-event-page UI,
      the checkout will use the NEW price immediately
    - The 7% platform fee is calculated based on the current asking_price,
      not cached or stale data
    - No race conditions: each checkout queries the database in a transaction
    """
    from users.coupons import CouponError, checkout_amounts_for_coupon, get_active_coupon
    from users.pricing import buyer_charge_from_base_amount

    if negotiated_offer is not None:
        base = decimal_money(negotiated_offer.amount)
    else:
        unit = decimal_money(ticket.asking_price)  # ← Always fresh from DB
        base = (unit * Decimal(max(1, int(order_quantity or 1)))).quantize(Decimal('0.01'))
    code = (coupon_code or '').strip()
    if not code:
        ticket_price, platform_fee, total = buyer_charge_from_base_amount(base)
        return {
            'ticket_price': ticket_price,
            'platform_fee': platform_fee,
            'total_to_pay': total,
        }
    try:
        coupon = get_active_coupon(code)
    except CouponError:
        raise
    amounts = checkout_amounts_for_coupon(coupon, base)
    return {
        'ticket_price': amounts['base'],
        'platform_fee': amounts['buyer_fee'],
        'total_to_pay': amounts['total'],
    }


def _checkout_expected_total(*, ticket, order_quantity, negotiated_offer=None, coupon_code: str = ''):
    """Server-authoritative checkout total, including optional coupon."""
    return _checkout_expected_breakdown(
        ticket=ticket,
        order_quantity=order_quantity,
        negotiated_offer=negotiated_offer,
        coupon_code=coupon_code,
    )['total_to_pay']


def _checkout_amount_mismatch_response(sent_total, breakdown):
    return Response(
        {
            'error': (
                f'Invalid total amount. Expected {breakdown["total_to_pay"]}, got {sent_total}'
            ),
            'ticket_price': str(breakdown['ticket_price']),
            'platform_fee': str(breakdown['platform_fee']),
            'total_to_pay': str(breakdown['total_to_pay']),
        },
        status=status.HTTP_400_BAD_REQUEST,
    )


def _listing_group_id_for_offer(negotiated_offer) -> str | None:
    """Resolve listing_group_id from an accepted offer when the client omits it."""
    if negotiated_offer is None:
        return None
    ticket = getattr(negotiated_offer, 'ticket', None)
    if ticket is None:
        return None
    gid = getattr(ticket, 'listing_group_id', None)
    if gid is None:
        return None
    gid_s = str(gid).strip()
    return gid_s or None


def _reservation_email_for_lock(*, user=None, guest_email: str = '', cart_token: str = '') -> str | None:
    """Persist cart-token identity even for logged-in buyers so tab-close sendBeacon can unlock."""
    if user is not None and getattr(user, 'is_authenticated', False):
        return cart_token_email(cart_token) or None
    return stored_anonymous_reservation_email(guest_email=guest_email, cart_token=cart_token) or None


def _reserve_listing_group_quantity(*, listing_group_id, quantity, user=None, guest_email: str = '', cart_token: str = ''):
    """
    Lock `quantity` seats in a listing group for the stage-1 (2-minute) cart window.
    Prefers seats already reserved by this buyer, then active seats.
    Returns (reserved_tickets, expires_at).
    """
    guest_email = (guest_email or '').strip().lower()
    stored_email = _reservation_email_for_lock(
        user=user, guest_email=guest_email, cart_token=cart_token
    )
    needed = max(1, int(quantity or 1))
    now = timezone.now()
    expires_at = cart_hold_expires_at(now)

    group_rows = list(
        Ticket.objects.select_for_update()
        .filter(listing_group_id=listing_group_id)
        .order_by('id')
    )
    if not group_rows:
        raise ValueError('group_not_found')

    for t in group_rows:
        _sync_expired_cart_reservation(t)

    def _belongs_to_buyer(t) -> bool:
        if t.status != 'reserved':
            return False
        if user is not None and getattr(user, 'is_authenticated', False):
            if t.reserved_by_id == user.id:
                return True
            return anonymous_reservation_matches(
                t.reservation_email,
                guest_email=guest_email,
                cart_token=cart_token,
            )
        return anonymous_reservation_matches(
            t.reservation_email,
            guest_email=guest_email,
            cart_token=cart_token,
        )

    already = [t for t in group_rows if _belongs_to_buyer(t)]
    # Refresh TTL on seats already held by this buyer
    for t in already:
        stamp_cart_hold(t, now=now)
        if user is not None and getattr(user, 'is_authenticated', False):
            t.reserved_by = user
        else:
            t.reserved_by = None
        t.reservation_email = stored_email
        t.save(
            update_fields=['reserved_at', 'locked_until', 'reserved_by', 'reservation_email', 'updated_at']
        )

    still_needed = max(0, needed - len(already))
    # Sold / taken / empty rows stay in the group but must not consume the lock quota.
    active_rows = [t for t in group_rows if ticket_has_lockable_inventory(t)]
    remaining = len(already) + len(active_rows)
    if remaining < needed:
        foreign_holds = [
            t
            for t in group_rows
            if t.status == 'reserved' and not _belongs_to_buyer(t)
        ]
        if foreign_holds:
            raise ValueError('held_by_other')
        raise ValueError('insufficient_inventory')

    newly = []
    for t in active_rows[:still_needed]:
        t.status = 'reserved'
        stamp_cart_hold(t, now=now)
        if user is not None and getattr(user, 'is_authenticated', False):
            t.reserved_by = user
        else:
            t.reserved_by = None
        t.reservation_email = stored_email
        t.save(
            update_fields=[
                'status',
                'reserved_at',
                'locked_until',
                'reserved_by',
                'reservation_email',
                'updated_at',
            ]
        )
        newly.append(t)

    return already + newly, expires_at


def _maybe_claim_coupon_on_order(order, *, coupon_code, user=None, guest_email='', ticket=None, order_quantity=1, negotiated_offer=None):
    code = (coupon_code or '').strip()
    if not code:
        return None
    from users.coupons import CouponError, claim_coupon_for_order

    if negotiated_offer is not None:
        base = decimal_money(negotiated_offer.amount)
    else:
        unit = decimal_money(ticket.asking_price)
        base = (unit * Decimal(max(1, int(order_quantity or 1)))).quantize(Decimal('0.01'))
    try:
        return claim_coupon_for_order(
            order=order,
            coupon_code=code,
            user=user,
            guest_email=guest_email or '',
            base_amount=base,
        )
    except CouponError as exc:
        raise ValueError(f'coupon:{exc.code}:{exc.message}') from exc


def _mask_email_for_log(email):
    """a***@example.com — keeps logs useful without storing the full address."""
    local, sep, domain = str(email or '').partition('@')
    if not sep:
        return '<redacted>'
    return f'{local[:1]}***@{domain}'


def _apply_order_pricing_fields(order, negotiated_offer, ticket, order_quantity, *, preserve_existing=False):
    """Persist breakdown after order row exists (create_order / guest_checkout).

    ``preserve_existing`` (used at finalize): when the order already carries the pricing
    fixed at creation, keep it (the live ticket price may have changed since the buyer was
    quoted) and only refresh payout eligibility.
    """
    from users.currency import iso4217_for_ticket_listing

    if (
        preserve_existing
        and order.final_negotiated_price is not None
        and order.net_seller_revenue is not None
    ):
        ped = compute_payout_eligible_date(ticket)
        order.payout_eligible_date = ped
        order.payout_status = 'locked'
        if ped is not None and timezone.now() > ped:
            order.payout_status = 'eligible'
        order.save(update_fields=['payout_eligible_date', 'payout_status', 'updated_at'])
        return

    breakdown = compute_order_price_breakdown(
        order.total_amount,
        negotiated_offer,
        ticket,
        order_quantity,
    )
    order.final_negotiated_price = breakdown['final_negotiated_price']
    order.buyer_service_fee = breakdown['buyer_service_fee']
    order.seller_service_fee = breakdown['seller_service_fee']
    order.total_paid_by_buyer = breakdown['total_paid_by_buyer']
    order.net_seller_revenue = breakdown['net_seller_revenue']
    order.related_offer = negotiated_offer if negotiated_offer else None
    order.currency = iso4217_for_ticket_listing(ticket)
    if negotiated_offer and getattr(negotiated_offer, 'currency', None):
        order.currency = negotiated_offer.currency
    ped = compute_payout_eligible_date(ticket)
    order.payout_eligible_date = ped
    order.payout_status = 'locked'
    if ped is not None and timezone.now() > ped:
        order.payout_status = 'eligible'
    order.save(
        update_fields=[
            'final_negotiated_price',
            'buyer_service_fee',
            'seller_service_fee',
            'total_paid_by_buyer',
            'net_seller_revenue',
            'related_offer',
            'currency',
            'payout_eligible_date',
            'payout_status',
            'updated_at',
        ]
    )


def _log_cloudinary_or_storage_error(exc: BaseException, context: str) -> str:
    """Log full exception for ops; return a short message for API (no secrets)."""
    logger.exception('Ticket/media upload failed [%s]: %s', context, exc.__class__.__name__)
    if settings.DEBUG:
        # Provider bodies can contain URLs, public ids, or request metadata. Keep them out of prod logs.
        for attr in ('http_body', 'message', 'args'):
            raw = getattr(exc, attr, None)
            if raw and isinstance(raw, str) and len(raw) < 2000:
                logger.debug('Cloudinary debug detail [%s] %s=%r', context, attr, raw)
    return 'upload_storage_failed'


def _rollback_tickets(created):
    for t in created:
        try:
            t.delete()
        except Exception:
            logger.warning('Rollback: could not delete ticket pk=%s', getattr(t, 'pk', None), exc_info=True)


def _ticket_pdf_persisted(ticket) -> bool:
    """
    Ticket row must reference a PDF that storage can see.
    Prevents 'ghost' listings when multipart was wrong or upload silently failed.

    Cloudinary RawMediaCloudinaryStorage.exists() uses HTTP HEAD on the delivery URL; many
    raw PDF URLs return 403/405 to HEAD while GET (and Django FieldFile.open) still works.
    Treat failed exists + readable %PDF magic as persisted.
    """
    try:
        ticket.refresh_from_db()
        pf = getattr(ticket, 'pdf_file', None)
        if pf is None:
            return False
        name = (getattr(pf, 'name', None) or '').strip()
        if not name:
            return False
        storage = getattr(pf, 'storage', None)
        use_cloudinary = getattr(settings, 'USE_CLOUDINARY', False)

        if storage is not None and hasattr(storage, 'exists'):
            exists_ok = False
            exists_failed = False
            try:
                exists_ok = bool(storage.exists(name))
            except Exception:
                exists_failed = True
                logger.warning('storage.exists failed ticket pk=%s', ticket.pk, exc_info=True)

            if exists_ok:
                return True

            if use_cloudinary or exists_failed:
                try:
                    pf.open('rb')
                    try:
                        magic = pf.read(12)
                    finally:
                        pf.close()
                    if _ticket_attachment_magic_bytes_ok(magic):
                        return True
                except Exception:
                    logger.warning('pdf persistence verify read failed pk=%s', ticket.pk, exc_info=True)

                if use_cloudinary:
                    try:
                        import cloudinary.api

                        public_id = name.replace('\\', '/')
                        cloudinary.api.resource(
                            public_id,
                            resource_type='raw',
                            type='authenticated',
                        )
                        return True
                    except Exception:
                        logger.warning('cloudinary.api.resource failed pk=%s', ticket.pk, exc_info=True)
                return False
            return False
        return True
    except Exception:
        logger.warning('_ticket_pdf_persisted failed pk=%s', getattr(ticket, 'pk', None), exc_info=True)
        return False
from .serializers import (
    UserRegistrationSerializer, 
    UserSerializer,
    CustomTokenObtainPairSerializer,
    mask_payout_details,
    OrderSerializer,
    GuestCheckoutSerializer,
    TicketSerializer,
    TicketListSerializer,
    ProfileOrderSerializer,
    ProfileListingSerializer,
    BuyerRefundOrderSerializer,
    UpgradeToSellerSerializer,
    EventSerializer,
    EventListSerializer,
    ArtistListSerializer,
    ArtistDetailSerializer,
    TicketAlertSerializer,
    TicketAlertSubscribeSerializer,
    OfferSerializer,
    ContactMessageSerializer,
    EventRequestSerializer,
    build_profile_orders_serialization_context,
    build_listing_primary_order_map,
    user_can_access_ticket_pdf,
)
from .notifications import notify_payout_details_changed
from .guest_order_tokens import build_guest_order_token, verify_guest_order_token
from .ticket_download_tokens import (
    build_order_download_token,
    verify_order_download_token,
    verify_ticket_download_token,
)
from .models import (
    AnalyticsEvent,
    Artist,
    ContactMessage,
    Event,
    EventRequest,
    Offer,
    Order,
    Ticket,
    TicketAlert,
    VenueSection,
)
from .admin_ticket_seating import (
    apply_admin_seating_to_ticket_or_group,
    extract_ticket_pdf_text,
    optional_seating_from_request,
    request_flag,
    ticket_file_kind,
)
from .schema_compat import event_queryset_defer_rollout_columns, ticket_queryset_defer_event_rollout_columns
from .shabbat import shabbat_forbidden_response
from .pricing import (
    buyer_charge_from_base_amount,
    compute_order_price_breakdown,
    compute_payout_eligible_date,
    decimal_money,
    expected_buy_now_total,
    expected_negotiated_total_from_offer_base,
    list_price_checkout_amounts,
    payment_amounts_match,
)
from django.utils import timezone
from datetime import timedelta
from users.ticket_status import (
    CART_HOLD_MINUTES,
    PAYMENT_HOLD_MINUTES,
    HE_TICKET_TAKEN,
    HE_PRICE_EDIT_LOCKED,
    TICKET_STATUS_TAKEN,
    assert_ticket_not_taken,
    cart_hold_expires_at,
    cart_locked_until,
    clear_cart_hold_fields,
    expired_cart_reservation_q,
    extend_payment_hold_for_ticket_ids,
    listing_group_id_value,
    listing_lock_is_live,
    marketplace_listing_status_q,
    payment_hold_expires_at,
    stamp_cart_hold,
    stamp_payment_hold,
    ticket_has_lockable_inventory,
    ticket_is_cart_locked,
)
from django.conf import settings
import os

User = get_user_model()


def _user_payload_for_auth_response(request, user):
    """
    Serialize user for login/register/verify responses. Image/storage errors must not 500 the auth flow.
    """
    if user is None:
        return None
    try:
        return UserSerializer(user, context={'request': request}).data
    except Exception:
        logger.exception('UserSerializer failed in auth response for user pk=%s', user.pk)
        return {
            'id': user.id,
            'username': user.username,
            'email': user.email,
            'role': user.role,
            'phone_number': user.phone_number or '',
            'payout_details': mask_payout_details(user.payout_details),
            'accepted_escrow_terms': user.accepted_escrow_terms,
            'agreed_to_marketing': getattr(user, 'agreed_to_marketing', False),
            'profile_image': None,
            'is_verified_seller': user.is_verified_seller,
            'is_email_verified': user.is_email_verified,
            'is_superuser': user.is_superuser,
            'is_staff': user.is_staff,
            'date_joined': user.date_joined.isoformat() if user.date_joined else None,
        }


def _user_from_access_token_str(access_token_str):
    """Map JWT access string to User (matches the account that just authenticated)."""
    if not access_token_str:
        return None
    from rest_framework_simplejwt.settings import api_settings as jwt_api_settings
    from rest_framework_simplejwt.state import token_backend

    try:
        payload = token_backend.decode(str(access_token_str), verify=True)
        uid = payload.get(jwt_api_settings.USER_ID_CLAIM)
        if uid is None:
            return None
        return User.objects.get(**{jwt_api_settings.USER_ID_FIELD: uid})
    except Exception:
        logger.exception('Could not resolve User from access token for login response')
        return None


def ensure_order_payment_deadline(order):
    """
    Return the order's payment deadline, setting it ONCE if missing.

    Missing means a legacy pending order created before the deadline column existed:
    it gets ``created_at + PAYMENT_HOLD_MINUTES`` (never ``now + hold``), so reopening
    checkout can never extend the window. An existing deadline is never modified.
    """
    if order.payment_deadline is None:
        order.payment_deadline = order.created_at + timedelta(minutes=PAYMENT_HOLD_MINUTES)
        Order.objects.filter(pk=order.pk, payment_deadline__isnull=True).update(
            payment_deadline=order.payment_deadline
        )
        order.refresh_from_db(fields=['payment_deadline'])
    return order.payment_deadline


def payment_deadline_payload(order) -> dict:
    """Server clock + deadline for the client countdown (ISO 8601, UTC offset aware)."""
    deadline = getattr(order, 'payment_deadline', None)
    return {
        'payment_deadline': deadline.isoformat() if deadline else None,
        'server_now': timezone.now().isoformat(),
    }


def _order_pending_checkout_response(order, request, extend_hold=True):
    """JSON for create_order / guest_checkout: include one-time payment_confirm_token while pending.

    ``extend_hold=False`` (duplicate submit, caller rolls back) reports the unchanged deadline
    instead of a hold extension that will not persist.
    """
    from users.order_cleanup import ticket_ids_for_pending_order

    deadline = ensure_order_payment_deadline(order)
    if extend_hold:
        lock_until = extend_payment_hold_for_ticket_ids(
            ticket_ids_for_pending_order(order),
            until=deadline,
        )
    else:
        lock_until = deadline
    data = OrderSerializer(order, context={'request': request}).data
    data.update(payment_deadline_payload(order))
    tok = (getattr(order, 'payment_confirm_token', None) or '').strip()
    if order.status == 'pending_payment' and tok:
        data['payment_confirm_token'] = tok
    # Same checkout response only. Guests poll status and download with this, not with email.
    data['order_access_token'] = build_order_download_token(order.id)
    guest_email = (getattr(order, 'guest_email', None) or '').strip()
    if not order.user_id and guest_email:
        data['guest_order_token'] = build_guest_order_token(order.id, guest_email)
    if lock_until is not None:
        data['lock_expires_at'] = lock_until.isoformat()
    return Response(data, status=status.HTTP_201_CREATED)


# Stage-1 cart hold (Buy Now / details form). Stage-2 PayMe hold is PAYMENT_HOLD_MINUTES.
RESERVATION_TIMEOUT_MINUTES = CART_HOLD_MINUTES
HE_TICKET_HELD_BY_OTHER = 'הכרטיס כבר נתפס על ידי משתמש אחר. ניתן לנסות שוב בעוד כמה דקות.'
HE_TICKET_NOT_AVAILABLE = 'הכרטיס אינו זמין יותר. אנא בחרו כרטיס אחר.'
HE_RESERVATION_RELEASE_FORBIDDEN = 'אין הרשאה לשחרר את השמירה על הכרטיס.'
HE_OFFER_NOT_PENDING = 'ההצעה כבר אינה זמינה. ייתכן שהיא טופלה על ידי משתמש אחר.'
HE_OFFER_EXPIRED = 'פג תוקף ההצעה.'
HE_OFFER_NOT_ENOUGH_TICKETS = 'אין מספיק כרטיסים זמינים עבור ההצעה הזו.'
HE_OFFER_ALREADY_CONSUMED = 'Offer already consumed'
HE_TICKET_ALREADY_SOLD = 'The ticket is already sold.'
# Re-export for tests / API clients that import from views
__all_ticket_status_exports = (HE_TICKET_TAKEN, TICKET_STATUS_TAKEN)


def _find_existing_pending_checkout(*, ticket_ids, quantity, user=None, guest_email: str = ''):
    """Idempotency guard for checkout double-clicks before payment confirmation."""
    now = timezone.now()
    cutoff = now - timedelta(minutes=PAYMENT_HOLD_MINUTES)
    # Re-use only while the server deadline is still open (legacy rows: created_at window).
    qs = Order.objects.select_for_update().filter(
        Q(payment_deadline__gt=now) | Q(payment_deadline__isnull=True, created_at__gte=cutoff),
        status='pending_payment',
        quantity=quantity,
    )
    if user is not None and getattr(user, 'is_authenticated', False):
        qs = qs.filter(user=user)
    else:
        ge = (guest_email or '').strip()
        if not ge:
            return None
        qs = qs.filter(guest_email__iexact=ge)

    normalized_ids = []
    for tid in ticket_ids or []:
        try:
            normalized_ids.append(int(tid))
        except (TypeError, ValueError):
            continue
    if not normalized_ids:
        return None

    for order in qs.order_by('-created_at'):
        if all(order.covers_ticket(tid) for tid in normalized_ids):
            return order
    return None


HE_GUEST_PENDING_ORDER_EXISTS = (
    'יש כבר הזמנה ממתינה למייל הזה — בדקו את המייל או נסו שוב בעוד כמה דקות'
)


def _guest_proves_pending_order_ownership(request, order) -> bool:
    """True only if the request carries a valid guest_order_token / payment_confirm_token for ``order``."""
    data = getattr(request, 'data', None) or {}
    guest_tok = str(data.get('guest_order_token') or '').strip()
    if guest_tok and verify_guest_order_token(guest_tok, order.id, getattr(order, 'guest_email', '') or ''):
        return True
    confirm_tok = str(data.get('payment_confirm_token') or '').strip()
    order_tok = (getattr(order, 'payment_confirm_token', None) or '').strip()
    return bool(confirm_tok and order_tok and secrets.compare_digest(confirm_tok, order_tok))


def _reject_pending_offers_for_ticket_ids(ticket_ids):
    """When inventory is sold, invalidate competing pending/accepted offers on those rows."""
    if not ticket_ids:
        return 0
    return Offer.objects.filter(
        ticket_id__in=list(ticket_ids),
        status__in=['pending', 'accepted'],
    ).update(status='rejected')


def _finalize_offers_after_sale(*, ticket_ids, winning_offer=None):
    """
    After a successful payment: mark the winning accepted offer completed and
    invalidate every other pending/accepted offer on the sold inventory
    (including other seats in the same listing group).
    """
    ids = []
    for tid in ticket_ids or []:
        try:
            ids.append(int(tid))
        except (TypeError, ValueError):
            continue
    ids = sorted(set(ids))
    if not ids and winning_offer is None:
        return 0

    # Expand to full listing groups so a full-price buyer invalidates accepted
    # negotiation offers on sibling seats in the same listing.
    if ids:
        group_rows = (
            Ticket.objects.filter(pk__in=ids)
            .exclude(listing_group_id__isnull=True)
            .exclude(listing_group_id='')
            .values_list('listing_group_id', 'seller_id')
        )
        expanded = set(ids)
        for listing_group_id, seller_id in group_rows:
            expanded.update(
                Ticket.objects.filter(
                    listing_group_id=listing_group_id,
                    seller_id=seller_id,
                ).values_list('id', flat=True)
            )
        ids = sorted(expanded)

    updated = 0
    win_pk = getattr(winning_offer, 'pk', None) or getattr(winning_offer, 'id', None)
    if win_pk is not None:
        updated += Offer.objects.filter(
            pk=win_pk,
            status__in=['accepted', 'pending'],
        ).update(status='completed')
        if ids:
            updated += Offer.objects.filter(
                ticket_id__in=ids,
                status__in=['pending', 'accepted'],
            ).exclude(pk=win_pk).update(status='rejected')
        return updated

    if ids:
        updated += Offer.objects.filter(
            ticket_id__in=ids,
            status__in=['pending', 'accepted'],
        ).update(status='rejected')
    return updated


def _accepted_offer_hold_protects_ticket(ticket) -> bool:
    """
    Accepted offers are price agreements only — they do not exclusively lock inventory.

    Inventory is reserved solely by the two-stage cart / Proceed-to-Payment hold, which the
    standard abandoned-cart sweeper must be allowed to release. Always return False.
    """
    return False


def _ticket_pks_protected_by_accepted_offer_holds():
    """No longer used for exclusive holds; kept for call-site compatibility."""
    return []


def _sync_expired_cart_reservation(ticket):
    """
    If reservation TTL passed, release the row so checkout can proceed fairly.
    Mutates and saves ticket when expired.
    """
    if ticket.status != 'reserved':
        return
    if _accepted_offer_hold_protects_ticket(ticket):
        return
    if ticket_is_cart_locked(ticket):
        return
    ticket.status = 'active'
    clear_cart_hold_fields(ticket)
    ticket.save(
        update_fields=['status', 'reserved_at', 'locked_until', 'reserved_by', 'reservation_email', 'updated_at']
    )


def _reservation_blocks_seller_accept_offer(ticket, offer) -> bool:
    """
    True if an active cart reservation should block the seller from accepting this offer.
    Never block when the holder is the same human as offer.buyer (by user pk or guest email).
    """
    if ticket.status != 'reserved':
        return False
    if not ticket_is_cart_locked(ticket):
        return False
    rb = ticket.reserved_by_id
    ob = offer.buyer_id
    if rb is not None and ob is not None:
        try:
            return int(rb) != int(ob)
        except (TypeError, ValueError):
            return True
    guest_email = (ticket.reservation_email or '').strip().lower()
    if rb is None and guest_email:
        buyer_email = ''
        if getattr(offer, 'buyer_id', None):
            try:
                buyer_email = (getattr(offer.buyer, 'email', None) or '').strip().lower()
            except Exception:
                buyer_email = ''
        if buyer_email and buyer_email == guest_email:
            return False
        if buyer_email and buyer_email != guest_email:
            return True
    return False


def _group_reservation_blocks_seller_accept_offer(anchor_ticket, offer) -> bool:
    """True if any row in the listing group has a conflicting active reservation vs offer.buyer."""
    if not anchor_ticket.listing_group_id:
        return _reservation_blocks_seller_accept_offer(anchor_ticket, offer)
    for t in Ticket.objects.filter(
        listing_group_id=anchor_ticket.listing_group_id,
        seller_id=anchor_ticket.seller_id,
    ):
        if _reservation_blocks_seller_accept_offer(t, offer):
            return True
    return False


def _group_available_units_for_offer_accept(anchor_ticket, offer) -> int:
    """
    For grouped listings: sum seats the offer buyer can still count toward this offer
    (active rows + rows reserved by the same buyer).
    """
    if not anchor_ticket.listing_group_id:
        return int(anchor_ticket.available_quantity or 0)
    ob = offer.buyer_id
    buyer_email = ''
    if getattr(offer, 'buyer', None):
        buyer_email = (getattr(offer.buyer, 'email', None) or '').strip().lower()
    total = 0
    for t in Ticket.objects.filter(
        listing_group_id=anchor_ticket.listing_group_id,
        seller_id=anchor_ticket.seller_id,
    ).exclude(status__in=('sold', 'rejected', 'pending_payout', 'paid_out')):
        if t.status == 'active':
            total += int(t.available_quantity or 0)
        elif t.status == 'reserved':
            same = False
            if t.reserved_by_id and ob is not None:
                try:
                    same = int(t.reserved_by_id) == int(ob)
                except (TypeError, ValueError):
                    same = False
            if (
                not same
                and not t.reserved_by_id
                and (t.reservation_email or '').strip()
            ):
                ge = (t.reservation_email or '').strip().lower()
                same = bool(buyer_email and ge and buyer_email == ge)
            if same:
                total += int(t.available_quantity or 0)
    return total


class PdfFetchError(Exception):
    """All strategies to load PDF bytes from Cloudinary failed; carries per-strategy errors for diagnostics."""

    def __init__(self, errors):
        self.errors = errors


def _download_ticket_pdf_bytes(ticket):
    """Load ticket file bytes via authenticated Cloudinary fetch or local disk."""
    from users.secure_ticket_storage import CloudinarySecureFetchError, fetch_ticket_file_field_bytes

    try:
        return fetch_ticket_file_field_bytes(ticket.pdf_file, validate_magic=True)
    except CloudinarySecureFetchError as exc:
        raise PdfFetchError(exc.errors or [('secure_fetch', str(exc))]) from exc


def _plain_download_error(message: str, status_code: int) -> HttpResponse:
    """Never return a DRF Response here — browsers would render the Browsable API HTML."""
    return HttpResponse(
        message,
        status=status_code,
        content_type='text/plain; charset=utf-8',
    )


def _ticket_file_download_response(content: bytes, ticket) -> HttpResponse:
    """Raw file download for receipt-email / dashboard links (not JSON, not DRF HTML)."""
    sample = bytes(content or b'')[:12]
    if sample.startswith(b'%PDF'):
        content_type = 'application/pdf'
        ext = '.pdf'
    elif sample.startswith(b'\xff\xd8\xff'):
        content_type = 'image/jpeg'
        ext = '.jpg'
    elif len(sample) >= 8 and sample.startswith(b'\x89PNG\r\n\x1a\n'):
        content_type = 'image/png'
        ext = '.png'
    else:
        import mimetypes
        import os

        stored_name = getattr(getattr(ticket, 'pdf_file', None), 'name', '') or ''
        guessed, _ = mimetypes.guess_type(stored_name)
        content_type = guessed or 'application/octet-stream'
        ext = os.path.splitext(stored_name)[1] or '.bin'
    filename = f'ticket_{ticket.pk}{ext}'
    response = HttpResponse(bytes(content or b''), content_type=content_type)
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    response['X-Content-Type-Options'] = 'nosniff'
    response['Content-Length'] = str(len(bytes(content or b'')))
    return response


def _download_ticket_receipt_bytes(ticket):
    """Load receipt file bytes via authenticated Cloudinary fetch or local disk."""
    from users.secure_ticket_storage import CloudinarySecureFetchError, fetch_ticket_file_field_bytes

    try:
        return fetch_ticket_file_field_bytes(ticket.receipt_file, validate_magic=False)
    except CloudinarySecureFetchError as exc:
        raise PdfFetchError(exc.errors or [('secure_fetch', str(exc))]) from exc


def _pdf_magic_bytes_ok(uploaded_file) -> bool:
    """True if file starts with %PDF (PDF signature)."""
    uploaded_file.seek(0)
    head = uploaded_file.read(8)
    uploaded_file.seek(0)
    return bool(head.startswith(b'%PDF'))


def _ticket_attachment_magic_bytes_ok(head: bytes) -> bool:
    from users.secure_ticket_storage import ticket_attachment_magic_bytes_ok

    return ticket_attachment_magic_bytes_ok(head)


def _upload_is_ticket_attachment(uploaded_file, relax: bool) -> bool:
    """
    Allow real PDFs plus JPEG/PNG images (e.g. QR screenshots). Validates magic bytes.
    Strict: block obvious junk MIME families; require type aligned with magic when possible.
    """
    ct = (getattr(uploaded_file, 'content_type', '') or '').strip().lower()
    if ct and not relax:
        blocked_prefixes = ('text/', 'video/', 'audio/', 'multipart/')
        if any(ct.startswith(p) for p in blocked_prefixes):
            return False
    uploaded_file.seek(0)
    head = uploaded_file.read(12)
    uploaded_file.seek(0)
    if not _ticket_attachment_magic_bytes_ok(head):
        return False
    is_pdf = head.startswith(b'%PDF')
    is_jpeg = head.startswith(b'\xff\xd8\xff')
    is_png = len(head) >= 8 and head.startswith(b'\x89PNG\r\n\x1a\n')
    if relax:
        return is_pdf or is_jpeg or is_png
    if is_pdf:
        return ct in (
            'application/pdf',
            'application/x-pdf',
            '',
            'application/octet-stream',
            'binary/octet-stream',
            'application/x-download',
        )
    if is_jpeg:
        return ct in ('image/jpeg', 'image/jpg', '', 'application/octet-stream', 'binary/octet-stream')
    if is_png:
        return ct in ('image/png', '', 'application/octet-stream', 'binary/octet-stream')
    return False


def _upload_mime_allowed(uploaded_file, relax: bool) -> bool:
    """Backward-compatible name: ticket uploads may be PDF or image."""
    return _upload_is_ticket_attachment(uploaded_file, relax)


def _uploaded_file_head_is_pdf(uploaded_file) -> bool:
    uploaded_file.seek(0)
    head = uploaded_file.read(5)
    uploaded_file.seek(0)
    return head.startswith(b'%PDF')


def _pdf_reader_for_upload(uploaded_file, relax: bool) -> PdfReader:
    """Page count / split; relaxed mode uses non-strict parser and empty-password decrypt if encrypted."""
    uploaded_file.seek(0)
    reader = PdfReader(uploaded_file, strict=not relax)
    if relax and getattr(reader, 'is_encrypted', False):
        try:
            reader.decrypt('')
        except Exception:
            pass
    return reader


def _is_event_past(ticket):
    """Return True if the ticket's event has already passed."""
    event_date = None
    if ticket.event:
        event_date = ticket.event.date
    elif ticket.event_date:
        event_date = ticket.event_date
    if event_date is None:
        return False  # Legacy ticket without event - allow
    # Naive legacy rows vs aware timezone.now() raises TypeError → 500; normalize for comparison.
    if timezone.is_naive(event_date):
        event_date = timezone.make_aware(
            event_date, timezone.get_default_timezone()
        )
    return event_date < timezone.now()


def release_abandoned_carts():
    """
    Self-healing: Release expired ticket reservations and cancel stale pending orders.
    Call lazily at the top of Event/Ticket list endpoints so inventory cleans itself.

    Accepted-offer checkout is a price agreement only (24h window to start payment).
    Inventory is locked by the two-stage cart hold (2 minutes on Buy Now, then 10
    minutes after the Order is created) when a buyer clicks Proceed to Payment —
    not by offer accept.

    Pending PayMe checkouts are cancelled once their server ``payment_deadline`` passes
    (legacy rows without one: 60 minute grace). An order with a payme_transaction_id is
    only cancelled after an exact-match PayMe lookup confirms the sale is unpaid; a
    lookup error leaves it pending for a later run. Ticket locks equal the deadline.
    """
    from users.order_cleanup import (
        DEFAULT_PENDING_PAYMENT_GRACE_MINUTES,
        cancel_abandoned_pending_payment_orders,
    )

    now = timezone.now()
    released = 0
    protected_pks = set(_ticket_pks_protected_by_accepted_offer_holds() or [])

    # 1. Expired ticket reservations -> back to active (row-locked)
    expired_ids = list(
        Ticket.objects.filter(expired_cart_reservation_q(now))
        .exclude(pk__in=protected_pks)
        .order_by('id')
        .values_list('id', flat=True)[:500]
    )
    for tid in expired_ids:
        with transaction.atomic():
            ticket = Ticket.objects.select_for_update().filter(pk=tid, status='reserved').first()
            if not ticket:
                continue
            if ticket.pk in protected_pks:
                continue
            if ticket_is_cart_locked(ticket, now=now):
                continue
            ticket.status = 'active'
            clear_cart_hold_fields(ticket)
            ticket.save(
                update_fields=[
                    'status',
                    'reserved_at',
                    'locked_until',
                    'reserved_by',
                    'reservation_email',
                    'updated_at',
                ]
            )
            released += 1

    # 2. Legacy status='pending' orders older than the short cart timeout
    cutoff = now - timedelta(minutes=RESERVATION_TIMEOUT_MINUTES)
    stale_order_ids = list(
        Order.objects.filter(status='pending', created_at__lt=cutoff)
        .order_by('id')
        .values_list('id', flat=True)[:200]
    )
    for oid in stale_order_ids:
        with transaction.atomic():
            order = Order.objects.select_for_update().filter(pk=oid, status='pending').first()
            if not order:
                continue
            ticket_ids = []
            if order.ticket_id and order.ticket_id not in protected_pks:
                ticket_ids.append(order.ticket_id)
            for tid in order.ticket_ids or []:
                try:
                    tid_i = int(tid)
                except (TypeError, ValueError):
                    continue
                if tid_i not in protected_pks:
                    ticket_ids.append(tid_i)
            for ticket in Ticket.objects.select_for_update().filter(pk__in=sorted(set(ticket_ids))):
                if ticket.status != 'reserved':
                    continue
                ticket.status = 'active'
                clear_cart_hold_fields(ticket)
                ticket.save(
                    update_fields=[
                        'status',
                        'reserved_at',
                        'locked_until',
                        'reserved_by',
                        'reservation_email',
                        'updated_at',
                    ]
                )
            order.status = 'cancelled'
            order.save(update_fields=['status', 'updated_at'])
            released += 1

    # 3. pending_payment past payment_deadline (sale-id rows only after PayMe confirms unpaid)
    cleanup_result = cancel_abandoned_pending_payment_orders(
        older_than_minutes=DEFAULT_PENDING_PAYMENT_GRACE_MINUTES,
    )
    released += cleanup_result.cancelled
    return released


def _restore_order_held_inventory(order):
    """Restore single-row partial quantity held on pending_payment orders."""
    hid = getattr(order, 'held_ticket_id', None) or getattr(order, 'held_ticket', None)
    hq = getattr(order, 'held_quantity', None) or 0
    if hid and hq:
        pk = hid if isinstance(hid, int) else hid.pk
        with transaction.atomic():
            t = Ticket.objects.select_for_update().filter(pk=pk).first()
            if t:
                # Atomic increment: never overwrite a concurrent quantity change.
                Ticket.objects.filter(pk=pk).update(
                    available_quantity=F('available_quantity') + int(hq),
                    updated_at=timezone.now(),
                )
                t.refresh_from_db(fields=['available_quantity', 'status'])
                if t.status == 'reserved' and (t.available_quantity or 0) > 0:
                    t.status = 'active'
                clear_cart_hold_fields(t)
                t.save(
                    update_fields=[
                        'status',
                        'reserved_at',
                        'locked_until',
                        'reserved_by',
                        'reservation_email',
                        'updated_at',
                    ]
                )


def _release_pending_payment_group_reservations(ticket_ids, order=None):
    """
    Release cart reservations for a pending_payment group order. When `order` is given, skip rows
    whose live (unexpired) hold now belongs to a different buyer.
    """
    now = timezone.now()
    order_user_id = getattr(order, 'user_id', None)
    order_email = (getattr(order, 'guest_email', None) or '').strip().lower()
    if not order_email and order is not None and getattr(order, 'user', None):
        order_email = (getattr(order.user, 'email', '') or '').strip().lower()
    with transaction.atomic():
        for ticket in Ticket.objects.select_for_update().filter(pk__in=list(ticket_ids or []), status='reserved'):
            if order is not None and ticket.locked_until and ticket.locked_until > now:
                holder_email = (ticket.reservation_email or '').strip().lower()
                if ticket.reserved_by_id or holder_email:
                    same_user = bool(ticket.reserved_by_id) and ticket.reserved_by_id == order_user_id
                    same_email = bool(holder_email) and holder_email == order_email
                    if not (same_user or same_email):
                        continue
            ticket.status = 'active'
            clear_cart_hold_fields(ticket)
            ticket.save(
                update_fields=[
                    'status',
                    'reserved_at',
                    'locked_until',
                    'reserved_by',
                    'reservation_email',
                    'updated_at',
                ]
            )


MAX_LISTING_PRICE_INPUT = 100000
HE_PRICE_EDIT_LIVE_ORDER = 'לא ניתן לשנות מחיר בזמן שכרטיס בתהליך רכישה'
HE_OFFER_LOGIN_REQUIRED = 'כדי להשתמש בהצעה מאושרת יש להתחבר לחשבון'


def _guest_offer_email_matches(negotiated_offer, guest_email: str) -> bool:
    if not negotiated_offer:
        return True
    ge = (guest_email or '').strip().lower()
    be = (negotiated_offer.buyer.email or '').strip().lower()
    return bool(be) and ge == be


def _reserve_rows_for_pending_checkout(available_tickets, user=None, guest_email: str = '', cart_token: str = ''):
    """Hold inventory: active -> reserved; existing reservation must match buyer."""
    guest_email = (guest_email or '').strip()
    stored_email = stored_anonymous_reservation_email(guest_email=guest_email, cart_token=cart_token)
    now = timezone.now()
    for t in available_tickets:
        if t.status == 'active':
            t.status = 'reserved'
            stamp_cart_hold(t, now=now)
            stamp_payment_hold(t, now=now)
            if user and getattr(user, 'is_authenticated', False):
                t.reserved_by = user
                t.reservation_email = None
            else:
                t.reserved_by = None
                t.reservation_email = stored_email or None
            t.save(
                update_fields=[
                    'status',
                    'reserved_at',
                    'locked_until',
                    'reserved_by',
                    'reservation_email',
                    'updated_at',
                ]
            )
        elif t.status == 'reserved':
            if user and getattr(user, 'is_authenticated', False):
                owned = t.reserved_by_id == user.id or anonymous_reservation_matches(
                    t.reservation_email,
                    guest_email=guest_email,
                    cart_token=cart_token,
                )
                if not owned:
                    raise PermissionDenied('Reservation does not belong to this buyer.')
                t.reserved_by = user
                t.reservation_email = None
                stamp_payment_hold(t, now=now)
                t.save(update_fields=['reserved_by', 'reservation_email', 'reserved_at', 'locked_until', 'updated_at'])
            else:
                if not anonymous_reservation_matches(
                    t.reservation_email,
                    guest_email=guest_email,
                    cart_token=cart_token,
                ):
                    raise PermissionDenied('Reservation does not belong to this guest email.')
                stamp_payment_hold(t, now=now)
                if stored_email and (t.reservation_email or '').strip().lower() != stored_email:
                    t.reservation_email = stored_email
                    t.save(update_fields=['reservation_email', 'reserved_at', 'locked_until', 'updated_at'])
                else:
                    t.save(update_fields=['reserved_at', 'locked_until', 'updated_at'])
        else:
            raise ValueError('ticket_not_available')


def _verify_reservations_fresh(reserved_before, user=None, guest_email: str = '', cart_token: str = ''):
    """Ensure checkout reservations have not expired (two-stage cart / PayMe TTL).

    Accepted-offer holds remain valid until offer.checkout_expires_at.
    """
    guest_email = (guest_email or '').strip()
    for t in reserved_before:
        t.refresh_from_db()
        if t.status != 'reserved':
            raise ValueError('ticket_state_changed')
        offer_protected = _accepted_offer_hold_protects_ticket(t)
        if not offer_protected and not ticket_is_cart_locked(t):
            raise ValueError('reservation_expired')
        if user and getattr(user, 'is_authenticated', False):
            owned = t.reserved_by_id == user.id or anonymous_reservation_matches(
                t.reservation_email,
                guest_email=guest_email,
                cart_token=cart_token,
            )
            if not owned:
                raise PermissionDenied('Reservation owner mismatch.')
        else:
            if not anonymous_reservation_matches(
                t.reservation_email,
                guest_email=guest_email,
                cart_token=cart_token,
            ):
                raise PermissionDenied('Reservation email mismatch.')


def _finalize_group_sale_ticket_rows(ticket_ids):
    from users.payments import lock_and_mark_tickets_sold

    lock_and_mark_tickets_sold(ticket_ids)


@method_decorator(csrf_exempt, name='dispatch')
class RegisterView(generics.CreateAPIView):
    """
    User registration endpoint. Returns JWT tokens immediately for instant login.
    OTP verification flow is dormant and can be re-enabled when needed.
    Cross-origin iOS/Safari: JWT in JSON body — CSRF cookie is unreliable under ITP; do not require it here.
    """
    queryset = User.objects.all()
    permission_classes = [AllowAny]
    serializer_class = UserRegistrationSerializer
    throttle_classes = [AuthRegisterScopedThrottle]

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()

        # OTP flow kept dormant for future use (send_otp_email commented to reduce noise)
        # import random
        # from django.core.cache import cache
        # from .utils.emails import send_otp_email
        # otp = str(random.randint(100000, 999999))
        # cache.set(f'otp:{user.email}', otp, timeout=600)
        # send_otp_email(user, otp)

        # Return JWT tokens as HttpOnly cookies + user in body
        token_serializer = CustomTokenObtainPairSerializer()
        token_data = token_serializer.get_token(user)
        response = Response({
            'user': _user_payload_for_auth_response(request, user),
        }, status=status.HTTP_201_CREATED)
        from .authentication import set_jwt_cookies
        set_jwt_cookies(response, token_data.access_token, token_data)
        # iOS / cross-origin: SPA must read tokens from JSON (cookies are unreliable).
        response.data['access'] = str(token_data.access_token)
        response.data['refresh'] = str(token_data)
        return response


@csrf_required
@api_view(['POST'])
@permission_classes([AllowAny])
@throttle_classes([SmsVerificationScopedThrottle])
def request_sms_verification(request):
    """
    Phone OTP is not implemented (no SMS provider is wired). Always 501 so no code is
    generated or stored; the throttle still absorbs bot traffic.
    """
    return Response(
        {'error': 'אימות בהודעת SMS אינו זמין כרגע.', 'sent': False},
        status=status.HTTP_501_NOT_IMPLEMENTED,
    )


@method_decorator(csrf_exempt, name='dispatch')
class CustomTokenObtainPairView(TokenObtainPairView):
    """
    Custom login endpoint. Sets JWT tokens as HttpOnly cookies (XSS-safe).
    JSON body also returns tokens for Bearer clients. CSRF exempt: Safari ITP drops cross-site
    csrftoken; auth is credential-based (password → JWT), not session-cookie CSRF semantics.
    """
    serializer_class = CustomTokenObtainPairSerializer
    throttle_classes = [AuthLoginScopedThrottle]

    def post(self, request, *args, **kwargs):
        from django.core.cache import cache

        raw_ident = None
        try:
            raw_ident = request.data.get(User.USERNAME_FIELD) or request.data.get('username')
        except Exception:
            raw_ident = None
        has_ident = isinstance(raw_ident, str) and bool(raw_ident.strip())
        # Per (identifier, IP) so an attacker cannot lock a victim out from other addresses;
        # the identifier-only key stays as a higher global backstop.
        login_fail_key = (
            _login_fail_key(raw_ident, AuthLoginScopedThrottle().get_ident(request)) if has_ident else None
        )
        login_global_key = _login_fail_key(raw_ident) if has_ident else None
        # The global backstop only stops addresses that are themselves guessing (a few misses
        # already), so a flood of bad passwords elsewhere never locks the real owner out.
        ip_failures = (cache.get(login_fail_key) or 0) if login_fail_key else 0
        if login_fail_key and (
            ip_failures >= LOGIN_ACCOUNT_MAX_FAILURES
            or (
                ip_failures >= LOGIN_GLOBAL_BACKSTOP_MIN_IP_FAILURES
                and (cache.get(login_global_key) or 0) >= LOGIN_ACCOUNT_GLOBAL_MAX_FAILURES
            )
        ):
            return Response(
                {'detail': 'יותר מדי ניסיונות התחברות שגויים. נסו שוב בעוד 15 דקות.'},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )
        try:
            try:
                response = super().post(request, *args, **kwargs)
            except (InvalidToken, TokenError, AuthenticationFailed):
                if login_fail_key:
                    _cache_incr_with_ttl(login_fail_key, LOGIN_ACCOUNT_LOCKOUT_SECONDS)
                    _cache_incr_with_ttl(login_global_key, LOGIN_ACCOUNT_LOCKOUT_SECONDS)
                raise
            if response.status_code == 200 and login_fail_key:
                cache.delete_many([login_fail_key, login_global_key])
            if response.status_code != 200:
                return response
            from .authentication import set_jwt_cookies

            raw_data = getattr(response, 'data', None)
            body = {}
            if isinstance(raw_data, dict):
                body = {k: raw_data[k] for k in raw_data}
            else:
                try:
                    body = dict(raw_data) if raw_data is not None else {}
                except Exception:
                    logger.exception('login: could not copy response.data')
                    body = {}

            access = body.get('access')
            refresh = body.get('refresh')
            if access and refresh:
                try:
                    set_jwt_cookies(response, str(access), str(refresh))
                except Exception:
                    logger.exception('login: set_jwt_cookies failed (JSON body tokens still returned)')
                body['access'] = str(access)
                body['refresh'] = str(refresh)

            user = _user_from_access_token_str(access)
            if user is None:
                raw = request.data.get(User.USERNAME_FIELD) or request.data.get('username')
                if raw is not None and not isinstance(raw, str):
                    raw = str(raw)
                uname = (raw or '').strip()
                if uname:
                    try:
                        user = User.objects.get(username=uname)
                    except User.DoesNotExist:
                        user = None

            payload = _user_payload_for_auth_response(request, user)
            if payload is not None:
                body['user'] = payload

            response.data = body
            return response
        except APIException:
            # Auth failures, parse errors, throttles — let DRF return proper 4xx.
            raise
        except Exception as e:
            traceback.print_exc()
            logger.exception('CookieTokenObtainPairView unhandled error: %s', e)
            detail = f'Server Crash: {str(e)}' if settings.DEBUG else 'Internal server error'
            return Response(
                {'detail': detail},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


@method_decorator(csrf_required, name='dispatch')
class CookieTokenRefreshView(TokenRefreshView):
    """
    Token refresh that reads refresh token from HttpOnly cookie.
    Sets new access (and refresh if rotated) as cookies; does not return tokens in body.
    """
    def post(self, request, *args, **kwargs):
        from .authentication import (
            REFRESH_TOKEN_COOKIE,
            set_jwt_cookies,
            clear_jwt_cookies,
        )
        # TokenRefreshSerializer expects 'refresh' in the data payload
        data = dict(request.data) if request.data else {}
        refresh_cookie = request.COOKIES.get(REFRESH_TOKEN_COOKIE)
        if refresh_cookie:
            data['refresh'] = refresh_cookie
        if not data.get('refresh'):
            return Response(
                {'detail': 'Refresh token required (cookie or body).'},
                status=status.HTTP_400_BAD_REQUEST
            )
        serializer = TokenRefreshSerializer(data=data)
        try:
            serializer.is_valid(raise_exception=True)
        except (InvalidToken, TokenError):
            response = Response({'detail': 'Token is invalid or expired.'}, status=status.HTTP_401_UNAUTHORIZED)
            clear_jwt_cookies(response)
            return response
        data = serializer.validated_data
        access = data.get('access')
        new_refresh = data.get('refresh')
        refresh_out = new_refresh or refresh_cookie
        response = Response({'detail': 'Token refreshed.'}, status=status.HTTP_200_OK)
        set_jwt_cookies(response, access, refresh_out)
        if access:
            response.data['access'] = str(access)
            if refresh_out:
                response.data['refresh'] = str(refresh_out)
        return response


@ensure_csrf_cookie
@require_GET
def csrf_token_view(request):
    """
    JSON csrfToken for X-CSRFToken on credentialed XHR (mobile Safari / ITP may omit cookie on
    cross-site requests; header + in-memory default still satisfies Django when cookie is present,
    and cart reserve no longer forces CSRF — see TicketViewSet).
    """
    return JsonResponse({'csrfToken': get_token(request)})


@csrf_required
@api_view(['POST'])
@permission_classes([AllowAny])
def logout_view(request):
    """
    Logout: blacklist the refresh token (cookie or body) and clear JWT HttpOnly cookies.
    """
    from rest_framework_simplejwt.tokens import RefreshToken
    from .authentication import REFRESH_TOKEN_COOKIE

    raw_refresh = (
        request.COOKIES.get(REFRESH_TOKEN_COOKIE)
        or (request.data.get('refresh') if hasattr(request.data, 'get') else None)
        or (request.data.get('refresh_token') if hasattr(request.data, 'get') else None)
    )
    if raw_refresh:
        try:
            RefreshToken(raw_refresh).blacklist()
        except Exception:
            pass  # invalid / expired / already blacklisted — still clear cookies
    response = Response({'detail': 'Logged out successfully.'}, status=status.HTTP_200_OK)
    from .authentication import clear_jwt_cookies
    clear_jwt_cookies(response)
    return response


@api_view(['GET', 'PATCH'])
@permission_classes([IsAuthenticated])
def user_profile(request):
    """
    GET: current user profile with orders and listings.
    PATCH: update buyer identity fields needed for PayMe (name + phone).
    Always returns minimum structure on GET: {'user': {...}, 'orders': [], 'listings': []}
    """
    if request.method == 'PATCH':
        user = request.user
        data = request.data if hasattr(request, 'data') else {}
        update_fields = []

        if 'first_name' in data:
            user.first_name = str(data.get('first_name') or '').strip()[:150]
            update_fields.append('first_name')
        if 'last_name' in data:
            user.last_name = str(data.get('last_name') or '').strip()[:150]
            update_fields.append('last_name')
        if 'phone_number' in data:
            raw_phone = str(data.get('phone_number') or '').strip()
            digits = ''.join(ch for ch in raw_phone if ch.isdigit())
            if not raw_phone or len(digits) < 9 or len(digits) > 15:
                return Response(
                    {'error': 'נא להזין מספר טלפון תקין (לפחות 9 ספרות).', 'code': 'invalid_phone'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            user.phone_number = raw_phone
            update_fields.append('phone_number')

        if not update_fields:
            return Response(
                {'error': 'No updatable fields provided (first_name, last_name, phone_number).'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user.save(update_fields=update_fields)
        return Response({'user': UserSerializer(user, context={'request': request}).data})

    try:
        user = request.user
        
        # Get user basic info
        user_serializer = UserSerializer(user)
        
        # Get user's orders (purchases) - ensure we always return a list
        try:
            po_ctx, orders_list = build_profile_orders_serialization_context(
                request,
                _purchase_orders_for_user(user).order_by('-created_at'),
            )
            orders_serializer = ProfileOrderSerializer(orders_list, many=True, context=po_ctx)
            orders_data = orders_serializer.data if orders_serializer.data else []
        except Exception as e:
            # If serialization fails, return empty list
            orders_data = []
        
        # Get user's ticket listings (only if seller) - ensure we always return a list
        listings_data = []
        if user.role == 'seller':
            try:
                listings = list(
                    Ticket.objects.filter(seller=user)
                    .order_by('-created_at')
                    .select_related('event')
                    .prefetch_related(
                        Prefetch('orders', queryset=Order.objects.only('id', 'ticket_id', 'status'))
                    )
                )
                l_ctx = {
                    'request': request,
                    'listing_primary_order_map': build_listing_primary_order_map(listings),
                }
                listings_serializer = ProfileListingSerializer(listings, many=True, context=l_ctx)
                listings_data = listings_serializer.data if listings_serializer.data else []
            except Exception as e:
                # If serialization fails, return empty list
                listings_data = []
        
        return Response({
            'user': user_serializer.data,
            'orders': orders_data if isinstance(orders_data, list) else [],
            'listings': listings_data if isinstance(listings_data, list) else [],
        })
    except Exception as e:
        # Fallback: return minimum structure even if everything fails
        return Response({
            'user': {'id': request.user.id, 'username': request.user.username, 'email': request.user.email, 'role': getattr(request.user, 'role', 'buyer')},
            'orders': [],
            'listings': [],
        }, status=status.HTTP_200_OK)


def ensure_listing_seller_role(user):
    """
    Listing is allowed without bank details. Promote buyers to seller so
    Ticket.seller and the sales dashboard work; payouts still wait for
    profile bank/Bit details collected after a sale.
    """
    if not user or not getattr(user, 'is_authenticated', False):
        return user
    if getattr(user, 'role', '') != 'seller':
        user.role = 'seller'
        user.save(update_fields=['role', 'updated_at'])
    return user


SELLER_PASSWORD_MAX_FAILURES = 5
SELLER_PASSWORD_LOCKOUT_SECONDS = 3600
LOGIN_ACCOUNT_MAX_FAILURES = 10
LOGIN_ACCOUNT_GLOBAL_MAX_FAILURES = 50
LOGIN_GLOBAL_BACKSTOP_MIN_IP_FAILURES = 3
LOGIN_ACCOUNT_LOCKOUT_SECONDS = 15 * 60


def _seller_pw_fail_key(user_id) -> str:
    return f'seller_bank_pw_fail:{user_id}'


def _login_fail_key(identifier: str, ip: str = '') -> str:
    """Failure counter key: per identifier (ip empty) or per (identifier, ip)."""
    import hashlib

    raw = identifier.strip().lower()[:254]
    if ip:
        raw = f'{raw}|{ip}'
    digest = hashlib.sha256(raw.encode()).hexdigest()[:32]
    return f'login_fail:{digest}'


def _cache_incr_with_ttl(key: str, ttl: int) -> int:
    """Increment a counter, creating it with a TTL on first failure."""
    from django.core.cache import cache

    if cache.add(key, 1, ttl):
        return 1
    try:
        return cache.incr(key)
    except ValueError:
        cache.set(key, 1, ttl)
        return 1


@csrf_required
@api_view(['POST'])
@permission_classes([IsAuthenticated])
@throttle_classes([SellerBankChangeScopedThrottle])
def upgrade_to_seller(request):
    """
    Save payout details (bank or Bit) and ensure role=seller.
    Used after a sale from profile — not required to publish a listing.
    Existing sellers may update the same fields.
    """
    ser = UpgradeToSellerSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    u = request.user
    # Payout details redirect money: a stolen session alone must not be enough.
    current_password = request.data.get('current_password')
    if not isinstance(current_password, str) or not current_password:
        return Response(
            {'current_password': ['יש להזין את הסיסמה הנוכחית.']},
            status=status.HTTP_400_BAD_REQUEST,
        )
    from django.core.cache import cache

    fail_key = _seller_pw_fail_key(u.pk)
    if (cache.get(fail_key) or 0) >= SELLER_PASSWORD_MAX_FAILURES:
        return Response(
            {'detail': 'יותר מדי ניסיונות שגויים. נסו שוב בעוד שעה.'},
            status=status.HTTP_429_TOO_MANY_REQUESTS,
        )
    if not u.check_password(current_password):
        _cache_incr_with_ttl(fail_key, SELLER_PASSWORD_LOCKOUT_SECONDS)
        return Response(
            {'current_password': ['הסיסמה הנוכחית שגויה.']},
            status=status.HTTP_400_BAD_REQUEST,
        )
    cache.delete(fail_key)
    u.phone_number = ser.validated_data['phone_number']
    u.payout_details = ser.validated_data['payout_details']
    u.payout_method = ser.validated_data.get('payout_method', 'bank')
    bit_phone = ser.validated_data.get('bit_phone_number') or ''
    u.bit_phone_number = bit_phone or None
    u.account_holder_name = ser.validated_data['account_holder_name']
    u.bank_name = ser.validated_data.get('bank_name_or_code', '')
    u.branch_number = ser.validated_data.get('branch_number', '')
    u.account_number = ser.validated_data.get('account_number', '')
    u.accepted_escrow_terms = True
    u.escrow_terms_accepted_at = timezone.now()
    u.role = 'seller'
    u.save(
        update_fields=[
            'phone_number',
            'payout_details',
            'payout_method',
            'bit_phone_number',
            'account_holder_name',
            'bank_name',
            'branch_number',
            'account_number',
            'accepted_escrow_terms',
            'escrow_terms_accepted_at',
            'role',
            'updated_at',
        ]
    )
    try:
        notify_payout_details_changed(u)
    except Exception:
        logger.exception('payout change notification failed user_id=%s', u.pk)
    return Response(UserSerializer(u).data, status=status.HTTP_200_OK)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def user_activity(request):
    """
    Comprehensive dashboard endpoint returning purchases and listings separately
    Returns: {'purchases': [...], 'listings': {'active': [...], 'sold': [...]}}
    """
    try:
        user = request.user

        # Escrow: promote locked -> eligible only after the recomputed 36-hour release threshold.
        now = timezone.now()
        eligible_order_ids = []
        candidate_orders = (
            Order.objects.select_related('ticket__event')
            .filter(
                payout_status='locked',
                payout_eligible_date__isnull=False,
                payout_eligible_date__lte=now,
            )
        )
        for candidate in candidate_orders.iterator():
            if candidate.ticket_id is None:
                continue
            eligible_at = compute_payout_eligible_date(candidate.ticket)
            if eligible_at and now > eligible_at:
                eligible_order_ids.append(candidate.pk)
        if eligible_order_ids:
            Order.objects.filter(pk__in=eligible_order_ids, payout_status='locked').update(payout_status='eligible')
        
        # Get purchases (orders)
        po_ctx, purchases_list = build_profile_orders_serialization_context(
            request,
            _purchase_orders_for_user(user).order_by('-created_at'),
        )
        purchases_serializer = ProfileOrderSerializer(purchases_list, many=True, context=po_ctx)
        try:
            purchases_refund = BuyerRefundOrderSerializer(
                _refund_orders_for_user(user).order_by('-created_at')[:50],
                many=True,
                context={'request': request},
            ).data
        except Exception:
            logger.exception('user_activity: refund orders serialization failed user=%s', user.pk)
            purchases_refund = []
        
        # Get listings - show ALL tickets where seller=user (regardless of role)
        # Fix: Previously only showed when user.role=='seller'; tickets could exist but not display
        # if role was mis-set. Now we always fetch by seller=user so dashboard matches Event page.
        active_listings = []
        sold_listings = []
        
        all_listings = list(
            Ticket.objects.filter(seller=user)
            .order_by('-created_at')
            .select_related('event', 'event__artist', 'event__venue_place', 'venue_section')
            .prefetch_related(
                Prefetch('orders', queryset=Order.objects.only('id', 'ticket_id', 'status'))
            )
        )
        l_ctx = {
            'request': request,
            'listing_primary_order_map': build_listing_primary_order_map(all_listings),
        }
        listings_serializer = ProfileListingSerializer(all_listings, many=True, context=l_ctx)
        
        for listing in listings_serializer.data:
            # Include both 'active' and 'pending_approval' in active_listings
            # This allows sellers to see their tickets awaiting verification
            if listing.get('status') in ['active', 'pending_approval']:
                active_listings.append(listing)
            elif listing.get('status') in ['sold', 'pending_payout', 'paid_out']:
                sold_listings.append(listing)
        
        payout_by_currency = defaultdict(float)
        seen_order_payouts = set()
        for l in sold_listings:
            cur = str(l.get('currency') or 'ILS').strip().upper()
            ep = l.get('expected_payout')
            if ep is None or ep == '':
                continue
            # One order can cover multiple sold ticket rows — count payout once per order.
            oid = l.get('order_id')
            if oid is not None:
                dedupe_key = (cur, int(oid))
                if dedupe_key in seen_order_payouts:
                    continue
                seen_order_payouts.add(dedupe_key)
            try:
                payout_by_currency[cur] += float(ep)
            except (TypeError, ValueError):
                pass

        return Response({
            'purchases': purchases_serializer.data,
            'purchases_refund': purchases_refund,
            'listings': {
                'active': active_listings,
                'sold': sold_listings,
            },
            'summary': {
                'total_purchases': len(purchases_serializer.data),
                'active_listings_count': len(active_listings),
                'sold_listings_count': len(sold_listings),
                'expected_payout_by_currency': {k: round(v, 2) for k, v in payout_by_currency.items()},
            }
        })
    except Exception:
        logger.exception('user_dashboard failed; returning empty payload')
        return Response({
            'purchases': [],
            'purchases_refund': [],
            'listings': {'active': [], 'sold': []},
            'summary': {
                'total_purchases': 0,
                'active_listings_count': 0,
                'sold_listings_count': 0,
                'expected_payout_by_currency': {},
            }
        }, status=status.HTTP_200_OK)


@api_view(['GET'])
@permission_classes([AllowAny])
def order_receipt(request, order_id):
    """
    Generate and return a receipt for an order (PDF or HTML)
    IDOR PROTECTION: Only fetch orders the user owns - never expose others' orders.
    Guests must pass ?email= matching guest_email (also allowed while pending_payment for Payme polling).
    """
    # IDOR FIX: Filter by owner first - never fetch orders we don't own
    if request.user.is_authenticated:
        order = (
            Order.objects.filter(user=request.user, id=order_id)
            .select_related('ticket', 'ticket__event', 'ticket__event__artist', 'ticket__event__venue_place')
            .first()
        )
    else:
        order = None
    if not order:
        # Guest order: require email param to verify ownership
        guest_email = request.query_params.get('email', '').strip()
        guest_token = (request.query_params.get('token') or '').strip()
        if not guest_email or not guest_token:
            return Response(
                {'error': 'נדרשת התחברות או קישור חתום כדי לצפות בקבלה'},
                status=status.HTTP_401_UNAUTHORIZED
            )
        order = (
            Order.objects.filter(
                guest_email__iexact=guest_email,
                id=order_id,
                status__in=['paid', 'completed', 'pending_payment'],
            )
            .select_related('ticket', 'ticket__event', 'ticket__event__artist', 'ticket__event__venue_place')
            .first()
        )
        if order and not verify_guest_order_token(guest_token, order.id, order.guest_email):
            order = None
    if not order:
        return Response(
            {'error': 'Order not found'},
            status=status.HTTP_404_NOT_FOUND
        )

    ticket = order.ticket
    event = getattr(ticket, 'event', None) if ticket else None
    event_name = order.event_name or (getattr(event, 'name', None) if event else None) or 'Unknown Event'
    venue = None
    if event:
        venue = getattr(event, 'venue', None)
    elif ticket:
        venue = getattr(ticket, 'venue', None)

    # For now, return JSON receipt data
    # In production, you might want to generate a PDF
    receipt_data = {
        'order_id': order.id,
        'order_date': order.created_at,
        'status': order.status,
        'payme_status': getattr(order, 'payme_status', None),
        'total_amount': str(order.total_amount),
        'total_paid_by_buyer': str(order.total_paid_by_buyer) if order.total_paid_by_buyer is not None else str(order.total_amount),
        'final_negotiated_price': str(order.final_negotiated_price) if order.final_negotiated_price is not None else None,
        'buyer_service_fee': str(order.buyer_service_fee) if order.buyer_service_fee is not None else None,
        'seller_service_fee': str(order.seller_service_fee) if order.seller_service_fee is not None else None,
        'net_seller_revenue': str(order.net_seller_revenue) if order.net_seller_revenue is not None else None,
        'currency': (order.currency or 'ILS').strip().upper(),
        'quantity': order.quantity,
        'event_name': event_name,
        'ticket_details': {
            'section': ticket.get_section_display() if ticket else None,
            'row': ticket.row if ticket else None,
            'venue': venue,
        } if ticket else {},
    }

    return Response(receipt_data, status=status.HTTP_200_OK)


def _request_order_access_token(request) -> str:
    """Signed order token from the checkout response or the receipt email. Never an email."""
    return (
        request.query_params.get('access')
        or request.query_params.get('dl')
        or ''
    ).strip()


def _order_access_token_matches(order, raw_token: str) -> bool:
    if not raw_token:
        return False
    bulk_oid = verify_order_download_token(raw_token)
    if bulk_oid is not None and int(bulk_oid) == int(order.pk):
        return True
    payload = verify_ticket_download_token(raw_token)
    return bool(payload and int(payload.get('o') or 0) == int(order.pk))


def _verified_account_owns_guest_order(user, order) -> bool:
    """Guest rows attach only after the account has proved it owns guest_email."""
    if not getattr(user, 'is_authenticated', False):
        return False
    if not getattr(user, 'is_email_verified', False):
        return False
    email = (getattr(user, 'email', None) or '').strip()
    guest = (getattr(order, 'guest_email', None) or '').strip()
    return bool(email and guest and email.lower() == guest.lower())


def _buyer_order_for_payment_status(request, order_id):
    """Lightweight IDOR-safe lookup for PayMe return-page polling. Never sends email.

    ``?email=`` is not an authorization secret. Callers must be the order owner,
    a verified account with the same address, or hold the checkout/email token.
    """
    order = Order.objects.filter(id=order_id).only(
        'id',
        'status',
        'payme_status',
        'payme_transaction_id',
        'user_id',
        'guest_email',
        'total_amount',
        'total_paid_by_buyer',
        'currency',
        'ticket_id',
        'ticket_ids',
        'payment_deadline',
        'payme_previous_sale_ids',
    ).first()
    if order is None:
        return None
    user = request.user
    if getattr(user, 'is_authenticated', False):
        if order.user_id and order.user_id == user.id:
            return order
        if getattr(user, 'is_staff', False) or getattr(user, 'is_superuser', False):
            return order
        if _verified_account_owns_guest_order(user, order):
            return order
    if _order_access_token_matches(order, _request_order_access_token(request)):
        return order
    return None


def _ticket_ids_for_order(order):
    ids = []
    seen = set()
    for raw in list(getattr(order, 'ticket_ids', None) or []):
        try:
            tid = int(raw)
        except (TypeError, ValueError):
            continue
        if tid not in seen:
            seen.add(tid)
            ids.append(tid)
    ticket_id = getattr(order, 'ticket_id', None)
    if ticket_id:
        tid = int(ticket_id)
        if tid not in seen:
            ids.insert(0, tid)
    return ids


def _order_download_authorized(request, order) -> bool:
    """True when the caller may download tickets for this paid order."""
    if order.status not in ('paid', 'completed'):
        return False
    user = request.user
    if getattr(user, 'is_authenticated', False):
        if getattr(user, 'is_superuser', False) or getattr(user, 'is_staff', False):
            return True
        if order.user_id and order.user_id == user.id:
            return True
        if _verified_account_owns_guest_order(user, order):
            return True
    raw_dl = (request.query_params.get('dl') or request.query_params.get('access') or '').strip()
    return _order_access_token_matches(order, raw_dl)


def _ticket_file_bytes_for_download(ticket):
    if not ticket.pdf_file:
        return None
    if getattr(settings, 'USE_CLOUDINARY', False):
        from users.secure_ticket_storage import fetch_ticket_file_field_bytes

        return fetch_ticket_file_field_bytes(ticket.pdf_file, validate_magic=False)
    ticket.pdf_file.open('rb')
    try:
        return ticket.pdf_file.read()
    finally:
        ticket.pdf_file.close()


def _ticket_archive_member_name(content: bytes, ticket) -> str:
    sample = bytes(content or b'')[:12]
    if sample.startswith(b'%PDF'):
        ext = '.pdf'
    elif sample.startswith(b'\xff\xd8\xff'):
        ext = '.jpg'
    elif len(sample) >= 8 and sample.startswith(b'\x89PNG\r\n\x1a\n'):
        ext = '.png'
    else:
        import os

        stored_name = getattr(getattr(ticket, 'pdf_file', None), 'name', '') or ''
        ext = os.path.splitext(stored_name)[1] or '.bin'
    return f'ticket_{ticket.pk}{ext}'


def _zip_ticket_files_response(order, files: list[tuple]) -> HttpResponse:
    buf = io.BytesIO()
    used_names = set()
    with zipfile.ZipFile(buf, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        for ticket, content in files:
            name = _ticket_archive_member_name(content, ticket)
            if name in used_names:
                stem, ext = name.rsplit('.', 1) if '.' in name else (name, 'bin')
                name = f'{stem}_{ticket.pk}.{ext}'
            used_names.add(name)
            zf.writestr(name, bytes(content or b''))
    payload = buf.getvalue()
    response = HttpResponse(payload, content_type='application/zip')
    response['Content-Disposition'] = f'attachment; filename="tradetix-order-{order.pk}-tickets.zip"'
    response['X-Content-Type-Options'] = 'nosniff'
    response['Content-Length'] = str(len(payload))
    return response


@api_view(['GET'])
@permission_classes([AllowAny])
def order_payment_status(request, order_id):
    """
    Tiny paid/pending check for the checkout success page.
    Does not generate receipts or dispatch email — the PayMe webhook owns fulfillment.
    When the order is still pending_payment but PayMe already captured the sale,
    reconcile via API so a delayed IPN cannot strand the buyer (or GA4 purchase).
    Returns 404 (never 401) when the caller cannot see the order, so the SPA
    interceptor cannot treat a poll miss as session expiry.
    """
    from users.payments import reconcile_pending_payme_order_via_api

    order = _buyer_order_for_payment_status(request, order_id)
    if not order:
        return Response({'error': 'Order not found'}, status=status.HTTP_404_NOT_FOUND)
    try:
        order = reconcile_pending_payme_order_via_api(order) or order
    except Exception:
        logger.exception('order_payment_status reconcile failed order_id=%s', order_id)
    payload = {
        'order_id': order.id,
        'status': order.status,
        'payme_status': getattr(order, 'payme_status', None),
        'total_amount': str(order.total_amount) if order.total_amount is not None else None,
        'total_paid_by_buyer': (
            str(order.total_paid_by_buyer) if order.total_paid_by_buyer is not None else None
        ),
        'currency': (order.currency or 'ILS').strip().upper(),
        **payment_deadline_payload(order),
    }
    if order.status in ('paid', 'completed'):
        payload['download_token'] = build_order_download_token(order.id)
        payload['ticket_count'] = len(_ticket_ids_for_order(order))
    return Response(payload, status=status.HTTP_200_OK)


def _pending_confirm_tokens_match(stored: str, provided: str) -> bool:
    a = (stored or '').strip()
    b = (provided or '').strip()
    if not a or not b or len(a) != len(b):
        return False
    return secrets.compare_digest(a, b)


def _buyer_may_cancel_pending_order(request, order) -> bool:
    """Owner, matching guest email, or the one-time payment_confirm_token from checkout."""
    if request.user.is_authenticated:
        if order.user_id and order.user_id == request.user.id:
            return True
        if _verified_account_owns_guest_order(request.user, order):
            return True
    body = request.data if hasattr(request, 'data') else {}
    provided_token = str(
        (body.get('payment_confirm_token') if isinstance(body, dict) else None)
        or request.query_params.get('token')
        or request.query_params.get('payment_confirm_token')
        or ''
    )
    if _pending_confirm_tokens_match(getattr(order, 'payment_confirm_token', None) or '', provided_token):
        return True
    # Email alone is not a secret: also require the signed guest-order token.
    guest_email = str(
        (body.get('guest_email') if isinstance(body, dict) else None)
        or request.query_params.get('email')
        or ''
    ).strip()
    guest_token = str(
        (body.get('guest_order_token') if isinstance(body, dict) else None)
        or request.query_params.get('guest_token')
        or ''
    ).strip()
    order_email = (order.guest_email or '').strip()
    if (
        guest_email
        and order_email
        and guest_email.lower() == order_email.lower()
        and verify_guest_order_token(guest_token, order.pk, order_email)
    ):
        return True
    return False


@csrf_required
@api_view(['POST'])
@permission_classes([AllowAny])
@throttle_classes([CheckoutMutationScopedThrottle])
def cancel_pending_payment(request, order_id):
    """
    Buyer/guest abort after opening PayMe: cancel pending_payment and release inventory now.
    Never 401 — unknown callers get 404 so the SPA interceptor cannot treat this as logout.
    If the order is already paid, 409 so the client can send the buyer to success instead of unlocking.
    """
    from users.order_cleanup import (
        mark_pending_payment_cancelled,
        release_pending_payment_inventory,
        ticket_ids_for_pending_order,
    )

    order = Order.objects.filter(pk=order_id).first()
    if not order or not _buyer_may_cancel_pending_order(request, order):
        return Response({'error': 'Order not found'}, status=status.HTTP_404_NOT_FOUND)

    if order.status in ('paid', 'completed'):
        return Response(
            {
                'error': 'Order is already paid.',
                'status': order.status,
                'order_id': order.id,
            },
            status=status.HTTP_409_CONFLICT,
        )

    if order.status == 'cancelled':
        return Response(
            {
                'success': True,
                'released': True,
                'already_cancelled': True,
                'status': 'cancelled',
                'order_id': order.id,
                'ticket_ids': ticket_ids_for_pending_order(order),
            },
            status=status.HTTP_200_OK,
        )

    if order.status != 'pending_payment':
        return Response({'error': 'Order not found'}, status=status.HTTP_404_NOT_FOUND)

    with transaction.atomic():
        order = Order.objects.select_for_update().filter(pk=order_id).first()
        if not order or not _buyer_may_cancel_pending_order(request, order):
            return Response({'error': 'Order not found'}, status=status.HTTP_404_NOT_FOUND)
        if order.status in ('paid', 'completed'):
            return Response(
                {
                    'error': 'Order is already paid.',
                    'status': order.status,
                    'order_id': order.id,
                },
                status=status.HTTP_409_CONFLICT,
            )
        if order.status == 'cancelled':
            return Response(
                {
                    'success': True,
                    'released': True,
                    'already_cancelled': True,
                    'status': 'cancelled',
                    'order_id': order.id,
                    'ticket_ids': ticket_ids_for_pending_order(order),
                },
                status=status.HTTP_200_OK,
            )
        if order.status != 'pending_payment':
            return Response({'error': 'Order not found'}, status=status.HTTP_404_NOT_FOUND)

        ticket_ids = ticket_ids_for_pending_order(order)
        restored, released = release_pending_payment_inventory(order)
        mark_pending_payment_cancelled(order, clear_confirm_token=False)

    logger.info(
        'Buyer cancelled pending_payment order %s restored=%s released=%s',
        order_id,
        restored,
        released,
    )
    return Response(
        {
            'success': True,
            'released': True,
            'status': 'cancelled',
            'order_id': order.id,
            'ticket_ids': ticket_ids,
            'restored_quantity': restored,
            'released_tickets': released,
        },
        status=status.HTTP_200_OK,
    )


@api_view(['GET'])
@permission_classes([AllowAny])
def order_tickets_download(request, order_id):
    """
    Download every ticket file for a paid order as one attachment.
    One file → original PDF/image. Multiple files → ZIP archive.
    Always a raw HttpResponse (never DRF browsable HTML). Never 401.
    """
    order = Order.objects.filter(pk=order_id).first()
    if order is None or not _order_download_authorized(request, order):
        return _plain_download_error('Order not found.', status.HTTP_404_NOT_FOUND)

    ticket_ids = _ticket_ids_for_order(order)
    if not ticket_ids:
        return _plain_download_error('No tickets on this order.', status.HTTP_404_NOT_FOUND)

    tickets_by_id = {
        t.pk: t
        for t in Ticket.objects.filter(pk__in=ticket_ids)
    }
    files = []
    for tid in ticket_ids:
        ticket = tickets_by_id.get(tid)
        if ticket is None:
            continue
        try:
            content = _ticket_file_bytes_for_download(ticket)
        except Exception:
            logger.exception('order_tickets_download fetch failed for ticket %s', ticket.pk)
            continue
        if content:
            files.append((ticket, bytes(content)))

    if not files:
        return _plain_download_error('Could not retrieve ticket files.', status.HTTP_404_NOT_FOUND)

    if len(files) == 1:
        ticket, content = files[0]
        return _ticket_file_download_response(content, ticket)
    return _zip_ticket_files_response(order, files)


def _tickets_for_listing_price_edit(ticket: Ticket):
    if ticket.listing_group_id:
        return list(
            Ticket.objects.filter(
                listing_group_id=ticket.listing_group_id,
                seller_id=ticket.seller_id,
            ).order_by('id')
        )
    return [ticket]


def _release_expired_price_edit_lock(ticket, *, now=None) -> bool:
    """
    Return True if this row still has a live checkout lock (locked_until in the future).
    Expired or stale reserved/locked_until rows are released so the seller can edit price.
    """
    now = now or timezone.now()
    if listing_lock_is_live(ticket, now=now):
        return True
    needs_clear = ticket.status == 'reserved' or getattr(ticket, 'locked_until', None) is not None
    if not needs_clear:
        return False
    if ticket.status == 'reserved':
        ticket.status = 'active'
    clear_cart_hold_fields(ticket)
    ticket.save(
        update_fields=[
            'status',
            'reserved_at',
            'locked_until',
            'reserved_by',
            'reservation_email',
            'updated_at',
        ]
    )
    return False


def _price_from_listing_update_payload(data):
    """Accept listing_price / asking_price / original_price (dashboard + sell payloads)."""
    if data is None:
        return None
    for key in ('listing_price', 'asking_price', 'original_price'):
        val = data.get(key)
        if val is not None and val != '':
            return val
    return None


@csrf_required
@api_view(['PATCH'])
@permission_classes([IsAuthenticated])
def update_ticket_price(request, ticket_id):
    """
    Update ticket price (only for active listings owned by the user).
    
    DATABASE INTEGRITY GUARANTEES:
    1. Only authenticated sellers can update their own tickets
    2. Both 'original_price' AND 'asking_price' are updated in PostgreSQL
    3. Changes are immediately persisted via .save() or .update()
    4. Checkout will always use the NEW price via _checkout_expected_breakdown()
    5. 7% platform fee is recalculated based on the new asking_price
    
    PAYME CHECKOUT FLOW VALIDATION:
    - Seller changes price via SellerTicketActions component → API PATCH
    - Backend: ticket.save() commits to PostgreSQL
    - Buyer visits checkout modal for SAME ticket
    - Checkout calls _checkout_expected_breakdown(ticket=...)
    - That function reads ticket.asking_price from database (FRESH VALUE)
    - Fee calculation uses the NEW price, NOT stale cache
    - No race conditions possible
    
    Bulk update: If ticket belongs to a group (listing_group_id), update ALL tickets in that group
    """
    from decimal import Decimal, InvalidOperation

    from users.currency import iso4217_for_country, quantize_money_decimal

    try:
        ticket = Ticket.objects.select_related('event').get(id=ticket_id)

        if ticket.seller != request.user:
            return Response(
                {'error': 'אין הרשאה לעדכן כרטיס זה.'},
                status=status.HTTP_403_FORBIDDEN
            )

        rows = _tickets_for_listing_price_edit(ticket)
        now = timezone.now()
        live_lock = False
        for row in rows:
            if _release_expired_price_edit_lock(row, now=now):
                live_lock = True
        ticket.refresh_from_db()

        if live_lock:
            return Response(
                {'error': HE_PRICE_EDIT_LOCKED, 'code': 'listing_locked'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if ticket.status != 'active':
            return Response(
                {'error': 'ניתן לעדכן מחיר רק למודעות פעילות.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        new_price = _price_from_listing_update_payload(request.data)
        if new_price is None:
            return Response(
                {'error': 'יש לשלוח מחיר מכירה (listing_price).'},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            country = 'IL'
            if ticket.event_id:
                country = (getattr(ticket.event, 'country', None) or 'IL').strip().upper() or 'IL'
            cur = iso4217_for_country(country)
            raw_price_decimal = Decimal(str(new_price).replace(',', '.'))
            if raw_price_decimal > MAX_LISTING_PRICE_INPUT:
                return Response(
                    {'error': 'המחיר גבוה מהמקסימום המותר.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            new_price_decimal = quantize_money_decimal(raw_price_decimal, cur)
            if new_price_decimal <= 0:
                return Response(
                    {'error': 'המחיר חייב להיות מספר חיובי.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # Paid / completed orders referencing the row (multi-qty rows stay active).
            # pending_payment is covered by the reservation lock checked above.
            if Order.objects.filter(
                Q(ticket_id=ticket.pk) | Q(held_ticket_id=ticket.pk),
                status__in=('pending', 'paid', 'completed', 'needs_refund'),
            ).exists():
                return Response(
                    {'error': HE_PRICE_EDIT_LIVE_ORDER},
                    status=status.HTTP_409_CONFLICT,
                )

            # IL anti-scalping: asking price may never exceed the face value recorded
            # at approval, and a price edit must not move the face value itself.
            is_il = country == 'IL'
            if is_il:
                face = min(r.original_price for r in rows if r.original_price is not None)
                if new_price_decimal > face:
                    return Response(
                        {'error': 'מחיר המכירה אינו יכול לעלות על מחיר הפנים (חוק ישראל).'},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

            price_fields = {'asking_price': new_price_decimal}
            if not is_il:
                price_fields['original_price'] = new_price_decimal

            if ticket.listing_group_id:
                tickets_to_update = Ticket.objects.filter(
                    listing_group_id=ticket.listing_group_id,
                    seller=request.user,
                    status='active',
                )
                updated_count = tickets_to_update.update(**price_fields)
                ticket.refresh_from_db()
            else:
                for field_name, field_value in price_fields.items():
                    setattr(ticket, field_name, field_value)
                ticket.save()
                updated_count = 1

            serializer = ProfileListingSerializer(ticket, context={'request': request})
            response_data = serializer.data
            if ticket.listing_group_id and updated_count > 1:
                response_data['updated_count'] = updated_count

            return Response(response_data, status=status.HTTP_200_OK)
        except (ValueError, TypeError, InvalidOperation):
            return Response(
                {'error': 'פורמט המחיר אינו תקין.'},
                status=status.HTTP_400_BAD_REQUEST
            )
    except Ticket.DoesNotExist:
        return Response(
            {'error': 'הכרטיס לא נמצא.'},
            status=status.HTTP_404_NOT_FOUND
        )


@csrf_exempt
@api_view(['POST'])
@permission_classes([IsAuthenticated])
@throttle_classes([CheckoutMutationScopedThrottle])
def create_order(request):
    """
    Create order for authenticated user after payment.
    CSRF exempt: same rationale as OfferViewSet (SPA + API on separate Render hosts).
    """
    blocked = shabbat_forbidden_response()
    if blocked is not None:
        return blocked

    accepted_terms = request.data.get('accepted_terms')
    if accepted_terms is not True and str(accepted_terms).lower() not in ('true', '1', 'yes'):
        return Response(
            {'error': 'יש לאשר את התקנון ומדיניות ההחזרים לפני המשך לתשלום.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    raw_total = request.data.get('total_amount')
    if isinstance(raw_total, bool) or not isinstance(raw_total, (str, int, float, Decimal)):
        return Response(
            {'error': 'Invalid total amount.'},
            status=status.HTTP_400_BAD_REQUEST,
        )
    try:
        parsed_total = Decimal(str(raw_total))
        if not parsed_total.is_finite() or parsed_total < 0:
            raise InvalidOperation
    except (InvalidOperation, TypeError, ValueError):
        return Response(
            {'error': 'Invalid total amount.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    # Include user in the data so serializer validation passes
    order_data = request.data.copy()
    order_data['user'] = request.user.id
    offer_id = request.data.get('offer_id')

    serializer = OrderSerializer(data=order_data)
    if serializer.is_valid():
        ticket_id = request.data.get('ticket')
        if not ticket_id:
            return Response(
                {'error': 'ticket is required'},
                status=status.HTTP_400_BAD_REQUEST
            )
        
        # Get listing_group_id if provided (for grouped tickets)
        listing_group_id = request.data.get('listing_group_id')
        logger.debug(f"create_order - Ticket ID: {ticket_id}, Listing Group ID: {listing_group_id}, Quantity: {request.data.get('quantity', 1)}, Offer ID: {offer_id}")
        
        # Get quantity from request (default to 1 if not provided)
        order_quantity = int(request.data.get('quantity', 1))
        
        # Prevent negative inventory: Validate quantity doesn't exceed available
        if order_quantity < 1:
            return Response(
                {'error': 'Quantity must be at least 1'},
                status=status.HTTP_400_BAD_REQUEST
            )
        
        # CRITICAL: Use transaction.atomic + select_for_update to prevent double-selling (race conditions)
        with transaction.atomic():
            release_abandoned_carts()
            negotiated_offer = None
            if offer_id not in (None, '', []):
                try:
                    oid = int(offer_id)
                except (TypeError, ValueError):
                    return Response({'error': 'Invalid offer_id.'}, status=status.HTTP_400_BAD_REQUEST)
                negotiated_offer = Offer.objects.select_for_update().filter(
                    id=oid,
                    buyer=request.user,
                ).first()
                if negotiated_offer and negotiated_offer.status == 'completed':
                    return Response(
                        {'error': HE_OFFER_ALREADY_CONSUMED},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                if not negotiated_offer or negotiated_offer.status != 'accepted':
                    # Prefer an explicit sold error when inventory was already purchased.
                    sold_ticket = None
                    if negotiated_offer is not None:
                        sold_ticket = Ticket.objects.filter(
                            pk=negotiated_offer.ticket_id,
                            status='sold',
                        ).first()
                    if sold_ticket is None and negotiated_offer is not None:
                        tref = negotiated_offer.ticket
                        if tref.listing_group_id and Ticket.objects.filter(
                            listing_group_id=tref.listing_group_id,
                            seller_id=tref.seller_id,
                            status='sold',
                        ).exists():
                            sold_ticket = True
                    if sold_ticket:
                        return Response(
                            {'error': HE_TICKET_ALREADY_SOLD},
                            status=status.HTTP_400_BAD_REQUEST,
                        )
                    return Response(
                        {
                            'error': 'Invalid or ineligible offer for checkout (must be accepted and belong to you).',
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                if not negotiated_offer.accepted_at or not negotiated_offer.checkout_expires_at:
                    return Response(
                        {
                            'error': 'Invalid or ineligible offer for checkout (offer was not properly accepted).',
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                if timezone.now() > negotiated_offer.checkout_expires_at:
                    negotiated_offer.status = 'expired'
                    negotiated_offer.save(update_fields=['status', 'updated_at'])
                    return Response(
                        {
                            'error': 'הצעה זו פגה. חלון הרכישה לאחר אישור הסתיים — בקשו הצעה חדשה מהמוכר.',
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                logger.debug(
                    f"Negotiated offer found: ID={oid}, Amount={negotiated_offer.amount}, Quantity={negotiated_offer.quantity}"
                )
                # Server authority: offer quantity + listing group (Dashboard often omits group id)
                order_quantity = int(negotiated_offer.quantity or 1)
                if not listing_group_id:
                    listing_group_id = _listing_group_id_for_offer(negotiated_offer)
                coupon_code_early = (request.data.get('coupon_code') or '').strip()
                from users.coupons import CouponError as _CouponErrorEarly
                try:
                    breakdown = _checkout_expected_breakdown(
                        ticket=negotiated_offer.ticket,
                        order_quantity=order_quantity,
                        negotiated_offer=negotiated_offer,
                        coupon_code=coupon_code_early,
                    )
                    expected_total = breakdown['total_to_pay']
                except _CouponErrorEarly as ce:
                    return Response(
                        {'error': ce.message, 'code': ce.code},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                received_total = decimal_money(request.data.get('total_amount', 0))
                if not payment_amounts_match(received_total, expected_total):
                    return _checkout_amount_mismatch_response(received_total, breakdown)
            # If listing_group_id is provided, IGNORE the specific ticket_id and find any active tickets in the group
            if listing_group_id:
                logger.debug(f"Checking availability for Group: {listing_group_id}")
                # CRITICAL: When listing_group_id is provided, IGNORE the specific ticket_id status
                # Find ANY active tickets from the group, regardless of which ticket_id was sent
                try:
                    # Get a reference ticket to get the price and seller (any ticket from the group will do)
                    reference_ticket = Ticket.objects.filter(
                        listing_group_id=listing_group_id
                    ).first()

                    if not reference_ticket:
                        logger.debug(f"Group {listing_group_id} not found")
                        return Response(
                            {'error': 'Ticket group not found'},
                            status=status.HTTP_404_NOT_FOUND
                        )

                    logger.debug(f"Reference ticket found: ID={reference_ticket.id}, status={reference_ticket.status}, price={reference_ticket.original_price}")
                    # Permanent taken lock: block when the group has no purchasable rows
                    has_purchasable = Ticket.objects.filter(
                        listing_group_id=listing_group_id,
                        status='active',
                        available_quantity__gt=0,
                    ).exists()
                    if not has_purchasable and Ticket.objects.filter(
                        listing_group_id=listing_group_id,
                        status=TICKET_STATUS_TAKEN,
                    ).exists():
                        return assert_ticket_not_taken(
                            Ticket.objects.filter(
                                listing_group_id=listing_group_id,
                                status=TICKET_STATUS_TAKEN,
                            ).first()
                        )
                    # Validate total_amount ONLY when NOT a negotiated offer (offer_id overrides ticket price)
                    if not negotiated_offer:
                        try:
                            sent_total = decimal_money(request.data.get('total_amount', 0))
                            coupon_code = (request.data.get('coupon_code') or '').strip()
                            try:
                                breakdown = _checkout_expected_breakdown(
                                    ticket=reference_ticket,
                                    order_quantity=order_quantity,
                                    negotiated_offer=None,
                                    coupon_code=coupon_code,
                                )
                                expected_total = breakdown['total_to_pay']
                            except Exception as ce:
                                from users.coupons import CouponError
                                if isinstance(ce, CouponError):
                                    return Response(
                                        {'error': ce.message, 'code': ce.code},
                                        status=status.HTTP_400_BAD_REQUEST,
                                    )
                                raise
                            if not payment_amounts_match(sent_total, expected_total):
                                return _checkout_amount_mismatch_response(sent_total, breakdown)
                        except Exception as e:
                            logger.debug(f"Error validating total_amount for grouped tickets: {e}")
                    logger.debug(f"IGNORING ticket_id {ticket_id} - looking for active tickets in group {listing_group_id}")

                    # Prevent sellers from buying their own tickets
                    if reference_ticket.seller == request.user:
                        return Response(
                            {'error': 'You cannot purchase your own tickets'},
                            status=status.HTTP_400_BAD_REQUEST
                        )

                    # Block purchases for past events
                    if _is_event_past(reference_ticket):
                        return Response(
                            {'error': 'This event has already passed.'},
                            status=status.HTTP_400_BAD_REQUEST
                        )

                    # Find all available tickets in the same listing group
                    # IMPORTANT: We completely ignore the ticket_id that was sent - we only care about the group
                    # Allow both 'active' and 'reserved' tickets (user just reserved and now wants to buy)
                    available_tickets_query = Ticket.objects.filter(
                        listing_group_id=listing_group_id,
                        status__in=['active', 'reserved']
                    )
                    available_count = available_tickets_query.count()
                    logger.debug(f"Available tickets in group {listing_group_id}: {available_count}, Requested: {order_quantity}")

                    # Enforce split logic for grouped listings based on split_type
                    split_type_raw = (reference_ticket.split_type or '').strip()
                    split_type_norm = split_type_raw.lower()

                    # Map Hebrew display values to internal keys
                    if split_type_norm in ['כל כמות', 'any']:
                        split_key = 'any'
                    elif split_type_norm in ['זוגות בלבד', 'pairs']:
                        split_key = 'pairs'
                    elif split_type_norm in ['מכור הכל יחד', 'all']:
                        split_key = 'all'
                    else:
                        split_key = 'any'

                    if split_key == 'all' and order_quantity != available_count:
                        return Response(
                            {'error': 'You must buy all tickets together'},
                            status=status.HTTP_400_BAD_REQUEST
                        )

                    if split_key == 'pairs' and order_quantity % 2 != 0:
                        return Response(
                            {'error': 'Tickets can only be bought in pairs'},
                            status=status.HTTP_400_BAD_REQUEST
                        )

                    if available_count < order_quantity:
                        return Response(
                            {'error': f'Not enough tickets available in this listing. Available: {available_count}, Requested: {order_quantity}'},
                            status=status.HTTP_400_BAD_REQUEST
                        )

                    # Get the requested quantity of available tickets (prioritize active, then reserved)
                    # CRITICAL: select_for_update() locks rows to prevent double-selling (race conditions)
                    active_tickets = list(available_tickets_query.filter(status='active').select_for_update().order_by('id')[:order_quantity])
                    remaining_needed = order_quantity - len(active_tickets)

                    if remaining_needed > 0:
                        # Only get reserved tickets that belong to the current user (with row lock)
                        if request.user.is_authenticated:
                            reserved_tickets = list(available_tickets_query.filter(
                                status='reserved',
                                reserved_by=request.user
                            ).select_for_update().order_by('id')[:remaining_needed])
                        else:
                            # Guest: can't use reserved tickets (would need email check)
                            reserved_tickets = []
                        available_tickets = active_tickets + reserved_tickets
                    else:
                        available_tickets = active_tickets

                    # Final check: make sure we have enough tickets
                    if len(available_tickets) < order_quantity:
                        return Response(
                            {'error': f'Not enough tickets available. Found {len(available_tickets)}, Requested: {order_quantity}'},
                            status=status.HTTP_400_BAD_REQUEST
                        )

                    # Re-verify status after lock: prevent double-sell if another transaction just sold it
                    for t in available_tickets:
                        if t.status not in ['active', 'reserved']:
                            return Response(
                                {'error': 'This ticket was just sold to someone else.'},
                                status=status.HTTP_400_BAD_REQUEST
                            )
                    ticket_ids = [t.id for t in available_tickets]
                    try:
                        _reserve_rows_for_pending_checkout(available_tickets, user=request.user)
                    except PermissionDenied as e:
                        # Partial row reservations must not commit.
                        transaction.set_rollback(True)
                        return Response(
                            {'error': getattr(e, 'detail', str(e))},
                            status=status.HTTP_403_FORBIDDEN,
                        )
                    except ValueError:
                        transaction.set_rollback(True)
                        return Response(
                            {'error': 'Ticket is no longer available.'},
                            status=status.HTTP_400_BAD_REQUEST,
                        )

                    # Use the first ticket as the base ticket for the order
                    ticket = available_tickets[0]
                    logger.debug(f"Order will be linked to ticket {ticket.id} from group {listing_group_id}")
                except Ticket.DoesNotExist:
                    return Response(
                        {'error': 'Ticket group not found'},
                        status=status.HTTP_404_NOT_FOUND
                    )
                except Exception:
                    logger.exception("create_order: group purchase processing failed")
                    transaction.set_rollback(True)
                    return Response(
                        {'error': 'לא ניתן להשלים את הרכישה כרגע. נסו שוב בעוד רגע.'},
                        status=status.HTTP_500_INTERNAL_SERVER_ERROR
                    )
            else:
                # Single ticket purchase (backward compatibility)
                logger.debug(f"Single ticket purchase (no listing_group_id)")
                try:
                    ticket = Ticket.objects.select_for_update().get(id=ticket_id)
                    logger.debug(f"Single ticket found: ID={ticket.id}, status={ticket.status}, available_quantity={ticket.available_quantity}")
                    if not negotiated_offer:
                        try:
                            sent_total = decimal_money(request.data.get('total_amount', 0))
                            coupon_code = (request.data.get('coupon_code') or '').strip()
                            from users.coupons import CouponError
                            try:
                                breakdown = _checkout_expected_breakdown(
                                    ticket=ticket,
                                    order_quantity=order_quantity,
                                    negotiated_offer=None,
                                    coupon_code=coupon_code,
                                )
                                expected_total = breakdown['total_to_pay']
                            except CouponError as ce:
                                return Response(
                                    {'error': ce.message, 'code': ce.code},
                                    status=status.HTTP_400_BAD_REQUEST,
                                )
                            if not payment_amounts_match(sent_total, expected_total):
                                return _checkout_amount_mismatch_response(sent_total, breakdown)
                        except Exception as e:
                            logger.debug(f"Error validating total_amount for single ticket: {e}")
                except Ticket.DoesNotExist:
                    logger.debug(f"Ticket {ticket_id} not found")
                    return Response(
                        {'error': 'Ticket not found'},
                        status=status.HTTP_404_NOT_FOUND
                    )

                _sync_expired_cart_reservation(ticket)
                ticket.refresh_from_db()
                taken_resp = assert_ticket_not_taken(ticket)
                if taken_resp is not None:
                    return taken_resp
                if ticket.status == 'reserved':
                    if ticket.reserved_by_id and ticket.reserved_by_id != request.user.id:
                        return Response(
                            {
                                'error': 'This ticket is reserved by another buyer. Please refresh.',
                            },
                            status=status.HTTP_400_BAD_REQUEST,
                        )

                # Prevent sellers from buying their own tickets
                if ticket.seller == request.user:
                    return Response(
                        {'error': 'You cannot purchase your own tickets'},
                        status=status.HTTP_400_BAD_REQUEST
                    )

                # Block purchases for past events
                if _is_event_past(ticket):
                    return Response(
                        {'error': 'This event has already passed.'},
                        status=status.HTTP_400_BAD_REQUEST
                    )

                # Enforce split logic for single-ticket listings (legacy path)
                split_type_raw = (ticket.split_type or '').strip()
                split_type_norm = split_type_raw.lower()
                if split_type_norm in ['כל כמות', 'any']:
                    split_key = 'any'
                elif split_type_norm in ['זוגות בלבד', 'pairs']:
                    split_key = 'pairs'
                elif split_type_norm in ['מכור הכל יחד', 'all']:
                    split_key = 'all'
                else:
                    split_key = 'any'
                if split_key == 'all' and order_quantity != (ticket.available_quantity or 1):
                    return Response(
                        {'error': 'You must buy all tickets together'},
                        status=status.HTTP_400_BAD_REQUEST
                    )
                if split_key == 'pairs' and order_quantity % 2 != 0:
                    return Response(
                        {'error': 'Tickets can only be bought in pairs'},
                        status=status.HTTP_400_BAD_REQUEST
                    )
                if ticket.status not in ['active', 'reserved']:
                    logger.debug(f"ERROR: Ticket {ticket_id} status is {ticket.status}, not 'active' or 'reserved'")
                    if ticket.status == 'sold':
                        return Response(
                            {'error': HE_TICKET_ALREADY_SOLD},
                            status=status.HTTP_400_BAD_REQUEST,
                        )
                    return Response(
                        {'error': 'Ticket is no longer available'},
                        status=status.HTTP_400_BAD_REQUEST
                    )
                if order_quantity > (ticket.available_quantity or 1):
                    return Response(
                        {'error': f'Not enough tickets available. Available: {ticket.available_quantity or 1}, Requested: {order_quantity}'},
                        status=status.HTTP_400_BAD_REQUEST
                    )
                held_qty = 0
                if order_quantity == 1:
                    try:
                        _reserve_rows_for_pending_checkout([ticket], user=request.user)
                    except PermissionDenied as e:
                        return Response(
                            {'error': getattr(e, 'detail', str(e))},
                            status=status.HTTP_403_FORBIDDEN,
                        )
                    except ValueError:
                        return Response(
                            {'error': 'Ticket is no longer available.'},
                            status=status.HTTP_400_BAD_REQUEST,
                        )
                    ticket_ids = [ticket.id]
                else:
                    ticket.available_quantity -= order_quantity
                    held_qty = order_quantity
                    ticket.reserved_by = request.user
                    ticket.reservation_email = None
                    if ticket.available_quantity <= 0:
                        ticket.available_quantity = 0
                        ticket.status = 'reserved'
                        stamp_cart_hold(ticket)
                        stamp_payment_hold(ticket)
                    else:
                        ticket.status = 'active'
                    ticket.save()
                    ticket_ids = [ticket.id]

            if negotiated_offer:
                if int(negotiated_offer.quantity or 1) != int(order_quantity):
                    # Stock was already reserved above: roll the whole atomic block back.
                    transaction.set_rollback(True)
                    return Response(
                        {'error': 'Order quantity must match the accepted offer.'},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                if listing_group_id:
                    og = negotiated_offer.ticket.listing_group_id
                    if str(og or '') != str(listing_group_id):
                        # Stock was already reserved above: roll the whole atomic block back.
                        transaction.set_rollback(True)
                        return Response(
                            {'error': 'Offer does not apply to this listing.'},
                            status=status.HTTP_400_BAD_REQUEST,
                        )
                else:
                    if int(negotiated_offer.ticket_id) != int(ticket_id):
                        # Stock was already reserved above: roll the whole atomic block back.
                        transaction.set_rollback(True)
                        return Response(
                            {'error': 'Offer does not apply to this ticket.'},
                            status=status.HTTP_400_BAD_REQUEST,
                        )

            coupon_code = (request.data.get('coupon_code') or '').strip()
            from users.coupons import CouponError
            try:
                server_total = _checkout_expected_total(
                    ticket=ticket,
                    order_quantity=order_quantity,
                    negotiated_offer=negotiated_offer,
                    coupon_code=coupon_code,
                )
            except CouponError as ce:
                # Stock was already reserved above: roll the whole atomic block back.
                transaction.set_rollback(True)
                return Response(
                    {'error': ce.message, 'code': ce.code},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            existing_order = _find_existing_pending_checkout(
                ticket_ids=ticket_ids,
                quantity=order_quantity,
                user=request.user,
            )
            if existing_order:
                # Double-submit: the reservation made above must not leak a second decrement.
                # The hold extension would be rolled back too, so do not extend or report it.
                existing_response = _order_pending_checkout_response(
                    existing_order, request, extend_hold=False,
                )
                transaction.set_rollback(True)
                return existing_response
            order = serializer.save(
                status='pending_payment',
                quantity=order_quantity,
                total_amount=server_total,
                payment_deadline=payment_hold_expires_at(),
            )
            from users.consent import is_explicit_marketing_opt_in, persist_user_marketing_opt_in

            if is_explicit_marketing_opt_in(
                order.agreed_to_marketing or request.data.get('agreed_to_marketing')
            ):
                if not order.agreed_to_marketing:
                    order.agreed_to_marketing = True
                    order.save(update_fields=['agreed_to_marketing', 'updated_at'])
                persist_user_marketing_opt_in(user=request.user, request=request)
            order.ticket_ids = ticket_ids
            order.pending_offer = negotiated_offer
            if listing_group_id:
                order.held_ticket = None
                order.held_quantity = 0
            elif order_quantity == 1:
                order.held_ticket = None
                order.held_quantity = 0
            else:
                order.held_ticket = ticket
                order.held_quantity = held_qty
            order.payment_confirm_token = secrets.token_urlsafe(32)
            order.save(
                update_fields=[
                    'ticket_ids',
                    'pending_offer',
                    'held_ticket',
                    'held_quantity',
                    'payment_confirm_token',
                    'updated_at',
                ]
            )
            if coupon_code:
                try:
                    _maybe_claim_coupon_on_order(
                        order,
                        coupon_code=coupon_code,
                        user=request.user,
                        ticket=ticket,
                        order_quantity=order_quantity,
                        negotiated_offer=negotiated_offer,
                    )
                except ValueError as ve:
                    msg = str(ve)
                    if msg.startswith('coupon:'):
                        transaction.set_rollback(True)
                        parts = msg.split(':', 2)
                        return Response(
                            {'error': parts[2] if len(parts) > 2 else msg, 'code': parts[1] if len(parts) > 1 else 'coupon'},
                            status=status.HTTP_400_BAD_REQUEST,
                        )
                    raise

            # Persist fee/currency/related_offer before PayMe init so generate-sale
            # uses the same totals as standard checkout (critical for negotiated offers).
            _apply_order_pricing_fields(order, negotiated_offer, ticket, order_quantity)

        order.refresh_from_db()
        return _order_pending_checkout_response(order, request)
    return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


@csrf_exempt
@api_view(['POST'])
@permission_classes([AllowAny])
@throttle_classes([CheckoutMutationScopedThrottle])
def confirm_order_payment(request, order_id):
    """
    Second step after create_order / guest_checkout: PSP / mock webhook confirms funds,
    then inventory is finalized, escrow fields applied, and receipt email sent.
    """
    order = Order.objects.filter(pk=order_id).first()
    if not order or order.status != 'pending_payment':
        return Response(
            {'error': 'Order not found or not awaiting payment.'},
            status=status.HTTP_404_NOT_FOUND,
        )

    if getattr(settings, 'PAYME_REQUIRE_WEBHOOK_CONFIRMATION', False):
        logger.warning(
            'confirm_order_payment rejected: PayMe webhook confirmation required order_id=%s user_id=%s',
            order_id,
            getattr(request.user, 'id', None),
        )
        return Response(
            {
                'error': (
                    'Payment confirmation is handled by PayMe. '
                    'Please wait for the payment status to update.'
                )
            },
            status=status.HTTP_403_FORBIDDEN,
        )

    webhook_secret = (os.environ.get('MOCK_PAYMENT_WEBHOOK_SECRET') or '').strip()
    mock_ack = request.data.get('mock_payment_ack') is True or str(
        request.data.get('mock_payment_ack', '')
    ).lower() in ('true', '1', 'yes')
    supplied_secret = (
        (request.data.get('payment_secret') or request.headers.get('X-Payment-Secret') or '')
    ).strip()
    body_token = (request.data.get('payment_confirm_token') or '').strip()
    stored_tok = (order.payment_confirm_token or '').strip()

    payment_ok = False
    if webhook_secret and supplied_secret and secrets.compare_digest(webhook_secret, supplied_secret):
        payment_ok = True
    elif not webhook_secret and mock_ack:
        payment_ok = True
    elif stored_tok and body_token and secrets.compare_digest(stored_tok, body_token):
        payment_ok = True

    if not payment_ok:
        if webhook_secret:
            return Response(
                {
                    'error': (
                        'Invalid payment confirmation. Pass payment_secret, '
                        'or the payment_confirm_token from the order response.'
                    ),
                },
                status=status.HTTP_403_FORBIDDEN,
            )
        return Response(
            {
                'error': (
                    'Payment not confirmed. Send mock_payment_ack=true, '
                    'payment_confirm_token from the create-order response, '
                    'or set MOCK_PAYMENT_WEBHOOK_SECRET and pass payment_secret / X-Payment-Secret.'
                )
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    if order.user_id:
        if not request.user.is_authenticated or order.user_id != request.user.id:
            return Response({'error': 'Forbidden.'}, status=status.HTTP_403_FORBIDDEN)
    else:
        body_email = (request.data.get('guest_email') or '').strip().lower()
        order_email = (order.guest_email or '').strip().lower()
        if not body_email or body_email != order_email:
            return Response(
                {'error': 'guest_email must match this order.'},
                status=status.HTTP_403_FORBIDDEN,
            )

    try:
        with transaction.atomic():
            release_abandoned_carts()
            order = Order.objects.select_for_update().filter(pk=order_id, status='pending_payment').first()
            if not order:
                return Response(
                    {'error': 'Order not found or not awaiting payment.'},
                    status=status.HTTP_404_NOT_FOUND,
                )

            negotiated_offer = order.pending_offer
            ticket_ref = order.ticket

            if order.held_ticket_id and order.held_quantity:
                t = Ticket.objects.select_for_update().get(pk=order.held_ticket_id)
                if timezone.now() - order.created_at > timedelta(
                    minutes=PAYMENT_HOLD_MINUTES + 5
                ):
                    raise ValueError('checkout_expired')
                if (t.available_quantity or 0) <= 0:
                    t.status = 'sold'
                clear_cart_hold_fields(t)
                t.save(
                    update_fields=[
                        'status',
                        'available_quantity',
                        'reserved_at',
                        'locked_until',
                        'reserved_by',
                        'reservation_email',
                        'updated_at',
                    ]
                )
                ticket_ref = t
            else:
                tix = list(
                    Ticket.objects.select_for_update()
                    .filter(pk__in=(order.ticket_ids or []))
                    .order_by('pk')
                )
                if len(tix) != len(order.ticket_ids or []):
                    raise ValueError('ticket_mismatch')
                user_obj = order.user if order.user_id else None
                ge = (order.guest_email or '').strip()
                _verify_reservations_fresh(tix, user=user_obj, guest_email=ge)
                _finalize_group_sale_ticket_rows(order.ticket_ids)

            _finalize_offers_after_sale(
                ticket_ids=list(order.ticket_ids or []),
                winning_offer=negotiated_offer,
            )
            order.status = 'paid'
            order.payment_confirm_token = None
            order.save(update_fields=['status', 'payment_confirm_token', 'updated_at'])
            _apply_order_pricing_fields(
                order, negotiated_offer, ticket_ref, order.quantity, preserve_existing=True
            )
            from users.coupons import finalize_coupon_redemption

            finalize_coupon_redemption(order)
    except ValueError as e:
        msg = str(e)
        if msg == 'checkout_expired':
            return Response(
                {'error': 'Checkout session expired. Start again.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if msg == 'reservation_expired':
            return Response(
                {'error': 'Reservation expired. Start again.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(
            {'error': 'Cannot complete payment for this order.'},
            status=status.HTTP_400_BAD_REQUEST,
        )
    except PermissionDenied as e:
        return Response(
            {'error': getattr(e, 'detail', str(e))},
            status=status.HTTP_403_FORBIDDEN,
        )

    try:
        from .utils.emails import queue_paid_order_receipt_email

        queue_paid_order_receipt_email(order.pk, source='confirm_order_payment')
    except Exception:
        logger.error(
            'confirm_order_payment: receipt email dispatch crashed order_id=%s',
            order.pk,
            exc_info=True,
        )

    try:
        from .notifications import notify_seller_ticket_sold_escrow

        notify_seller_ticket_sold_escrow(order)
    except Exception:
        logger.error(
            'confirm_order_payment: seller escrow notification failed order_id=%s',
            order.pk,
            exc_info=True,
        )

    order.refresh_from_db()
    return Response(OrderSerializer(order, context={'request': request}).data)


@csrf_exempt
@api_view(['POST'])
@permission_classes([AllowAny])
@throttle_classes([CheckoutMutationScopedThrottle])
def payment_simulation(request):
    """
    Simulate payment processing (for development only).
    Pre-production: no PAN/Luhn validation here — the mock gateway always succeeds once amount checks pass.
    CRITICAL: Must handle listing_group_id like create_order does
    """
    blocked = shabbat_forbidden_response()
    if blocked is not None:
        return blocked

    if not settings.DEBUG:
        return Response({'detail': 'Not found.'}, status=status.HTTP_404_NOT_FOUND)

    ticket_id = request.data.get('ticket_id')
    amount = request.data.get('amount')
    
    if not ticket_id or not amount:
        return Response(
            {'error': 'ticket_id and amount are required'},
            status=status.HTTP_400_BAD_REQUEST
        )
    
    # Get listing_group_id if provided (for grouped tickets)
    listing_group_id = request.data.get('listing_group_id')
    
    # Get quantity from request (default to 1 if not provided)
    quantity = int(request.data.get('quantity', 1))
    
    if quantity < 1:
        return Response(
            {'error': 'Quantity must be at least 1'},
            status=status.HTTP_400_BAD_REQUEST
        )
    
    # CRITICAL: Use transaction.atomic + select_for_update to prevent race conditions
    with transaction.atomic():
        # If listing_group_id is provided, check availability in the group (not just the single ticket)
        if listing_group_id:
            logger.debug(f"payment_simulation - Listing Group ID provided: {listing_group_id}, Quantity: {quantity}")
            try:
                from django.db.models import Q
                if request.user.is_authenticated:
                    available_query = Q(
                        listing_group_id=listing_group_id
                    ) & (
                        Q(status='active') |
                        Q(status='reserved', reserved_by=request.user)
                    )
                else:
                    available_query = Q(
                        listing_group_id=listing_group_id,
                        status='active'
                    )
                # Lock rows by evaluating to list (NOT .count() - select_for_update + count causes NotSupportedError)
                locked_tickets = list(Ticket.objects.filter(available_query).select_for_update().order_by('id'))
                available_tickets_count = len(locked_tickets)
                if not locked_tickets:
                    return Response(
                        {'error': 'Ticket group not found'},
                        status=status.HTTP_404_NOT_FOUND
                    )
                logger.debug(f"payment_simulation - Available tickets in group: {available_tickets_count}, Requested: {quantity}")
                if available_tickets_count < quantity:
                    return Response(
                        {'error': f'Invalid quantity. Available in group: {available_tickets_count}, Requested: {quantity}'},
                        status=status.HTTP_400_BAD_REQUEST
                    )
                ticket = locked_tickets[0]
                logger.debug(f"payment_simulation - Using reference ticket {ticket.id} for price calculation")
            except Exception:
                logger.exception("payment_simulation: group processing failed")
                return Response(
                    {'error': 'לא ניתן לעבד את התשלום כרגע. נסו שוב בעוד רגע.'},
                    status=status.HTTP_500_INTERNAL_SERVER_ERROR
                )
        else:
            # Single ticket purchase (backward compatibility)
            try:
                ticket = Ticket.objects.select_for_update().get(id=ticket_id)
            except Ticket.DoesNotExist:
                return Response(
                    {'error': 'Ticket not found'},
                    status=status.HTTP_404_NOT_FOUND
                )

            taken_resp = assert_ticket_not_taken(ticket)
            if taken_resp is not None:
                return taken_resp

            # Re-verify: ticket was just sold to someone else
            if ticket.status not in ['active', 'reserved']:
                return Response(
                    {'error': 'Ticket was just sold. Please refresh and try another listing.'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            if quantity > (ticket.available_quantity or 1):
                return Response(
                    {'error': f'Invalid quantity. Available: {ticket.available_quantity or 1}'},
                    status=status.HTTP_400_BAD_REQUEST
                )

    # Block purchases for past events
    if _is_event_past(ticket):
        return Response(
            {'error': 'This event has already passed.'},
            status=status.HTTP_400_BAD_REQUEST
        )

    offer_id = request.data.get('offer_id')
    is_negotiated = False
    if offer_id not in (None, '', []):
        try:
            oid = int(offer_id)
        except (TypeError, ValueError):
            return Response({'error': 'Invalid offer_id.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            if request.user.is_authenticated:
                offer = Offer.objects.get(id=oid, buyer=request.user, status='accepted')
            else:
                ge = (
                    (request.data.get('guest_email') or request.data.get('email') or '')
                    .strip()
                    .lower()
                )
                offer = Offer.objects.get(id=oid, status='accepted')
                be = (offer.buyer.email or '').strip().lower()
                if not ge or not be or ge != be:
                    return Response(
                        {
                            'error': 'guest_email is required and must match the registered buyer for this offer.',
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )

            is_negotiated = True
            base_dec, fee_dec, total_dec = buyer_charge_from_base_amount(offer.amount)
            logger.debug(
                f"Payment simulation: Negotiated offer {oid}, "
                f"base={base_dec}, expected_total={total_dec}"
            )
        except Offer.DoesNotExist:
            return Response(
                {'error': 'Invalid or ineligible offer for payment simulation.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
    
    if not is_negotiated:
        base_dec, fee_dec, total_dec = list_price_checkout_amounts(ticket.asking_price, quantity)
    
    amount_dec = decimal_money(amount)
    if not payment_amounts_match(amount_dec, total_dec):
        return Response(
            {
                'error': (
                    f'Amount does not match {"negotiated offer" if is_negotiated else "ticket"} price. '
                    f'Expected: {total_dec:.2f}, Got: {amount}'
                )
            },
            status=status.HTTP_400_BAD_REQUEST,
        )
    
    # Simulate payment processing (always succeeds in dev)
    # In production, this would call the actual payment gateway
    return Response({
        'success': True,
        'payment_id': f'PAY_{ticket_id}_{request.data.get("timestamp", "")}',
        'message': 'Payment processed successfully',
        'base_price': float(base_dec),
        'ticket_price': float(base_dec),
        'service_fee': float(fee_dec),
        'platform_fee': float(fee_dec),
        'total_amount': float(total_dec),
        'total_to_pay': float(total_dec),
        'is_negotiated': is_negotiated
    }, status=status.HTTP_200_OK)


@csrf_exempt
@api_view(['POST'])
@permission_classes([AllowAny])
@throttle_classes([CheckoutMutationScopedThrottle])
def guest_checkout(request):
    """
    Create order for guest (non-authenticated) user after payment
    """
    blocked = shabbat_forbidden_response()
    if blocked is not None:
        return blocked

    offer_id = request.data.get('offer_id')
    negotiated_offer = None
    if offer_id not in (None, '', []):
        if not request.user.is_authenticated:
            return Response({'error': HE_OFFER_LOGIN_REQUIRED}, status=status.HTTP_401_UNAUTHORIZED)
        try:
            oid = int(offer_id)
        except (TypeError, ValueError):
            return Response({'error': 'Invalid offer_id.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            negotiated_offer = Offer.objects.get(id=oid)
        except Offer.DoesNotExist:
            return Response(
                {'error': 'Invalid or ineligible offer for checkout.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if negotiated_offer.status == 'completed':
            return Response(
                {'error': HE_OFFER_ALREADY_CONSUMED},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if negotiated_offer.status != 'accepted':
            if Ticket.objects.filter(pk=negotiated_offer.ticket_id, status='sold').exists():
                return Response(
                    {'error': HE_TICKET_ALREADY_SOLD},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            return Response(
                {'error': 'Invalid or ineligible offer for checkout.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        logger.debug(f"Guest checkout: Negotiated offer found: ID={oid}, Amount={negotiated_offer.amount}")

    serializer = GuestCheckoutSerializer(data=request.data)
    if serializer.is_valid():
        order_data = serializer.validated_data
        ticket_id = order_data.get('ticket_id')
        guest_email_raw = (order_data.get('guest_email') or '').strip()
        cart_token = (request.data.get('cart_token') or order_data.get('cart_token') or '').strip()

        if negotiated_offer and not _guest_offer_email_matches(negotiated_offer, guest_email_raw):
            return Response(
                {'error': 'Guest email must match the registered buyer who made this offer.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        if negotiated_offer:
            if not negotiated_offer.accepted_at or not negotiated_offer.checkout_expires_at:
                return Response(
                    {'error': 'Invalid or ineligible offer for checkout (offer was not properly accepted).'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            coupon_code_early = (order_data.get('coupon_code') or '').strip()
            from users.coupons import CouponError as _CouponErrorEarly
            try:
                breakdown = _checkout_expected_breakdown(
                    ticket=negotiated_offer.ticket,
                    order_quantity=int(order_data.get('quantity', 1) or 1),
                    negotiated_offer=negotiated_offer,
                    coupon_code=coupon_code_early,
                )
                expected_total = breakdown['total_to_pay']
            except _CouponErrorEarly as ce:
                return Response(
                    {'error': ce.message, 'code': ce.code},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            received_total = decimal_money(order_data.get('total_amount', 0))
            if not payment_amounts_match(received_total, expected_total):
                return _checkout_amount_mismatch_response(received_total, breakdown)
        
        if not ticket_id:
            return Response(
                {'error': 'ticket_id is required'},
                status=status.HTTP_400_BAD_REQUEST
            )

        listing_group_id = order_data.get('listing_group_id') or request.data.get('listing_group_id')

        # Get quantity from request (default to 1 if not provided)
        order_quantity = int(order_data.get('quantity', 1))
        if negotiated_offer is not None:
            order_quantity = int(negotiated_offer.quantity or 1)
            if not listing_group_id:
                listing_group_id = _listing_group_id_for_offer(negotiated_offer)
        
        # Prevent negative inventory: Validate quantity doesn't exceed available
        if order_quantity < 1:
            return Response(
                {'error': 'Quantity must be at least 1'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # CRITICAL: Use transaction.atomic + select_for_update to prevent double-selling (race conditions)
        with transaction.atomic():
            if negotiated_offer is not None:
                locked_offer = (
                    Offer.objects.select_for_update()
                    .filter(id=negotiated_offer.id, status='accepted')
                    .first()
                )
                if not locked_offer:
                    return Response(
                        {'error': 'Invalid or ineligible offer for checkout.'},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                if timezone.now() > locked_offer.checkout_expires_at:
                    locked_offer.status = 'expired'
                    locked_offer.save(update_fields=['status', 'updated_at'])
                    return Response(
                        {
                            'error': 'הצעה זו פגה. חלון הרכישה לאחר אישור הסתיים — בקשו הצעה חדשה מהמוכר.',
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                negotiated_offer = locked_offer
            release_abandoned_carts()
            # If listing_group_id is provided, IGNORE the specific ticket_id and find any active tickets in the group
            if listing_group_id:
                # CRITICAL: When listing_group_id is provided, IGNORE the specific ticket_id status
                # Find ANY active tickets from the group, regardless of which ticket_id was sent
                try:
                    # Get a reference ticket to get the price and seller (any ticket from the group will do)
                    reference_ticket = Ticket.objects.filter(
                        listing_group_id=listing_group_id
                    ).first()

                    if not reference_ticket:
                        transaction.set_rollback(True)  # undo any stock hold made in this block
                        return Response(
                            {'error': 'Ticket group not found'},
                            status=status.HTTP_404_NOT_FOUND
                        )

                    if _is_event_past(reference_ticket):
                        transaction.set_rollback(True)  # undo any stock hold made in this block
                        return Response(
                            {'error': 'This event has already passed.'},
                            status=status.HTTP_400_BAD_REQUEST
                        )

                    has_purchasable = Ticket.objects.filter(
                        listing_group_id=listing_group_id,
                        status='active',
                        available_quantity__gt=0,
                    ).exists()
                    if not has_purchasable and Ticket.objects.filter(
                        listing_group_id=listing_group_id,
                        status=TICKET_STATUS_TAKEN,
                    ).exists():
                        return assert_ticket_not_taken(
                            Ticket.objects.filter(
                                listing_group_id=listing_group_id,
                                status=TICKET_STATUS_TAKEN,
                            ).first()
                        )

                    logger.debug(f"Guest checkout - IGNORING ticket_id {ticket_id}, looking for active tickets in group {listing_group_id}")

                    # Find all available tickets in the same listing group
                    available_tickets_query = Ticket.objects.filter(
                        listing_group_id=listing_group_id,
                        status__in=['active', 'reserved']
                    )
                    available_count = available_tickets_query.count()

                    # Enforce split logic for grouped listings based on split_type
                    split_type_raw = (reference_ticket.split_type or '').strip()
                    split_type_norm = split_type_raw.lower()
                    if split_type_norm in ['כל כמות', 'any']:
                        split_key = 'any'
                    elif split_type_norm in ['זוגות בלבד', 'pairs']:
                        split_key = 'pairs'
                    elif split_type_norm in ['מכור הכל יחד', 'all']:
                        split_key = 'all'
                    else:
                        split_key = 'any'
                    if split_key == 'all' and order_quantity != available_count:
                        transaction.set_rollback(True)  # undo any stock hold made in this block
                        return Response(
                            {'error': 'You must buy all tickets together'},
                            status=status.HTTP_400_BAD_REQUEST
                        )
                    if split_key == 'pairs' and order_quantity % 2 != 0:
                        transaction.set_rollback(True)  # undo any stock hold made in this block
                        return Response(
                            {'error': 'Tickets can only be bought in pairs'},
                            status=status.HTTP_400_BAD_REQUEST
                        )
                    if available_count < order_quantity:
                        transaction.set_rollback(True)  # undo any stock hold made in this block
                        return Response(
                            {'error': f'Not enough tickets available in this listing. Available: {available_count}, Requested: {order_quantity}'},
                            status=status.HTTP_400_BAD_REQUEST
                        )

                    # CRITICAL: select_for_update() locks rows to prevent double-selling
                    active_tickets = list(available_tickets_query.filter(status='active').select_for_update().order_by('id')[:order_quantity])
                    remaining_needed = order_quantity - len(active_tickets)
                    if remaining_needed > 0:
                        guest_email = order_data.get('guest_email', '').strip()
                        ident_q = anonymous_reservation_email_q(
                            guest_email=guest_email,
                            cart_token=cart_token,
                        )
                        reserved_tickets = list(
                            available_tickets_query.filter(status='reserved')
                            .filter(ident_q)
                            .select_for_update()
                            .order_by('id')[:remaining_needed]
                        )
                        available_tickets = active_tickets + reserved_tickets
                    else:
                        available_tickets = active_tickets
                    if len(available_tickets) < order_quantity:
                        transaction.set_rollback(True)  # undo any stock hold made in this block
                        return Response(
                            {'error': f'Not enough tickets available. Found {len(available_tickets)}, Requested: {order_quantity}'},
                            status=status.HTTP_400_BAD_REQUEST
                        )
                    for t in available_tickets:
                        if t.status not in ['active', 'reserved']:
                            transaction.set_rollback(True)  # undo any stock hold made in this block
                            return Response(
                                {'error': 'This ticket was just sold to someone else.'},
                                status=status.HTTP_400_BAD_REQUEST
                            )
                    ticket_ids = [t.id for t in available_tickets]
                    ge = (order_data.get('guest_email') or '').strip()
                    try:
                        _reserve_rows_for_pending_checkout(
                            available_tickets, user=None, guest_email=ge, cart_token=cart_token
                        )
                    except PermissionDenied as e:
                        transaction.set_rollback(True)
                        return Response(
                            {'error': getattr(e, 'detail', str(e))},
                            status=status.HTTP_403_FORBIDDEN,
                        )
                    except ValueError:
                        transaction.set_rollback(True)
                        return Response(
                            {'error': 'Ticket is no longer available.'},
                            status=status.HTTP_400_BAD_REQUEST,
                        )
                    ticket = available_tickets[0]
                except Ticket.DoesNotExist:
                    transaction.set_rollback(True)  # undo any stock hold made in this block
                    return Response(
                        {'error': 'Ticket group not found'},
                        status=status.HTTP_404_NOT_FOUND
                    )
                except Exception:
                    logger.exception("guest_checkout: group purchase processing failed")
                    transaction.set_rollback(True)  # undo any stock hold made in this block
                    return Response(
                        {'error': 'לא ניתן להשלים את הרכישה כרגע. נסו שוב בעוד רגע.'},
                        status=status.HTTP_500_INTERNAL_SERVER_ERROR
                    )
            else:
                # Single ticket purchase (backward compatibility)
                try:
                    ticket = Ticket.objects.select_for_update().get(id=ticket_id)
                except Ticket.DoesNotExist:
                    transaction.set_rollback(True)  # undo any stock hold made in this block
                    return Response(
                        {'error': 'Ticket not found'},
                        status=status.HTTP_404_NOT_FOUND
                    )

                _sync_expired_cart_reservation(ticket)
                ticket.refresh_from_db()
                if ticket.status == 'reserved':
                    ge = (order_data.get('guest_email') or '').strip()
                    if ticket.reservation_email and not anonymous_reservation_matches(
                        ticket.reservation_email,
                        guest_email=ge,
                        cart_token=cart_token,
                    ):
                        transaction.set_rollback(True)  # undo any stock hold made in this block
                        return Response(
                            {'error': 'This ticket is reserved for another checkout session.'},
                            status=status.HTTP_400_BAD_REQUEST,
                        )

                if _is_event_past(ticket):
                    transaction.set_rollback(True)  # undo any stock hold made in this block
                    return Response(
                        {'error': 'This event has already passed.'},
                        status=status.HTTP_400_BAD_REQUEST
                    )

                # Enforce split logic for single-ticket listings (legacy path)
                split_type_raw = (ticket.split_type or '').strip()
                split_type_norm = split_type_raw.lower()

                if split_type_norm in ['כל כמות', 'any']:
                    split_key = 'any'
                elif split_type_norm in ['זוגות בלבד', 'pairs']:
                    split_key = 'pairs'
                elif split_type_norm in ['מכור הכל יחד', 'all']:
                    split_key = 'all'
                else:
                    split_key = 'any'

                if split_key == 'all' and order_quantity != (ticket.available_quantity or 1):
                    transaction.set_rollback(True)  # undo any stock hold made in this block
                    return Response(
                        {'error': 'You must buy all tickets together'},
                        status=status.HTTP_400_BAD_REQUEST
                    )

                if split_key == 'pairs' and order_quantity % 2 != 0:
                    transaction.set_rollback(True)  # undo any stock hold made in this block
                    return Response(
                        {'error': 'Tickets can only be bought in pairs'},
                        status=status.HTTP_400_BAD_REQUEST
                    )

                taken_resp = assert_ticket_not_taken(ticket)
                if taken_resp is not None:
                    return taken_resp

                # Check if ticket is still available (only for single ticket purchases)
                if ticket.status not in ['active', 'reserved']:
                    transaction.set_rollback(True)  # undo any stock hold made in this block
                    return Response(
                        {'error': 'Ticket is no longer available'},
                        status=status.HTTP_400_BAD_REQUEST
                    )

                if order_quantity > (ticket.available_quantity or 1):
                    transaction.set_rollback(True)  # undo any stock hold made in this block
                    return Response(
                        {'error': f'Not enough tickets available. Available: {ticket.available_quantity or 1}, Requested: {order_quantity}'},
                        status=status.HTTP_400_BAD_REQUEST
                    )

                ge = (order_data.get('guest_email') or '').strip()
                held_qty = 0
                if order_quantity == 1:
                    try:
                        _reserve_rows_for_pending_checkout(
                            [ticket], user=None, guest_email=ge, cart_token=cart_token
                        )
                    except PermissionDenied as e:
                        transaction.set_rollback(True)  # undo any stock hold made in this block
                        return Response(
                            {'error': getattr(e, 'detail', str(e))},
                            status=status.HTTP_403_FORBIDDEN,
                        )
                    except ValueError:
                        transaction.set_rollback(True)  # undo any stock hold made in this block
                        return Response(
                            {'error': 'Ticket is no longer available.'},
                            status=status.HTTP_400_BAD_REQUEST,
                        )
                    ticket_ids = [ticket.id]
                else:
                    ticket.available_quantity -= order_quantity
                    held_qty = order_quantity
                    ticket.reserved_by = None
                    ticket.reservation_email = ge or None
                    if ticket.available_quantity <= 0:
                        ticket.available_quantity = 0
                        ticket.status = 'reserved'
                        stamp_cart_hold(ticket)
                        stamp_payment_hold(ticket)
                    else:
                        ticket.status = 'active'
                    ticket.save()
                    ticket_ids = [ticket.id]

            if negotiated_offer:
                if int(negotiated_offer.quantity or 1) != int(order_quantity):
                    transaction.set_rollback(True)  # undo any stock hold made in this block
                    return Response(
                        {'error': 'Order quantity must match the accepted offer.'},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                if listing_group_id:
                    og = negotiated_offer.ticket.listing_group_id
                    if str(og or '') != str(listing_group_id):
                        transaction.set_rollback(True)  # undo any stock hold made in this block
                        return Response(
                            {'error': 'Offer does not apply to this listing.'},
                            status=status.HTTP_400_BAD_REQUEST,
                        )
                else:
                    if int(negotiated_offer.ticket_id) != int(ticket_id):
                        transaction.set_rollback(True)  # undo any stock hold made in this block
                        return Response(
                            {'error': 'Offer does not apply to this ticket.'},
                            status=status.HTTP_400_BAD_REQUEST,
                        )

            # SECURITY: Never trust client total for buy-now — must match server-computed checkout total.
            coupon_code = (order_data.get('coupon_code') or '').strip()
            from users.coupons import CouponError
            try:
                breakdown = _checkout_expected_breakdown(
                    ticket=ticket,
                    order_quantity=order_quantity,
                    negotiated_offer=negotiated_offer,
                    coupon_code=coupon_code,
                )
                server_total = breakdown['total_to_pay']
            except CouponError as ce:
                transaction.set_rollback(True)  # undo any stock hold made in this block
                return Response(
                    {'error': ce.message, 'code': ce.code},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if not negotiated_offer:
                sent_total = decimal_money(order_data.get('total_amount', 0))
                if not payment_amounts_match(sent_total, server_total):
                    transaction.set_rollback(True)  # undo any stock hold made in this block
                    return _checkout_amount_mismatch_response(sent_total, breakdown)

            event_name = order_data.get('event_name', ticket.event_name)

            from users.currency import iso4217_for_ticket_listing

            order_cur = (
                negotiated_offer.currency
                if negotiated_offer and getattr(negotiated_offer, 'currency', None)
                else iso4217_for_ticket_listing(ticket)
            )
            existing_order = _find_existing_pending_checkout(
                ticket_ids=ticket_ids,
                quantity=order_quantity,
                guest_email=order_data.get('guest_email', ''),
            )
            if existing_order:
                # Matching by email alone must not hand out payment/access tokens: the caller
                # has to prove it owns that pending order (token issued to the original browser).
                if _guest_proves_pending_order_ownership(request, existing_order):
                    owned_response = _order_pending_checkout_response(
                        existing_order, request, extend_hold=False,
                    )
                    transaction.set_rollback(True)  # no second stock decrement / hold change
                    return owned_response
                transaction.set_rollback(True)
                return Response(
                    {
                        'error': HE_GUEST_PENDING_ORDER_EXISTS,
                        'code': 'guest_pending_order_exists',
                    },
                    status=status.HTTP_409_CONFLICT,
                )
            order = Order.objects.create(
                guest_email=order_data['guest_email'],
                guest_phone=order_data['guest_phone'],
                guest_first_name=order_data.get('guest_first_name') or '',
                guest_last_name=order_data.get('guest_last_name') or '',
                ticket=ticket,
                total_amount=server_total,
                currency=order_cur,
                quantity=order_quantity,
                event_name=event_name,
                status='pending_payment',
                payment_deadline=payment_hold_expires_at(),
                ticket_ids=ticket_ids,
                pending_offer=negotiated_offer,
                held_ticket=(ticket if (not listing_group_id and order_quantity > 1) else None),
                held_quantity=(held_qty if (not listing_group_id and order_quantity > 1) else 0),
                payment_confirm_token=secrets.token_urlsafe(32),
                agreed_to_marketing=bool(order_data.get('agreed_to_marketing')),
            )
            if order.agreed_to_marketing:
                from users.consent import persist_user_marketing_opt_in

                persist_user_marketing_opt_in(email=order_data.get('guest_email'), request=request)
            if coupon_code:
                try:
                    _maybe_claim_coupon_on_order(
                        order,
                        coupon_code=coupon_code,
                        guest_email=order_data.get('guest_email', ''),
                        ticket=ticket,
                        order_quantity=order_quantity,
                        negotiated_offer=negotiated_offer,
                    )
                except ValueError as ve:
                    msg = str(ve)
                    if msg.startswith('coupon:'):
                        transaction.set_rollback(True)
                        parts = msg.split(':', 2)
                        return Response(
                            {
                                'error': parts[2] if len(parts) > 2 else msg,
                                'code': parts[1] if len(parts) > 1 else 'coupon',
                            },
                            status=status.HTTP_400_BAD_REQUEST,
                        )
                    raise

            _apply_order_pricing_fields(order, negotiated_offer, ticket, order_quantity)

        order.refresh_from_db()
        return _order_pending_checkout_response(order, request)
    return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


HE_PDF_ACTIVE_CONTENT = 'קובץ ה-PDF מכיל תוכן פעיל ולא ניתן להעלות אותו'
# Only uncompressed action dictionaries (/S /JavaScript, /S /Launch): a bare 3-byte '/JS' turns up
# by chance inside compressed image/font streams and would reject real tickets. Hidden actions
# are caught by the structural pass below.
_PDF_ACTIVE_RAW_RE = re.compile(rb'/S\s*/(?:JavaScript|Launch)(?![A-Za-z0-9])')
_PDF_ACTIVE_ACTION_TYPES = ('/JavaScript', '/Launch')
_PDF_ACTIVE_MAX_PAGES_SCANNED = 20


def _pdf_has_active_content(uploaded_file) -> bool:
    """
    True if a PDF carries JavaScript / Launch actions. Cheap: raw-byte scan (catches plain
    names) plus a structural pass over the catalog and the first pages (catches actions
    hidden in compressed object streams). Unparseable files are left to later validation.
    """
    uploaded_file.seek(0)
    data = uploaded_file.read()
    uploaded_file.seek(0)
    if not data.startswith(b'%PDF'):
        return False
    if _PDF_ACTIVE_RAW_RE.search(data):
        return True
    try:
        reader = PdfReader(io.BytesIO(data))
        root = reader.trailer['/Root']

        def _is_active(action) -> bool:
            action = action.get_object() if hasattr(action, 'get_object') else action
            if not hasattr(action, 'get'):
                return False
            if action.get('/S') in _PDF_ACTIVE_ACTION_TYPES or '/JS' in action:
                return True
            nxt = action.get('/Next')
            if nxt is not None:
                nxt = nxt.get_object() if hasattr(nxt, 'get_object') else nxt
                items = nxt if isinstance(nxt, list) else [nxt]
                return any(_is_active(i) for i in items)
            return False

        if '/OpenAction' in root and _is_active(root['/OpenAction']):
            return True
        names = root.get('/Names')
        if names is not None and '/JavaScript' in names.get_object():
            return True
        aa = root.get('/AA')
        if aa is not None and any(_is_active(v) for v in aa.get_object().values()):
            return True
        for page in reader.pages[:_PDF_ACTIVE_MAX_PAGES_SCANNED]:
            paa = page.get('/AA')
            if paa is not None and any(_is_active(v) for v in paa.get_object().values()):
                return True
            for annot in page.get('/Annots') or []:
                annot = annot.get_object()
                if '/A' in annot and _is_active(annot['/A']):
                    return True
    except Exception:
        return False
    return False


def _validate_ticket_upload_files(files, relax_pdf=False):
    """
    SECURITY: size, MIME / magic bytes and extension checks for ticket / receipt uploads.
    Returns a 400 Response on the first invalid file, else None.
    """
    MAX_PDF_SIZE = 5 * 1024 * 1024  # 5MB
    for pdf_file in files:
        # Size limit
        pdf_file.seek(0, 2)
        file_size = pdf_file.tell()
        pdf_file.seek(0)
        if file_size > MAX_PDF_SIZE:
            return Response(
                {'error': f'קובץ גדול מדי. הגודל המקסימלי הוא 5MB. הקובץ שלך: {file_size // (1024*1024)}MB.'},
                status=status.HTTP_400_BAD_REQUEST
            )
        # MIME + %PDF header (no keyword/text scanning — structure only)
        content_type = getattr(pdf_file, 'content_type', '') or ''
        if not _upload_mime_allowed(pdf_file, relax_pdf):
            return Response(
                {
                    'error': (
                        f'סוג קובץ לא חוקי (נדרש PDF, JPG או PNG תקף). התקבל: {content_type or "לא ידוע"}'
                    )
                },
                status=status.HTTP_400_BAD_REQUEST
            )
        # Extension
        name = getattr(pdf_file, 'name', '') or ''
        lower = name.lower()
        allowed_ext = ('.pdf', '.jpg', '.jpeg', '.png')
        if not any(lower.endswith(ext) for ext in allowed_ext):
            return Response(
                {
                    'error': (
                        f'סיומת לא נתמכת. השתמש ב-.pdf, .jpg, .jpeg או .png. התקבל: {name or "ללא שם"}'
                    )
                },
                status=status.HTTP_400_BAD_REQUEST
            )
        if _pdf_has_active_content(pdf_file):
            return Response({'error': HE_PDF_ACTIVE_CONTENT}, status=status.HTTP_400_BAD_REQUEST)
    return None


def _ticket_has_live_order(ticket):
    """True when a pending / paid / completed order references this ticket row."""
    live = Order.objects.filter(
        status__in=('pending_payment', 'pending', 'paid', 'completed', 'needs_refund'),
    )
    if live.filter(Q(ticket_id=ticket.pk) | Q(held_ticket_id=ticket.pk)).exists():
        return True
    from django.db import connection

    if connection.vendor == 'postgresql':
        return live.filter(ticket_ids__contains=[ticket.pk]).exists()
    # SQLite (tests): JSON containment lookup unsupported
    return any(ticket.pk in (ids or []) for ids in live.values_list('ticket_ids', flat=True))


class TicketViewSet(viewsets.ModelViewSet):
    """
    ViewSet for Ticket model.
    CSRF: not forced at dispatch (DRF default). Reserve/release must work for guests on mobile
    when third-party cookies are blocked; auth is JWT Bearer + optional cookie. Upload/create still
    requires authenticated seller.
    """
    queryset = Ticket.objects.all()
    permission_classes = [IsAuthenticatedOrReadOnly]
    parser_classes = (MultiPartParser, FormParser, JSONParser)
    
    def get_serializer_class(self):
        if self.action == 'list':
            return TicketListSerializer
        return TicketSerializer

    def get_permissions(self):
        if self.action in ('reserve', 'release_reservation', 'unlock'):
            return [AllowAny()]
        return super().get_permissions()
    
    def get_queryset(self):
        from django.db.models import Q
        if getattr(self, 'action', None) in ('download_pdf', 'download_receipt'):
            # Receipt-email downloads must see sold / paid_out / reserved rows.
            return Ticket.objects.all()
        # Lazy cart abandonment cleanup (at most once per 30s)
        from django.core.cache import cache
        try:
            should_release = cache.add('release_abandoned_carts_lock', 1, 30)
        except Exception:  # cache backend down: keep old behaviour
            should_release = True
        if should_release:
            release_abandoned_carts()
        now = timezone.now()
        # Only return tickets for upcoming events (event.date >= now or legacy event_date >= now)
        upcoming_filter = (
            Q(event__date__gte=now) |
            Q(event__isnull=True, event_date__gte=now) |
            Q(event__isnull=True, event_date__isnull=True)
        )
        queryset = ticket_queryset_defer_event_rollout_columns(
            Ticket.objects.filter(marketplace_listing_status_q())
            .filter(upcoming_filter)
            .select_related(*TICKET_CATALOG_SELECT_RELATED)
        )
        
        # For authenticated users, also show their own tickets (for sellers to manage) - same upcoming filter
        if self.request.user.is_authenticated:
            user_tickets = ticket_queryset_defer_event_rollout_columns(
                Ticket.objects.filter(seller=self.request.user)
                .filter(upcoming_filter)
                .select_related(*TICKET_CATALOG_SELECT_RELATED)
            )
            queryset = queryset | user_tickets
        
        return queryset.distinct().order_by('-created_at')

    def get_object(self):
        if getattr(self, 'action', None) in ('download_pdf', 'download_receipt'):
            lookup_url_kwarg = self.lookup_url_kwarg or self.lookup_field
            lookup_value = self.kwargs.get(lookup_url_kwarg)
            obj = Ticket.objects.filter(pk=lookup_value).first()
            if obj is None:
                raise Http404
            return obj
        return super().get_object()

    def get_throttles(self):
        if getattr(self, 'action', None) in ('list', 'retrieve'):
            return [PublicCatalogScopedThrottle()]
        return super().get_throttles()
    
    def create(self, request, *args, **kwargs):
        """
        Override create to handle multiple PDF files - create one Ticket per PDF
        """
        if not request.user.is_authenticated:
            raise PermissionDenied("Authentication required to create tickets.")
        ensure_listing_seller_role(request.user)

        def _safe_int(value, default=0):
            try:
                return int(value)
            except (TypeError, ValueError):
                return default

        # Extract PDF files from request
        pdf_files = []
        pdf_files_count = max(0, min(_safe_int(request.data.get('pdf_files_count', 0), 0), 10))
        
        # Collect all PDF files (pdf_file_0, pdf_file_1, etc.)
        for i in range(pdf_files_count):
            pdf_key = f'pdf_file_{i}'
            if pdf_key in request.FILES:
                pdf_files.append(request.FILES[pdf_key])
        
        # If no PDF files found in numbered format, check for single pdf_file (backward compatibility)
        if not pdf_files and 'pdf_file' in request.FILES:
            pdf_files = [request.FILES['pdf_file']]
            pdf_files_count = 1
        
        available_quantity = max(1, min(10, _safe_int(request.data.get('available_quantity', 1), 1)))
        # Never honor the relax flag outside DEBUG — production must keep magic+MIME checks.
        relax_pdf = bool(getattr(settings, 'RELAX_PDF_UPLOAD_VALIDATION', False)) and bool(
            settings.DEBUG
        )

        # AUTO-SPLIT MODE: 1 multi-page PDF for N tickets (images cannot be split)
        is_auto_split_mode = len(pdf_files) == 1 and available_quantity > 1
        if is_auto_split_mode and not _uploaded_file_head_is_pdf(pdf_files[0]):
            return Response(
                {
                    'error': (
                        'למספר כרטיסים נדרש קובץ PDF עם עמוד נפרד לכל כרטיס, או העלה קובץ נפרד '
                        '(PDF או תמונה) לכל כרטיס.'
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        if is_auto_split_mode:
            single_pdf = pdf_files[0]
            try:
                reader = _pdf_reader_for_upload(single_pdf, relax_pdf)
                page_count = len(reader.pages)
            except Exception as e:
                if relax_pdf:
                    # Testing: cannot split — store whole file as a single-ticket listing
                    is_auto_split_mode = False
                    available_quantity = 1
                else:
                    logger.warning('PDF read failed during ticket create: %s', e, exc_info=True)
                    err = 'לא ניתן לקרוא את קובץ ה-PDF. ייתכן שהקובץ פגום או מוגן בסיסמה.'
                    if settings.DEBUG:
                        err = f'{err} ({str(e)})'
                    return Response(
                        {'error': err},
                        status=status.HTTP_400_BAD_REQUEST
                    )
            if is_auto_split_mode and page_count != available_quantity:
                if relax_pdf:
                    is_auto_split_mode = False
                    available_quantity = 1
                else:
                    return Response(
                        {'error': 'מספר העמודים בקובץ לא תואם למספר הכרטיסים שהצהרת עליהם. אנא העלה קובץ שבו כל עמוד מכיל כרטיס אחד בלבד.'},
                        status=status.HTTP_400_BAD_REQUEST
                    )
        elif len(pdf_files) != available_quantity:
            return Response(
                {'error': f'Number of PDF files ({len(pdf_files)}) must match quantity ({available_quantity}). Each ticket requires its own unique PDF file.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        if not pdf_files:
            return Response(
                {'error': 'At least one ticket file (PDF or image) is required.'},
                status=status.HTTP_400_BAD_REQUEST
            )
        
        # Block uploading tickets for past events
        event_id = request.data.get('event') or request.data.get('event_id')
        if event_id:
            try:
                evt = event_queryset_defer_rollout_columns(Event.objects.all()).get(pk=event_id)
                if evt.date < timezone.now():
                    return Response(
                        {'error': 'This event has already passed. You cannot upload tickets for past events.'},
                        status=status.HTTP_400_BAD_REQUEST
                    )
            except Event.DoesNotExist:
                pass  # Serializer will validate event exists
        
        # SECURITY: File validation - size, MIME type, magic bytes, and extension
        upload_error = _validate_ticket_upload_files(pdf_files, relax_pdf)
        if upload_error is not None:
            return upload_error

        # Validate all PDFs are unique (no duplicate filenames)
        pdf_filenames = [f.name for f in pdf_files]
        if len(pdf_filenames) != len(set(pdf_filenames)):
            return Response(
                {'error': 'Each ticket must have a unique file. Duplicate files are not allowed.'},
                status=status.HTTP_400_BAD_REQUEST
            )
        
        # Seating is optional (standing / grass / GA). Quantity + price + files are enough.
        # If the seller *does* fill row+seat, combinations must stay unique.
        seat_data_list = []
        for i in range(available_quantity):
            row_key = f'row_number_{i}'
            seat_key = f'seat_number_{i}'
            row_number = (request.data.get(row_key) or request.data.get('row') or '').strip()
            seat_number = (request.data.get(seat_key) or '').strip()
            seat_data_list.append({
                'row_number': row_number,
                'seat_number': seat_number,
            })

        filled_seats = [
            (s['row_number'], s['seat_number'])
            for s in seat_data_list
            if s['row_number'] or s['seat_number']
        ]
        if filled_seats and len(filled_seats) != len(set(filled_seats)):
            return Response(
                {'error': 'כל כרטיס חייב להיות עם שורה וכיסא ייחודיים. לא ניתן להשתמש באותו שורה וכיסא פעמיים.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        
        # Create base data dict (without pdf_file / receipt bytes — receipt injected per row below)
        base_data = {}
        _skip_data_keys = {'pdf_files_count', 'receipt_file', 'il_legal_declaration'}
        for key, value in request.data.items():
            if key.startswith('pdf_file') or key in _skip_data_keys:
                continue
            base_data[key] = value

        receipt_upload = request.FILES.get('receipt_file')
        receipt_dup = None
        if receipt_upload:
            from users.secure_ticket_storage import validate_receipt_upload

            receipt_error = validate_receipt_upload(receipt_upload)
            if receipt_error:
                return Response({'error': receipt_error}, status=status.HTTP_400_BAD_REQUEST)
            receipt_upload.seek(0)
            receipt_dup = (receipt_upload.read(), getattr(receipt_upload, 'name', 'receipt') or 'receipt')
            receipt_upload.seek(0)

        import os

        from users.secure_ticket_storage import random_ticket_storage_name

        # Generate listing_group_id for tickets created together
        listing_group_id = str(uuid.uuid4())

        created_tickets = []

        if is_auto_split_mode:
            # AUTO-SPLIT: Split multi-page PDF into one Ticket per page.
            # Use only the module-level ContentFile import — a function-local import here
            # makes Python treat ContentFile as local for the whole method and crashes on line above.
            single_pdf = pdf_files[0]
            single_pdf.seek(0)  # Reset after validation read
            reader = _pdf_reader_for_upload(single_pdf, relax_pdf)

            for i in range(available_quantity):
                writer = PdfWriter()
                writer.add_page(reader.pages[i])
                buffer = io.BytesIO()
                writer.write(buffer)
                buffer.seek(0)

                content_file = ContentFile(buffer.getvalue(), name=random_ticket_storage_name('.pdf'))

                ticket_data = base_data.copy()
                ticket_data['pdf_file'] = content_file
                ticket_data['available_quantity'] = 1
                ticket_data['listing_group_id'] = listing_group_id
                if receipt_dup:
                    receipt_ext = os.path.splitext(receipt_dup[1] or '')[1] or '.pdf'
                    ticket_data['receipt_file'] = ContentFile(
                        receipt_dup[0],
                        name=random_ticket_storage_name(receipt_ext),
                    )

                if i < len(seat_data_list):
                    ticket_data['row_number'] = seat_data_list[i]['row_number']
                    ticket_data['seat_number'] = seat_data_list[i]['seat_number']
                else:
                    ticket_data['row_number'] = ''
                    ticket_data['seat_number'] = ''

                serializer = self.get_serializer(data=ticket_data)
                serializer.is_valid(raise_exception=True)
                try:
                    ticket = serializer.save(seller=request.user, eligible_for_bonus=True)
                except Exception as e:
                    _log_cloudinary_or_storage_error(e, 'ticket_create_auto_split')
                    payload = {
                        'error': 'Failed to store ticket file. Please try again later.',
                    }
                    if settings.DEBUG:
                        payload['detail'] = (str(e) or repr(e))[:500]
                    return Response(
                        payload,
                        status=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    )

                if not ticket.listing_group_id:
                    ticket.listing_group_id = listing_group_id
                    ticket.save(update_fields=['listing_group_id'])

                if not _ticket_pdf_persisted(ticket):
                    _rollback_tickets(created_tickets)
                    try:
                        ticket.delete()
                    except Exception:
                        pass
                    return Response(
                        {
                            'error': (
                                'הקובץ לא נשמר בשרת האחסון. ייתכן שהדפדפן לא שלח את הקובץ (multipart). '
                                'Please try uploading again.'
                            ),
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                logger.debug(f'Ticket {ticket.id} saved (auto-split page {i + 1}/{available_quantity}), Row: {ticket_data.get("row_number", "N/A")}, Seat: {ticket_data.get("seat_number", "N/A")}, Listing Group: {listing_group_id}')
                created_tickets.append(ticket)
        else:
            # NORMAL: One PDF file per Ticket
            for i, pdf_file in enumerate(pdf_files):
                ticket_data = base_data.copy()
                ticket_data['pdf_file'] = pdf_file
                ticket_data['available_quantity'] = 1
                ticket_data['listing_group_id'] = listing_group_id
                if receipt_dup:
                    receipt_ext = os.path.splitext(receipt_dup[1] or '')[1] or '.pdf'
                    ticket_data['receipt_file'] = ContentFile(
                        receipt_dup[0],
                        name=random_ticket_storage_name(receipt_ext),
                    )

                if i < len(seat_data_list):
                    ticket_data['row_number'] = seat_data_list[i]['row_number']
                    ticket_data['seat_number'] = seat_data_list[i]['seat_number']

                serializer = self.get_serializer(data=ticket_data)
                serializer.is_valid(raise_exception=True)
                try:
                    ticket = serializer.save(seller=request.user, eligible_for_bonus=True)
                except Exception as e:
                    _log_cloudinary_or_storage_error(e, 'ticket_create_multi_pdf')
                    payload = {
                        'error': 'Failed to store ticket file. Please try again later.',
                    }
                    if settings.DEBUG:
                        payload['detail'] = (str(e) or repr(e))[:500]
                    return Response(
                        payload,
                        status=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    )

                if not ticket.listing_group_id:
                    ticket.listing_group_id = listing_group_id
                    ticket.save(update_fields=['listing_group_id'])

                if not _ticket_pdf_persisted(ticket):
                    _rollback_tickets(created_tickets)
                    try:
                        ticket.delete()
                    except Exception:
                        pass
                    return Response(
                        {
                            'error': (
                                'הקובץ לא נשמר בשרת האחסון. ייתכן שהדפדפן לא שלח את הקובץ (multipart). '
                                'Please try uploading again.'
                            ),
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                logger.debug(f'Ticket {ticket.id} saved with PDF: {pdf_file.name}, Row: {ticket_data.get("row_number", "N/A")}, Seat: {ticket_data.get("seat_number", "N/A")}, Listing Group: {ticket.listing_group_id}')
                created_tickets.append(ticket)
        
        # One staff email per new listing (not per PDF) when it waits for manual approval.
        first_ticket = created_tickets[0]
        if first_ticket.status == 'pending_approval':
            from .notifications import notify_staff_new_pending_listing

            listing_quantity = len(created_tickets)
            transaction.on_commit(
                lambda: notify_staff_new_pending_listing(first_ticket, quantity=listing_quantity)
            )

        # Return the first ticket (or all tickets if needed)
        # For now, return the first one to maintain API compatibility
        response_serializer = self.get_serializer(created_tickets[0])
        return Response(response_serializer.data, status=status.HTTP_201_CREATED)
    
    def perform_create(self, serializer):
        # This is now handled in create() method above
        # Keep for backward compatibility but shouldn't be called
        if not self.request.user.is_authenticated:
            raise PermissionDenied("Authentication required to create tickets.")
        ensure_listing_seller_role(self.request.user)
        serializer.save(seller=self.request.user)
    
    def get_serializer_context(self):
        context = super().get_serializer_context()
        context['request'] = self.request
        return context
    
    @action(detail=True, methods=['get'])
    def details(self, request, pk=None):
        """Ticket detail; scoped to the same queryset as retrieve (no arbitrary ID peek)."""
        ticket = self.get_object()
        serializer = TicketSerializer(ticket, context={'request': request})
        return Response(serializer.data)
    
    @action(
        detail=True,
        methods=['get'],
        permission_classes=[AllowAny],
    )
    def download_pdf(self, request, pk=None):
        """
        Download PDF/image ticket file.
        IDOR PROTECTION:
        - Seller: always (listing owner).
        - Staff/superuser: support.
        - Authenticated buyer: paid/completed Order where user owns the order, or a verified account whose email matches guest_email.
        - Anonymous: valid signed `dl` query param issued for this ticket+order (checkout response or receipt email).
        `?email=` alone is not accepted.

        Always returns a raw file (HttpResponse attachment) or plain-text error — never the DRF Browsable API HTML.
        Ticket lookup ignores catalog status filters (sold / paid_out / reserved still download).
        """
        ticket = Ticket.objects.filter(pk=pk).first()
        if ticket is None:
            return _plain_download_error('Ticket not found.', status.HTTP_404_NOT_FOUND)

        has_access = False
        if request.user.is_authenticated and user_can_access_ticket_pdf(request.user, ticket):
            has_access = True
        if not has_access:
            raw_dl = (request.query_params.get('dl') or '').strip()
            if raw_dl:
                payload = verify_ticket_download_token(raw_dl)
                if payload and int(payload['t']) == int(ticket.pk):
                    order = Order.objects.filter(
                        pk=int(payload['o']),
                        status__in=['paid', 'completed'],
                    ).first()
                    if order and order.covers_ticket(ticket.pk):
                        has_access = True

        if not has_access:
            return _plain_download_error(
                'You do not have permission to download this ticket.',
                status.HTTP_403_FORBIDDEN,
            )

        if not ticket.pdf_file:
            return _plain_download_error('PDF file not found.', status.HTTP_404_NOT_FOUND)

        try:
            if getattr(settings, 'USE_CLOUDINARY', False):
                content = _download_ticket_pdf_bytes(ticket)
            else:
                ticket.pdf_file.open('rb')
                try:
                    content = ticket.pdf_file.read()
                finally:
                    ticket.pdf_file.close()
            return _ticket_file_download_response(content, ticket)
        except PdfFetchError:
            logger.exception('download_pdf Cloudinary fetch failed for ticket %s', ticket.pk)
            return _plain_download_error('Could not retrieve PDF file.', status.HTTP_500_INTERNAL_SERVER_ERROR)
        except Exception:
            logger.exception('download_pdf failed for ticket %s', ticket.pk)
            return _plain_download_error('Could not retrieve PDF file.', status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=True, methods=['get'])
    def download_receipt(self, request, pk=None):
        """
        Proof-of-purchase file: seller, staff, or superuser only (not buyers).
        """
        ticket = get_object_or_404(Ticket, pk=pk)
        if not request.user.is_authenticated:
            return Response(
                {'error': 'Authentication required.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        allowed = (
            ticket.seller_id == request.user.id
            or getattr(request.user, 'is_staff', False)
            or getattr(request.user, 'is_superuser', False)
        )
        if not allowed:
            return Response(
                {'error': 'You do not have permission to download this receipt.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        if not ticket.receipt_file:
            return Response(
                {'error': 'Receipt file not found.'},
                status=status.HTTP_404_NOT_FOUND,
            )
        import mimetypes
        import os

        try:
            if getattr(settings, 'USE_CLOUDINARY', False):
                content = _download_ticket_receipt_bytes(ticket)
            else:
                ticket.receipt_file.open('rb')
                try:
                    content = ticket.receipt_file.read()
                finally:
                    ticket.receipt_file.close()
            filename = os.path.basename(ticket.receipt_file.name or 'receipt')
            ctype = mimetypes.guess_type(filename)[0] or 'application/octet-stream'
            safe_ascii = ''.join(c if ord(c) < 128 and c not in '"\\' else '_' for c in filename) or f'receipt_{ticket.id}'
            from django.http import HttpResponse
            response = HttpResponse(content, content_type=ctype)
            response['Content-Disposition'] = f'attachment; filename="{safe_ascii}"'
            return response
        except PdfFetchError as e:
            logger.exception('download_receipt Cloudinary fetch failed for ticket %s', ticket.pk)
            body = {'error': 'Could not retrieve receipt file.'}
            if settings.DEBUG and e.errors:
                body['details'] = e.errors[-25:]
            return Response(body, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
        except Exception as e:
            logger.exception('download_receipt failed for ticket %s', ticket.pk)
            return Response(
                {'error': str(e) if settings.DEBUG else 'Could not retrieve receipt file.'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
    
    @action(
        detail=True,
        methods=['post'],
        throttle_classes=[CheckoutReserveScopedThrottle],
    )
    def reserve(self, request, pk=None):
        """
        Reserve ticket inventory for 10 minutes when the buyer enters checkout
        (Buy Now or Proceed to Payment on an accepted offer).

        Optional body fields:
        - quantity: number of seats to lock (default 1)
        - listing_group_id: lock across a multi-seat listing group
        - offer_id: accepted offer — uses offer.quantity + offer ticket's listing group
        - email: guest reservation identity
        - cart_token: anonymous browser session identity (locks before an email is typed)
        """
        blocked = shabbat_forbidden_response()
        if blocked is not None:
            return blocked

        guest_email = (request.data.get('email') or '').strip().lower()
        cart_token = request.data.get('cart_token') or ''
        offer_id = request.data.get('offer_id')
        listing_group_id = (request.data.get('listing_group_id') or '').strip() or None
        try:
            quantity = int(request.data.get('quantity') or 1)
        except (TypeError, ValueError):
            quantity = 1
        quantity = max(1, min(10, quantity))

        # Sold siblings are valid checkout anchors. If the client omitted listing_group_id
        # (or sent a sold ticket pk), still lock remaining active seats in that listing.
        if not listing_group_id:
            anchor = Ticket.objects.filter(pk=pk).first()
            listing_group_id = listing_group_id_value(anchor)

        # Anonymous carts need an email or a cart_token so the same device can
        # reclaim or release the lock (critical on mobile without cookie auth).
        # Missing tickets still 404 first so clients get a stable not-found signal.
        stored_email = _reservation_email_for_lock(
            user=request.user if request.user.is_authenticated else None,
            guest_email=guest_email,
            cart_token=cart_token,
        )
        if not request.user.is_authenticated and not stored_email:
            if not Ticket.objects.filter(pk=pk).exists():
                return Response({'error': HE_TICKET_NOT_AVAILABLE}, status=status.HTTP_404_NOT_FOUND)
            return Response(
                {
                    'error': 'נדרש אימייל כדי לשמור את הכרטיס בעגלה.',
                    'code': 'guest_email_required',
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        negotiated_offer = None
        if offer_id not in (None, '', []):
            if not request.user.is_authenticated:
                return Response({'error': HE_OFFER_LOGIN_REQUIRED}, status=status.HTTP_401_UNAUTHORIZED)
            try:
                oid = int(offer_id)
            except (TypeError, ValueError):
                return Response({'error': 'Invalid offer_id.'}, status=status.HTTP_400_BAD_REQUEST)
            negotiated_offer = Offer.objects.select_related('ticket').filter(pk=oid).first()
            if not negotiated_offer or negotiated_offer.status != 'accepted':
                return Response(
                    {'error': 'Invalid or ineligible offer for checkout.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if request.user.is_authenticated:
                if negotiated_offer.buyer_id != request.user.id:
                    return Response(
                        {'error': 'Invalid or ineligible offer for checkout.'},
                        status=status.HTTP_403_FORBIDDEN,
                    )
            else:
                if not _guest_offer_email_matches(negotiated_offer, guest_email):
                    return Response(
                        {'error': 'Guest email must match the registered buyer who made this offer.'},
                        status=status.HTTP_403_FORBIDDEN,
                    )
            if not negotiated_offer.checkout_expires_at or timezone.now() > negotiated_offer.checkout_expires_at:
                return Response(
                    {'error': 'הצעה זו פגה. חלון הרכישה לאחר אישור הסתיים — בקשו הצעה חדשה מהמוכר.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            quantity = int(negotiated_offer.quantity or 1)
            if not listing_group_id:
                listing_group_id = _listing_group_id_for_offer(negotiated_offer)

        try:
            with transaction.atomic():
                if listing_group_id:
                    try:
                        reserved_rows, expires_at = _reserve_listing_group_quantity(
                            listing_group_id=listing_group_id,
                            quantity=quantity,
                            user=request.user if request.user.is_authenticated else None,
                            guest_email=guest_email,
                            cart_token=cart_token,
                        )
                    except ValueError as exc:
                        code = str(exc)
                        if code == 'group_not_found':
                            return Response(
                                {'error': HE_TICKET_NOT_AVAILABLE},
                                status=status.HTTP_404_NOT_FOUND,
                            )
                        if code == 'held_by_other':
                            return Response(
                                {
                                    'error': HE_TICKET_HELD_BY_OTHER,
                                    'status': 'reserved',
                                    'code': 'held_by_other',
                                },
                                status=status.HTTP_400_BAD_REQUEST,
                            )
                        return Response(
                            {
                                'error': (
                                    'אין מספיק כרטיסים זמינים כרגע. ייתכן שנרכשו זה עתה — רעננו ונסו שוב.'
                                ),
                                'code': 'insufficient_inventory',
                            },
                            status=status.HTTP_400_BAD_REQUEST,
                        )
                    for t in reserved_rows:
                        taken_resp = assert_ticket_not_taken(t)
                        if taken_resp is not None:
                            return taken_resp
                    return Response(
                        {
                            'success': True,
                            'message': 'Ticket reserved successfully',
                            'reserved_at': reserved_rows[0].reserved_at.isoformat() if reserved_rows else None,
                            'expires_at': expires_at.isoformat(),
                            'reserved_ticket_ids': [t.id for t in reserved_rows],
                            'quantity': len(reserved_rows),
                        },
                        status=status.HTTP_200_OK,
                    )

                ticket = Ticket.objects.select_for_update().get(pk=pk)
                _sync_expired_cart_reservation(ticket)

                taken_resp = assert_ticket_not_taken(ticket)
                if taken_resp is not None:
                    return taken_resp

                if ticket.status == 'reserved':
                    if ticket_is_cart_locked(ticket):
                        expires_at = cart_locked_until(ticket)
                        same_auth = (
                            request.user.is_authenticated and ticket.reserved_by_id == request.user.id
                        )
                        same_anonymous = anonymous_reservation_matches(
                            ticket.reservation_email,
                            guest_email=guest_email,
                            cart_token=cart_token,
                        )
                        if same_auth or same_anonymous:
                            stamp_cart_hold(ticket)
                            if request.user.is_authenticated:
                                ticket.reserved_by = request.user
                            else:
                                ticket.reserved_by = None
                            ticket.reservation_email = stored_email or ticket.reservation_email
                            ticket.save(
                                update_fields=[
                                    'reserved_at',
                                    'locked_until',
                                    'reserved_by',
                                    'reservation_email',
                                    'updated_at',
                                ]
                            )
                            expires_at = ticket.locked_until
                            return Response(
                                {
                                    'success': True,
                                    'message': 'Ticket reserved successfully',
                                    'reserved_at': ticket.reserved_at.isoformat() if ticket.reserved_at else None,
                                    'expires_at': expires_at.isoformat() if expires_at else None,
                                },
                                status=status.HTTP_200_OK,
                            )
                        minutes_remaining = max(
                            0, int((expires_at - timezone.now()).total_seconds() / 60)
                        ) if expires_at else 0
                        return Response(
                            {
                                'error': HE_TICKET_HELD_BY_OTHER,
                                'status': 'reserved',
                                'minutes_remaining': minutes_remaining,
                            },
                            status=status.HTTP_400_BAD_REQUEST,
                        )
                    return Response(
                        {'error': HE_TICKET_HELD_BY_OTHER, 'status': 'reserved'},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                if ticket.status != 'active':
                    return Response(
                        {'error': HE_TICKET_NOT_AVAILABLE, 'status': ticket.status},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                remaining_qty = max(0, int(ticket.available_quantity or 0))
                if quantity > remaining_qty:
                    return Response(
                        {
                            'error': (
                                'אין מספיק כרטיסים זמינים כרגע. ייתכן שנרכשו זה עתה — רעננו ונסו שוב.'
                            ),
                            'code': 'insufficient_inventory',
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                now = timezone.now()
                ticket.status = 'reserved'
                stamp_cart_hold(ticket, now=now)
                if request.user.is_authenticated:
                    ticket.reserved_by = request.user
                    logger.info(
                        'Ticket %s reserved by user %s at %s',
                        ticket.id,
                        request.user.id,
                        ticket.reserved_at,
                    )
                else:
                    ticket.reserved_by = None
                    logger.info(
                        'Ticket %s reserved by guest identity %s at %s',
                        ticket.id,
                        stored_email or '(empty)',
                        ticket.reserved_at,
                    )
                ticket.reservation_email = stored_email
                ticket.save(
                    update_fields=[
                        'status',
                        'reserved_at',
                        'locked_until',
                        'reserved_by',
                        'reservation_email',
                        'updated_at',
                    ]
                )

                return Response(
                    {
                        'success': True,
                        'message': 'Ticket reserved successfully',
                        'reserved_at': ticket.reserved_at.isoformat() if ticket.reserved_at else None,
                        'expires_at': ticket.locked_until.isoformat() if ticket.locked_until else None,
                    },
                    status=status.HTTP_200_OK,
                )
        except Ticket.DoesNotExist:
            return Response({'error': HE_TICKET_NOT_AVAILABLE}, status=status.HTTP_404_NOT_FOUND)
    
    @action(detail=True, methods=['post'])
    def release_reservation(self, request, pk=None):
        """
        Release a ticket reservation (when timer expires or modal closes).
        For listing groups, releases every seat held by the same buyer identity.
        Idempotent: already-active tickets return success so abandon/close is safe to retry.
        """
        guest_email = (request.data.get('email') or '').strip().lower()
        cart_token = request.data.get('cart_token') or ''

        try:
            with transaction.atomic():
                ticket = Ticket.objects.select_for_update().get(pk=pk)
                if ticket.status != 'reserved':
                    # Still try to clear sibling group seats if this row was already released.
                    if not ticket.listing_group_id:
                        return Response(
                            {
                                'success': True,
                                'message': 'Reservation already released',
                                'released_ticket_ids': [],
                            },
                            status=status.HTTP_200_OK,
                        )

                def _owned_by_requester(t) -> bool:
                    if t.status != 'reserved':
                        return False
                    if request.user.is_authenticated and t.reserved_by_id == request.user.id:
                        return True
                    return anonymous_reservation_matches(
                        t.reservation_email,
                        guest_email=guest_email,
                        cart_token=cart_token,
                    )

                if ticket.status == 'reserved' and not _owned_by_requester(ticket):
                    return Response(
                        {'error': HE_RESERVATION_RELEASE_FORBIDDEN},
                        status=status.HTTP_403_FORBIDDEN,
                    )

                rows = [ticket]
                if ticket.listing_group_id:
                    rows = list(
                        Ticket.objects.select_for_update()
                        .filter(listing_group_id=ticket.listing_group_id)
                        .order_by('id')
                    )

                released_ids = []
                for t in rows:
                    if not _owned_by_requester(t) and t.id != ticket.id:
                        continue
                    if t.status != 'reserved':
                        continue
                    if request.user.is_authenticated:
                        logger.info('Ticket %s reservation released by user %s', t.id, request.user.id)
                    else:
                        logger.info(
                            'Ticket %s reservation released by guest email %s',
                            t.id,
                            _mask_email_for_log(guest_email),
                        )
                    t.status = 'active'
                    clear_cart_hold_fields(t)
                    t.save(
                        update_fields=[
                            'status',
                            'reserved_at',
                            'locked_until',
                            'reserved_by',
                            'reservation_email',
                            'updated_at',
                        ]
                    )
                    released_ids.append(t.id)

                if not released_ids:
                    # Anchor or siblings were already active — treat as successful unlock.
                    return Response(
                        {
                            'success': True,
                            'message': 'Reservation already released',
                            'released_ticket_ids': [],
                        },
                        status=status.HTTP_200_OK,
                    )

                return Response(
                    {
                        'success': True,
                        'message': 'Reservation released successfully',
                        'released_ticket_ids': released_ids,
                    },
                    status=status.HTTP_200_OK,
                )
        except Ticket.DoesNotExist:
            return Response({'error': HE_TICKET_NOT_AVAILABLE}, status=status.HTTP_404_NOT_FOUND)

    @action(detail=True, methods=['post'], url_path='unlock')
    def unlock(self, request, pk=None):
        """Alias for release_reservation — immediate cart unlock on modal/tab close."""
        return self.release_reservation(request, pk=pk)

    def destroy(self, request, *args, **kwargs):
        """
        Only allow sellers to delete their own tickets
        """
        ticket = self.get_object()
        if ticket.seller != request.user:
            return Response(
                {'error': 'You can only delete your own tickets.'},
                status=status.HTTP_403_FORBIDDEN
            )
        with transaction.atomic():
            locked = Ticket.objects.select_for_update().get(pk=ticket.pk)
            # A sold / reserved / payout-stage listing belongs to a buyer's order: deleting it
            # would orphan the order, the PDF and the seller payout ledger.
            has_live_order = _ticket_has_live_order(locked)
            if locked.status not in ('pending_approval', 'active', 'rejected') or has_live_order:
                return Response(
                    {
                        'error': 'לא ניתן למחוק מודעה שנמכרה או שיש עליה הזמנה פעילה. לעזרה פנו לתמיכה.',
                        'code': 'listing_not_deletable',
                    },
                    status=status.HTTP_409_CONFLICT,
                )
            # Offer.ticket is PROTECT: drop the listing's offers explicitly (previously cascaded).
            Offer.objects.filter(ticket_id=locked.pk).delete()
            locked.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
    
    def update(self, request, *args, **kwargs):
        """
        Only allow sellers to update their own tickets
        """
        ticket = self.get_object()
        if ticket.seller != request.user:
            return Response(
                {'error': 'You can only update your own tickets.'},
                status=status.HTTP_403_FORBIDDEN
            )
        # Sellers must never self-set admin verification state.
        if 'verification_status' in request.data:
            return Response(
                {'error': 'לא ניתן לעדכן סטטוס אימות בעריכה.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        uploads = [request.FILES[k] for k in ('pdf_file', 'receipt_file') if k in request.FILES]
        relax_pdf = bool(getattr(settings, 'RELAX_PDF_UPLOAD_VALIDATION', False)) and bool(settings.DEBUG)
        upload_error = _validate_ticket_upload_files(uploads, relax_pdf)
        if upload_error is not None:
            return upload_error
        with transaction.atomic():
            locked = Ticket.objects.select_for_update().get(pk=ticket.pk)
            lock_active = (
                locked.status == 'reserved'
                or (locked.locked_until and locked.locked_until > timezone.now())
            )
            if (
                locked.status not in ('pending_approval', 'active', 'rejected')
                or lock_active
                or _ticket_has_live_order(locked)
            ):
                return Response(
                    {'error': 'לא ניתן לערוך מודעה שנמכרה, שמורה או שיש עליה הזמנה פעילה.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            return super().update(request, *args, **kwargs)


@method_decorator(csrf_required, name='dispatch')
class EventViewSet(viewsets.ReadOnlyModelViewSet):
    """
    ViewSet for Event model (read-only API; catalog mutations via Django admin / staff tools).
    """
    queryset = Event.objects.all()
    permission_classes = [IsAuthenticatedOrReadOnly]
    throttle_classes = [PublicCatalogScopedThrottle]
    # Homepage / Sell need the full upcoming marketplace (default PAGE_SIZE=20 hid whole categories).
    pagination_class = None

    def paginate_queryset(self, queryset):
        # Dropdowns must never be truncated by the global PAGE_SIZE=20.
        return None

    def get_serializer_class(self):
        if self.action == 'list':
            return EventListSerializer
        return EventSerializer
    
    def get_queryset(self):
        # Lazy cart abandonment cleanup when browsing events (at most once per 30s)
        from django.core.cache import cache

        try:
            should_release = cache.add('release_abandoned_carts_lock', 1, 30)
        except Exception:  # cache backend down: keep old behaviour rather than 500 the public list
            should_release = True
        if should_release:
            release_abandoned_carts()
        now = timezone.now()
        qp = self.request.query_params

        # Sell / admin catalog: no ticket-stock annotation, no hidden joins — only date + optional artist/city/search.
        # (Avoids rare SQL edge cases; serializer still computes tickets_count per row when needed.)
        if self.action == 'list':
            for_sell_raw = str(qp.get('for_sell', '')).lower()
            for_sell = for_sell_raw in ('1', 'true', 'yes', 'on')
            if for_sell:
                # Sell catalog: no JOIN aggregates on tickets (Postgres COALESCE/GROUP BY 500s).
                qs = annotate_active_tickets_total(
                    Event.objects.filter(date__gte=now)
                    .select_related('artist', 'venue_place')
                    .prefetch_related(event_venue_sections_prefetch())
                ).order_by('-ordering_priority', 'date', 'name', 'id')
                artist_raw = qp.get('artist')
                if artist_raw not in (None, ''):
                    try:
                        aid = int(str(artist_raw).strip())
                    except (TypeError, ValueError):
                        return Event.objects.none()
                    qs = qs.filter(artist_id=aid)
                city = qp.get('city')
                if city:
                    qs = qs.filter(city__icontains=city)
                search = qp.get('search')
                if search:
                    qs = qs.filter(name__icontains=search)
                return qs  # annotate_active_tickets_total already adds _waitlist_count

        queryset = annotate_active_tickets_total(
            Event.objects.filter(date__gte=now)
            .select_related('artist', 'venue_place')
            .prefetch_related(event_venue_sections_prefetch())
        ).order_by('-ordering_priority', '-_active_tickets_total', 'date', 'name', 'id')
        # Marketplace list: show all upcoming events (abundance UX — inventory hidden on cards).
        if self.action == 'list':
            queryset = queryset.filter(status='פעיל').exclude(artist__is_international=True)

        artist_id = qp.get('artist')
        if artist_id not in (None, ''):
            key = str(artist_id).strip()
            if key.isdigit():
                queryset = queryset.filter(artist_id=int(key))
            else:
                queryset = queryset.filter(artist__slug=key)

        city = qp.get('city')
        if city:
            queryset = queryset.filter(city__icontains=city)

        search = qp.get('search')
        if search:
            queryset = queryset.filter(name__icontains=search)

        category_raw = qp.get('category')
        if category_raw:
            cats = [c.strip().lower() for c in str(category_raw).split(',') if c.strip()]
            if cats:
                queryset = queryset.filter(category__in=cats)

        if self.action == 'list':
            last_minute_raw = str(qp.get('last_minute', '')).lower()
            if last_minute_raw in ('1', 'true', 'yes', 'on'):
                # Homepage "דקה 90": upcoming within 14 days, soonest first.
                horizon = now + timedelta(days=14)
                queryset = (
                    queryset.filter(date__lte=horizon)
                    .filter(_active_tickets_total__gt=0)
                    .order_by('-ordering_priority', 'date', 'name')
                )
            high_demand_raw = str(qp.get('high_demand', '') or qp.get('is_hot', '')).lower()
            if high_demand_raw in ('1', 'true', 'yes', 'on'):
                # Homepage sold-out / high-demand row — no ticket-stock requirement.
                queryset = queryset.filter(high_demand=True).order_by('-ordering_priority', 'date', 'name')

        return queryset
    
    def get_object(self):
        from users.seo import resolve_event_by_identifier

        # Marketplace list is upcoming-only. Detail retrieve / SEO must still
        # resolve past events (passed-event UX) and legacy_slug aliases without 404.
        queryset = annotate_active_tickets_total(
            Event.objects.select_related(*EVENT_CATALOG_SELECT_RELATED).prefetch_related(
                event_venue_sections_prefetch(),
            )
        )
        obj = resolve_event_by_identifier(self.kwargs.get('pk'), queryset)
        self.check_object_permissions(self.request, obj)
        return obj

    def retrieve(self, request, *args, **kwargs):
        """Override retrieve to increment view_count"""
        instance = self.get_object()
        # Increment view count atomically
        Event.objects.filter(pk=instance.pk).update(view_count=F('view_count') + 1)
        # Refresh only view_count so deferred rollout columns (e.g. high_demand) are not loaded if absent in DB.
        try:
            instance.refresh_from_db(fields=['view_count'])
        except Exception:
            logger.warning('Event.retrieve: refresh view_count skipped', exc_info=True)
        serializer = self.get_serializer(instance)
        return Response(serializer.data)

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context['request'] = self.request
        return context

    @action(detail=True, methods=['get'], url_path='seo')
    def seo(self, request, pk=None):
        """Public SEO payload for SPA inject servers / validators."""
        from users.seo import build_event_seo_payload

        event = self.get_object()
        return Response(build_event_seo_payload(event, request=request))

    @action(detail=True, methods=['get'])
    def tickets(self, request, pk=None):
        """
        Get all tickets for a specific event with filtering and sorting
        """
        import logging
        from django.db.models import F
        logger = logging.getLogger(__name__)
        from users.seo import resolve_event_by_identifier

        event = resolve_event_by_identifier(
            pk,
            event_queryset_defer_rollout_columns(Event.objects.all()),
        )
        # Lazy cart abandonment cleanup
        release_abandoned_carts()
        # Public marketplace: buyable, in-cart hold, permanently taken, or sold.
        from django.db.models import Q

        tickets = ticket_queryset_defer_event_rollout_columns(
            Ticket.objects.filter(event=event)
            .filter(marketplace_listing_status_q())
            .filter(
                Q(available_quantity__gt=0)
                | Q(status='reserved')
                | Q(status=TICKET_STATUS_TAKEN)
                | Q(status__in=('sold', 'pending_payout'))
            )
            .select_related(*TICKET_CATALOG_SELECT_RELATED)
        )
        
        # Filtering
        min_price = request.query_params.get('min_price')
        max_price = request.query_params.get('max_price')
        min_quantity = request.query_params.get('min_quantity')
        
        logger.debug(f"Event {pk} - Filter params: min_price={min_price}, max_price={max_price}, min_quantity={min_quantity}")
        logger.debug(f"Event {pk} - Tickets before filtering: {tickets.count()}")
        
        if min_price:
            try:
                tickets = tickets.filter(asking_price__gte=float(min_price))
                logger.debug(f"Event {pk} - After min_price filter: {tickets.count()}")
            except ValueError:
                pass
        if max_price:
            try:
                tickets = tickets.filter(asking_price__lte=float(max_price))
                logger.debug(f"Event {pk} - After max_price filter: {tickets.count()}")
            except ValueError:
                pass
        if min_quantity:
            try:
                min_qty = int(min_quantity)
                logger.debug(f"Event {pk} - Applying min_quantity filter: >= {min_qty}")
                tickets_before = tickets.count()
                
                # HARDCODED TEST: Bypass filter for testing
                # Uncomment the next 4 lines to bypass the filter and return ALL tickets
                # This will help determine if the issue is in the SQL query or elsewhere
                # print(f"HARDCODED TEST: Bypassing min_quantity filter, returning ALL tickets")
                # tickets_after = tickets.count()
                # print(f"Event {pk} - After min_quantity filter (BYPASSED): {tickets_before} -> {tickets_after}")
                # return Response(serializer.data, status=status.HTTP_200_OK)  # Early return for testing
                
                # FIX: For grouped tickets, each ticket has available_quantity=1
                # We need to filter by listing_group_id groups that have enough tickets total
                # Count tickets per listing_group_id and only include groups with count >= min_qty
                
                # Debug: Show all listing_group_ids before filtering
                all_group_ids_raw = list(tickets.values_list('listing_group_id', flat=True).distinct())
                logger.debug(f"Event {pk} - All unique listing_group_ids (raw): {all_group_ids_raw[:10]}")
                logger.debug(f"Event {pk} - Total unique groups: {len(all_group_ids_raw)}")
                
                # Count tickets per group (including NULL and empty)
                group_counts = {}
                for group_id in all_group_ids_raw:
                    if group_id is None:
                        count = tickets.filter(listing_group_id__isnull=True).count()
                    elif group_id == '':
                        count = tickets.filter(listing_group_id='').count()
                    else:
                        count = tickets.filter(listing_group_id=group_id).count()
                    group_counts[group_id] = count
                    logger.debug(f"  Group '{group_id}' (type: {type(group_id).__name__}): {count} tickets")
                
                # Get listing_group_ids that have enough tickets
                if min_qty > 1:
                    # Get non-null, non-empty group IDs with enough tickets
                    # CRITICAL: Exclude NULL and empty string when counting groups
                    valid_group_ids = []
                    
                    # Method 1: Get groups with listing_group_id that is not NULL and not empty
                    grouped_tickets = tickets.exclude(listing_group_id__isnull=True).exclude(listing_group_id='')
                    valid_group_ids = list(
                        grouped_tickets
                        .values('listing_group_id')
                        .annotate(count=Count('id'))
                        .filter(count__gte=min_qty)
                        .values_list('listing_group_id', flat=True)
                    )
                    
                    logger.debug(f"Event {pk} - Valid group IDs (count >= {min_qty}): {valid_group_ids}")
                    logger.debug(f"Event {pk} - Valid group IDs count: {len(valid_group_ids)}")
                    
                    # Also check single tickets (no listing_group_id) with available_quantity >= min_qty
                    single_tickets_with_qty = tickets.filter(
                        Q(listing_group_id__isnull=True) | Q(listing_group_id=''),
                        available_quantity__gte=min_qty
                    )
                    single_tickets_count = single_tickets_with_qty.count()
                    logger.debug(f"Event {pk} - Single tickets (no group) with available_quantity >= {min_qty}: {single_tickets_count}")
                    
                    # Filter: either in a valid group OR (no group AND available_quantity >= min_qty)
                    # Handle both grouped tickets (count by listing_group_id) and single tickets (check available_quantity)
                    if valid_group_ids:
                        tickets = tickets.filter(
                            Q(listing_group_id__in=valid_group_ids) | 
                            Q(listing_group_id__isnull=True, available_quantity__gte=min_qty) |
                            Q(listing_group_id='', available_quantity__gte=min_qty)
                        )
                    else:
                        # No valid groups, only single tickets
                        tickets = tickets.filter(
                            Q(listing_group_id__isnull=True, available_quantity__gte=min_qty) |
                            Q(listing_group_id='', available_quantity__gte=min_qty)
                        )
                else:
                    # min_qty is 1, so all tickets pass
                    pass
                
                tickets_after = tickets.count()
                logger.debug(f"Event {pk} - After min_quantity filter (>= {min_qty}): {tickets_before} -> {tickets_after}")
                if min_qty > 1:
                    logger.debug(f"Event {pk} - Valid group IDs (first 10): {valid_group_ids[:10]}")
                
                # Debug: Show sample tickets after filtering
                sample_tickets = list(tickets[:10])
                logger.debug(f"Event {pk} - Sample tickets after filter ({len(sample_tickets)} shown):")
                for t in sample_tickets:
                    logger.debug(f"  Ticket {t.id}: listing_group_id='{t.listing_group_id}' (type: {type(t.listing_group_id).__name__}), available_quantity={t.available_quantity}, status={t.status}")
            except ValueError as e:
                logger.debug(f"Event {pk} - Error in min_quantity filter: {e}")
                pass
        
        # Sorting
        sort_by = request.query_params.get('sort', 'price_asc')  # Default: price low to high
        if sort_by == 'price_asc':
            tickets = tickets.order_by('asking_price', '-created_at')
        elif sort_by == 'price_desc':
            tickets = tickets.order_by('-asking_price', '-created_at')
        elif sort_by == 'quantity_desc':
            tickets = tickets.order_by('-available_quantity', 'asking_price')
        elif sort_by == 'newest':
            tickets = tickets.order_by('-created_at')
        elif sort_by == 'best_seats':
            # Best seats = lowest price with highest quantity
            tickets = tickets.order_by('asking_price', '-available_quantity')
        else:
            tickets = tickets.order_by('asking_price', '-created_at')
        
        tickets = tickets.distinct()
        serializer = TicketListSerializer(tickets, many=True, context={'request': request})
        response = Response(serializer.data)
        response['Cache-Control'] = 'no-store, max-age=0'
        return response


@method_decorator(csrf_required, name='dispatch')
class ArtistViewSet(viewsets.ReadOnlyModelViewSet):
    """
    ViewSet for Artist model (read-only API; catalog mutations via Django admin / staff tools).
    """
    queryset = Artist.objects.all()
    permission_classes = [IsAuthenticatedOrReadOnly]
    throttle_classes = [PublicCatalogScopedThrottle]
    pagination_class = None

    def paginate_queryset(self, queryset):
        # Sell/homepage artist dropdowns need the full catalog, not PAGE_SIZE=20.
        return None

    def get_serializer_class(self):
        if self.action == 'list':
            return ArtistListSerializer
        return ArtistDetailSerializer
    
    def get_queryset(self):
        queryset = Artist.objects.all().exclude(
            Q(name__in=DISCOVERY_EXCLUDED_ARTIST_NAMES) | Q(name__icontains='checkout')
        )
        if self.action == 'list':
            for_sell_raw = str(self.request.query_params.get('for_sell', '')).lower()
            for_sell = for_sell_raw in ('1', 'true', 'yes', 'on')
            recommended_raw = str(self.request.query_params.get('recommended', '')).lower()
            recommended = recommended_raw in ('1', 'true', 'yes', 'on')
            if for_sell:
                # Sell form: upcoming concert/festival artists (inventory not required).
                # Use Exists() instead of JOIN+distinct — Postgres rejects DISTINCT + reverse-FK
                # aggregates used for _artist_tickets_total (500 on /artists/?for_sell=1).
                now = timezone.now()
                sell_cats = parse_sell_event_categories(self.request.query_params)
                upcoming_music = Event.objects.filter(
                    artist_id=OuterRef('pk'),
                    date__gte=now,
                    category__in=sell_cats,
                    status='פעיל',
                )
                queryset = (
                    queryset.filter(Exists(upcoming_music))
                    .annotate(
                        _artist_tickets_total=Coalesce(
                            Sum(
                                'events__tickets__available_quantity',
                                filter=Q(
                                    events__date__gte=now,
                                    events__status='פעיל',
                                    events__tickets__status='active',
                                    events__tickets__available_quantity__gt=0,
                                ),
                            ),
                            Value(0),
                            output_field=IntegerField(),
                        ),
                    )
                    .order_by('-ordering_priority', 'name')
                )
            else:
                # Marketplace browse/homepage: return all artists so the discovery UI stays full
                # even before inventory is listed. `total_tickets_count` still reflects live stock.
                now = timezone.now()
                queryset = (
                    queryset.exclude(is_international=True)
                    .annotate(
                        _artist_tickets_total=Coalesce(
                            Sum(
                                'events__tickets__available_quantity',
                                filter=Q(
                                    events__date__gte=now,
                                    events__status='פעיל',
                                    events__tickets__status='active',
                                    events__tickets__available_quantity__gt=0,
                                ),
                            ),
                            Value(0),
                        ),
                        _artist_upcoming_events_total=Count(
                            'events',
                            filter=Q(events__date__gte=now, events__status='פעיל'),
                            distinct=True,
                        ),
                    )
                    .order_by('-ordering_priority', '-_artist_tickets_total', 'name')
                )
                if recommended:
                    queryset = queryset.filter(_artist_upcoming_events_total__gt=0)
        else:
            queryset = queryset.order_by('-ordering_priority', 'name')
        search = self.request.query_params.get('search', None)
        if search:
            queryset = queryset.filter(name__icontains=search)
        return queryset
    
    def get_serializer_context(self):
        context = super().get_serializer_context()
        context['request'] = self.request
        return context

    def get_object(self):
        from users.seo import resolve_artist_by_identifier

        queryset = self.filter_queryset(self.get_queryset())
        return resolve_artist_by_identifier(self.kwargs.get('pk'), queryset)

    @action(detail=True, methods=['get'], url_path='seo')
    def seo(self, request, pk=None):
        """Public SEO payload for SPA inject servers / validators."""
        from users.seo import build_artist_seo_payload

        artist = self.get_object()
        return Response(build_artist_seo_payload(artist, request=request))
    
    @action(detail=True, methods=['get'])
    def events(self, request, pk=None):
        """
        Get all events for a specific artist, sorted by date (ascending)
        """
        artist = self.get_object()
        now = timezone.now()
        events = annotate_active_tickets_total(
            Event.objects.filter(artist=artist, date__gte=now, status='פעיל')
            .select_related(*EVENT_CATALOG_SELECT_RELATED)
            .prefetch_related(event_venue_sections_prefetch())
        ).order_by('date', 'name')
        serializer = EventListSerializer(events, many=True, context={'request': request})
        return Response(serializer.data)


MAX_ACTIVE_ALERTS_PER_EMAIL = 20


@csrf_required
@api_view(['POST'])
@permission_classes([AllowAny])
@throttle_classes([AlertSubscribeScopedThrottle])
def subscribe_ticket_alert(request):
    """
    Subscribe to ticket alerts for a specific event or all future shows by an artist.
    POST /api/alerts/subscribe/ or legacy POST /api/users/alerts/
    """
    serializer = TicketAlertSubscribeSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    event = serializer.validated_data.get('event')
    artist = serializer.validated_data.get('artist')
    email = (serializer.validated_data.get('email') or '').strip().lower()
    phone = (serializer.validated_data.get('phone') or '').strip()
    full_name = (serializer.validated_data.get('full_name') or '').strip()
    watched_events = list(serializer.validated_data.get('watched_events') or [])
    query = serializer.validated_data.get('query') or ''
    desired_quantity = serializer.validated_data.get('desired_quantity', None)
    if desired_quantity is not None and desired_quantity <= 0:
        desired_quantity = None

    user = getattr(request, 'user', None)
    if user and user.is_authenticated:
        if not email:
            email = (user.email or '').strip().lower()
        linked_user = user
    else:
        linked_user = None

    if not email:
        return Response(
            {'error': 'email is required'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    from django.db.models import Sum

    def _listed_qty(ev):
        return (
            Ticket.objects.filter(event=ev, status='active').aggregate(
                s=Sum('available_quantity'),
            )['s']
            or 0
        )

    defaults = {
        'notified': False,
        'phone': phone,
        'full_name': full_name,
        'user': linked_user,
        'desired_quantity': desired_quantity,
    }

    if event:
        target_filter = {'event': event}
    elif artist:
        target_filter = {'artist': artist, 'event__isnull': True}
    else:
        target_filter = {'artist__isnull': True, 'event__isnull': True, 'query__iexact': query}
    existing_target = TicketAlert.objects.filter(email__iexact=email, **target_filter).exists()
    if not existing_target and (
        TicketAlert.objects.filter(email__iexact=email, notified=False).count()
        >= MAX_ACTIVE_ALERTS_PER_EMAIL
    ):
        return Response(
            {'error': 'הגעת למספר המקסימלי של התראות פעילות עבור כתובת האימייל הזו.'},
            status=status.HTTP_429_TOO_MANY_REQUESTS,
        )

    if event:
        candidates = watched_events or [event]
        sold_out = [ev for ev in candidates if _listed_qty(ev) == 0]
        if not sold_out:
            return Response(
                {
                    'error': 'לאירוע זה יש כרטיסים זמינים — ניתן לרכוש ישירות מהמודעות.',
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        event = sold_out[0]
        watched_events = sold_out

        alert, created = TicketAlert.objects.get_or_create(
            event=event,
            email=email,
            defaults=defaults,
        )
        alert.watched_events.add(*[ev.pk for ev in watched_events])
    elif artist:
        alert, created = TicketAlert.objects.get_or_create(
            artist=artist,
            event=None,
            email=email,
            defaults=defaults,
        )
    else:
        alert = TicketAlert.objects.filter(
            artist__isnull=True, event__isnull=True, email__iexact=email, query__iexact=query,
        ).first()
        created = alert is None
        if created:
            try:
                with transaction.atomic():
                    alert = TicketAlert.objects.create(email=email, query=query, **defaults)
            except IntegrityError:
                created = False
                alert = TicketAlert.objects.filter(
                    artist__isnull=True, event__isnull=True, email__iexact=email, query__iexact=query,
                ).first()

    update_fields = []
    if not created:
        if phone and alert.phone != phone:
            alert.phone = phone
            update_fields.append('phone')
        if full_name and alert.full_name != full_name:
            alert.full_name = full_name
            update_fields.append('full_name')
        if linked_user and alert.user_id != linked_user.pk:
            alert.user = linked_user
            update_fields.append('user')
        if alert.desired_quantity != desired_quantity:
            alert.desired_quantity = desired_quantity
            update_fields.append('desired_quantity')
        if update_fields:
            alert.save(update_fields=update_fields)

    if not created:
        return Response(
            {
                'message': 'You are already subscribed to this alert',
                'alert': TicketAlertSerializer(alert).data,
            },
            status=status.HTTP_200_OK,
        )

    alert.refresh_from_db()
    return Response(
        {'message': 'Successfully subscribed to ticket alerts', 'alert': TicketAlertSerializer(alert).data},
        status=status.HTTP_201_CREATED,
    )


# Backward-compatible alias
create_ticket_alert = subscribe_ticket_alert


@api_view(['GET'])
@permission_classes([AllowAny])
@throttle_classes([AlertUnsubscribeScopedThrottle])
def unsubscribe_ticket_alert(request, token):
    """GET /api/users/alerts/unsubscribe/<token>/ — signed link from waitlist emails."""
    from .signals import read_alert_unsubscribe_token

    alert_id = read_alert_unsubscribe_token(token)
    if alert_id is None:
        return HttpResponse(status=400)
    TicketAlert.objects.filter(pk=alert_id).delete()
    return HttpResponse(
        '<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta name="robots" content="noindex"><title>TradeTix</title></head>'
        '<body style="font-family:sans-serif;text-align:center;padding:2rem">'
        '<p>הוסרת בהצלחה מרשימת ההמתנה. לא נשלח אליך עוד עדכונים על האירוע הזה.</p>'
        '</body></html>',
        content_type='text/html; charset=utf-8',
    )


@csrf_exempt
@api_view(['GET'])
@permission_classes([AllowAny])
def secret_run_seed_dummy_tickets(request):
    """
    Dev-only hook to trigger `seed_dummy_tickets`. Disabled when DEBUG=False.
    Requires SEED_ENDPOINT_SECRET + matching X-Seed-Secret header even in DEBUG.
    """
    if not settings.DEBUG:
        return Response({'detail': 'Not found.'}, status=status.HTTP_404_NOT_FOUND)
    expected = (os.environ.get('SEED_ENDPOINT_SECRET') or '').strip()
    provided = (request.headers.get('X-Seed-Secret') or '').strip()
    if not expected or not provided or not secrets.compare_digest(expected, provided):
        return Response({'detail': 'Not found.'}, status=status.HTTP_404_NOT_FOUND)
    call_command('seed_dummy_tickets')
    return Response(
        {'status': 'success', 'message': 'Dummy tickets seeded successfully'},
        status=status.HTTP_200_OK,
    )


def _admin_staff_or_superuser(request):
    """TradeTix admin dashboard + verification: Django staff or superuser."""
    u = getattr(request, 'user', None)
    if not u or not u.is_authenticated:
        return False
    return bool(u.is_staff or u.is_superuser)


def _optional_seating_from_request(request):
    return optional_seating_from_request(request)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def admin_dashboard_stats(request):
    """
    Aggregated platform metrics for admin control panel.
    Platform fees = buyer_service_fee + seller_service_fee per order (rates from settings), in listing currency.
    totals_ils_* uses FX_RATES_TO_ILS (see settings / env FX_USD_ILS, etc.).
    """
    if not _admin_staff_or_superuser(request):
        return Response(
            {'error': 'Permission denied. Admin access required.'},
            status=status.HTTP_403_FORBIDDEN,
        )

    from users.exchange_rates import platform_fx_rates_for_api, rollup_fees_and_revenue_ils

    dec = DecimalField(max_digits=14, decimal_places=2)
    zero = Value(Decimal('0'), dec)
    buyer_part = Coalesce(F('buyer_service_fee'), zero)
    seller_part = Coalesce(F('seller_service_fee'), zero)
    fee_expr = buyer_part + seller_part
    rev_expr = Coalesce(F('total_paid_by_buyer'), F('total_amount'), zero)
    paid_qs = Order.objects.filter(status__in=['paid', 'completed'])
    start_today = timezone.now().replace(hour=0, minute=0, second=0, microsecond=0)
    paid_today = paid_qs.filter(created_at__gte=start_today)

    def _metrics_by_currency(qs):
        by_currency = {}
        for row in qs.values('currency').annotate(
            revenue=Sum(rev_expr, output_field=dec),
            fees=Sum(fee_expr, output_field=dec),
            tickets_sold=Sum('quantity'),
        ):
            cur = str(row['currency'] or 'ILS').strip().upper()
            by_currency[cur] = {
                'revenue': str(row['revenue'] or Decimal('0')),
                'platform_fees': str(row['fees'] or Decimal('0')),
                'tickets_sold': int(row['tickets_sold'] or 0),
            }
        total_tickets = qs.aggregate(t=Sum('quantity'))['t'] or 0
        out = {
            'tickets_sold': int(total_tickets),
            'by_currency': by_currency,
            'totals_ils': rollup_fees_and_revenue_ils(by_currency),
            'fx_rates_to_ils': platform_fx_rates_for_api(),
        }
        return out

    return Response(
        {
            'today': _metrics_by_currency(paid_today),
            'all_time': _metrics_by_currency(paid_qs),
        }
    )


ADMIN_BUYER_PHONE_UNSPECIFIED = 'לא צוין'


def order_buyer_phone_display(order) -> str:
    """Admin table phone: registered user phone, else guest_phone, else 'לא צוין'."""
    try:
        user = None
        if getattr(order, 'user_id', None):
            try:
                user = order.user
            except Exception:
                user = None
        if user is not None:
            phone = str(getattr(user, 'phone_number', None) or '').strip()
            if phone:
                return phone
        guest = str(getattr(order, 'guest_phone', None) or '').strip()
        if guest:
            return guest
    except Exception:
        pass
    return ADMIN_BUYER_PHONE_UNSPECIFIED


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def admin_transactions(request):
    """
    Recent orders for admin review (flat list for dashboard table).
    """
    if not _admin_staff_or_superuser(request):
        return Response(
            {'error': 'Permission denied. Admin access required.'},
            status=status.HTTP_403_FORBIDDEN,
        )

    limit = int(request.query_params.get('limit') or 300)
    limit = max(1, min(limit, 1000))

    orders = (
        Order.objects.select_related('user', 'ticket', 'ticket__seller', 'ticket__event')
        .order_by('-created_at')[:limit]
    )

    rows = []
    for o in orders:
        buyer = '—'
        if o.user_id and o.user:
            buyer = f'{o.user.username} ({o.user.email or "—"})'
        elif o.guest_email:
            buyer = f'אורח ({o.guest_email})'

        seller_name = '—'
        event_nm = (o.event_name or '').strip()
        ids = []
        if o.ticket_ids:
            ids.extend([int(x) for x in o.ticket_ids if x is not None])
        if o.ticket_id:
            ids.insert(0, int(o.ticket_id))
        ids = sorted(set(ids))
        for tid in ids:
            t = o.ticket if (o.ticket_id and int(o.ticket_id) == tid) else None
            if t is None:
                t = Ticket.objects.filter(pk=tid).select_related('seller', 'event').first()
            if t:
                if t.seller:
                    seller_name = t.seller.username
                if not event_nm and t.event:
                    event_nm = t.event.name
                break
        if seller_name == '—' and o.ticket and o.ticket.seller:
            seller_name = o.ticket.seller.username
        if not event_nm and o.ticket and o.ticket.event:
            event_nm = o.ticket.event.name

        amount = o.total_paid_by_buyer if o.total_paid_by_buyer is not None else o.total_amount
        tix_ids_tr = []
        if o.ticket_ids:
            tix_ids_tr.extend([int(x) for x in o.ticket_ids if x is not None])
        if o.ticket_id:
            tix_ids_tr.append(int(o.ticket_id))
        tix_ids_tr = sorted(set(tix_ids_tr))
        receipt_links = []
        for tid in tix_ids_tr:
            rt = Ticket.objects.filter(pk=tid).only('id', 'receipt_file').first()
            if rt and rt.receipt_file:
                receipt_links.append(
                    {
                        'ticket_id': rt.id,
                        'url': request.build_absolute_uri(
                            f'/api/users/tickets/{rt.id}/download_receipt/'
                        ),
                    }
                )

        ocur = str(o.currency or 'ILS').strip().upper()
        rows.append(
            {
                'id': o.id,
                'buyer': buyer,
                'buyer_phone': order_buyer_phone_display(o),
                'seller': seller_name,
                'event_name': event_nm or '—',
                'amount': str(amount) if amount is not None else '0',
                'currency': ocur,
                'price_ils': str(amount) if amount is not None else '0',
                'quantity': o.quantity,
                'status': o.status,
                'payout_status': o.payout_status,
                'created_at': o.created_at.isoformat() if o.created_at else None,
                'receipts': receipt_links,
            }
        )

    return Response({'count': len(rows), 'transactions': rows})


def _ticket_held_by_someone_else(ticket, order) -> bool:
    """True when a reserved ticket's cart hold belongs to a buyer other than ``order``'s."""
    if ticket.reserved_by_id:
        return ticket.reserved_by_id != order.user_id
    hold_email = (ticket.reservation_email or '').strip().lower()
    if hold_email:
        return hold_email != (order.guest_email or '').strip().lower()
    return False


@csrf_required
@api_view(['POST'])
@permission_classes([IsAuthenticated])
def admin_cancel_order(request, order_id):
    """
    Admin: cancel an order, release inventory / escrow holds.
    Paid orders keep their tickets off the market (rejected); the buyer still holds the file.
    """
    if not _admin_staff_or_superuser(request):
        return Response(
            {'error': 'Permission denied. Admin access required.'},
            status=status.HTTP_403_FORBIDDEN,
        )

    fraud = request.data.get('fraud') is True or str(request.data.get('fraud', '')).lower() in (
        '1',
        'true',
        'yes',
    )

    was_paid = False
    extra_message = ''
    try:
        with transaction.atomic():
            order = Order.objects.select_for_update().filter(pk=order_id).first()
            if not order:
                return Response({'error': 'Order not found.'}, status=status.HTTP_404_NOT_FOUND)
            if order.status == 'cancelled':
                return Response({'error': 'Order is already cancelled.'}, status=status.HTTP_400_BAD_REQUEST)

            if order.status == 'pending_payment':
                if order.held_ticket_id and order.held_quantity:
                    ht = Ticket.objects.select_for_update().get(pk=order.held_ticket_id)
                    ht.available_quantity = (ht.available_quantity or 0) + int(order.held_quantity)
                    if (ht.available_quantity or 0) > 0:
                        ht.status = 'active'
                    clear_cart_hold_fields(ht)
                    ht.save(
                        update_fields=[
                            'available_quantity',
                            'status',
                            'reserved_at',
                            'locked_until',
                            'reserved_by',
                            'reservation_email',
                            'updated_at',
                        ]
                    )
                else:
                    _release_pending_payment_group_reservations(order.ticket_ids, order=order)

            elif order.status in ('paid', 'completed'):
                ids = [int(x) for x in (order.ticket_ids or []) if x is not None]
                if order.ticket_id:
                    ids.append(int(order.ticket_id))
                ids = sorted(set(ids))
                # The buyer still holds the ticket file until refunded: never relist it.
                target = 'rejected'
                for tid in ids:
                    t = Ticket.objects.select_for_update().filter(pk=tid).first()
                    if not t:
                        continue
                    if t.status not in ('sold', 'pending_payout', 'paid_out', 'reserved'):
                        continue
                    if t.status == 'reserved' and _ticket_held_by_someone_else(t, order):
                        # Remaining units of a multi-quantity listing sit in another buyer's cart.
                        continue
                    if target == 'rejected':
                        t.status = 'rejected'
                        t.available_quantity = 0
                    else:
                        t.status = 'active'
                        t.available_quantity = max(1, int(t.available_quantity or 0) or 1)
                    t.reserved_at = None
                    t.locked_until = None
                    t.reserved_by = None
                    t.reservation_email = None
                    t.save(
                        update_fields=[
                            'status',
                            'available_quantity',
                            'reserved_at',
                            'locked_until',
                            'reserved_by',
                            'reservation_email',
                            'updated_at',
                        ]
                    )
                if order.related_offer_id:
                    Offer.objects.filter(pk=order.related_offer_id, status='accepted').update(
                        status='rejected'
                    )
                was_paid = True
                # Money was captured: cancel the seller payout (reverses the wallet credit);
                # a transferred / non-reversible payout becomes a manual clawback.
                from django.core.exceptions import ValidationError as DjangoValidationError
                from users.models import SellerPayout
                from users.payments import CLAWBACK_MARKER, _add_order_marker, _refund_staff_alert
                from wallets.services import cancel_seller_payout

                payout = SellerPayout.objects.select_for_update().filter(order_id=order.pk).first()
                clawback = None
                if payout is not None:
                    if payout.payout_status == SellerPayout.PayoutStatus.TRANSFERRED:
                        clawback = f'{CLAWBACK_MARKER} payout={payout.pk} transferred'
                        extra_message = ' Seller payout was already transferred: manual clawback required.'
                    else:
                        try:
                            with transaction.atomic():
                                cancel_seller_payout(
                                    payout,
                                    reason=f'admin cancel order #{order.pk}',
                                    acting_user=request.user,
                                )
                        except DjangoValidationError:
                            clawback = f'{CLAWBACK_MARKER} payout={payout.pk} reversal_failed'
                            extra_message = ' Seller wallet reversal failed: manual clawback required.'
                    payout.refresh_from_db()
                from users.payments import _release_refunded_order_promos

                _release_refunded_order_promos(order, payout)

            elif order.status == 'pending':
                pass
            else:
                return Response(
                    {'error': f'Cannot cancel order in status {order.status}.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            order.status = 'needs_refund' if was_paid else 'cancelled'
            order.payout_status = 'locked'
            from users.coupons import release_coupon_redemption

            release_coupon_redemption(order)
            order.payout_eligible_date = None
            order.payment_confirm_token = None
            save_fields = [
                'status',
                'payout_status',
                'payout_eligible_date',
                'payment_confirm_token',
                'updated_at',
            ]
            if was_paid:
                save_fields += _add_order_marker(order, 'admin_cancel', set_at=True)
                if clawback:
                    save_fields += _add_order_marker(order, clawback)
            order.save(update_fields=sorted(set(save_fields)))
            if was_paid:
                _refund_staff_alert(
                    f'הזמנה #{order.pk} בוטלה על ידי מנהל - נדרש החזר PayMe',
                    'admin_cancel: refund the buyer in PayMe (full amount incl. fee '
                    f'{order.total_paid_by_buyer or order.total_amount}).'
                    + (' ' + extra_message.strip() if extra_message else ''),
                    order_id=order.pk,
                    order=order,
                )

        order.refresh_from_db()
        return Response(
            {
                'success': True,
                'message': 'Order cancelled.'
                + (' Buyer refund required in PayMe.' if was_paid else '')
                + extra_message,
                'order': OrderSerializer(order, context={'request': request}).data,
            }
        )
    except Ticket.DoesNotExist:
        return Response(
            {'error': 'Associated ticket row not found.'},
            status=status.HTTP_400_BAD_REQUEST,
        )


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def admin_pending_tickets(request):
    """
    Admin endpoint to get all pending verification tickets
    Only accessible by staff or superusers
    """
    if not _admin_staff_or_superuser(request):
        return Response(
            {'error': 'Permission denied. Admin access required.'},
            status=status.HTTP_403_FORBIDDEN
        )
    
    pending_tickets = (
        Ticket.objects.filter(status='pending_approval')
        .select_related('seller', 'event', 'event__artist', 'event__venue_place', 'venue_section')
        .prefetch_related('event__venue_place__sections')
        .order_by('-created_at')
    )
    serializer = TicketSerializer(pending_tickets, many=True, context={'request': request})
    tickets = list(serializer.data)

    from .admin_seller_contact import seller_contact_payload

    # Staff-only PII: attach seller contact for outreach when a ticket looks invalid.
    for ticket_data, ticket in zip(tickets, pending_tickets):
        contact = seller_contact_payload(ticket.seller)
        ticket_data['seller_contact'] = contact
        ticket_data['seller_full_name'] = contact['full_name']
        ticket_data['seller_email'] = contact['email']
        ticket_data['seller_phone'] = contact['phone_number']
        ticket_data['seller_phone_number'] = contact['phone_number']

    if request.user.is_staff:
        from .admin_pdf_url import get_ticket_pdf_admin_url, get_ticket_receipt_admin_url

        for ticket_data, ticket in zip(tickets, pending_tickets):
            ticket_data['ticket_file_url'] = get_ticket_pdf_admin_url(ticket)
            ticket_data['receipt_file_url'] = get_ticket_receipt_admin_url(ticket)
            ticket_data['ticket_file_kind'] = ticket_file_kind(ticket)
            ticket_data['extracted_pdf_text'] = extract_ticket_pdf_text(ticket)

    return Response({
        'count': pending_tickets.count(),
        'tickets': tickets
    }, status=status.HTTP_200_OK)


@csrf_required
@api_view(['POST'])
@permission_classes([IsAuthenticated])
def admin_approve_ticket(request, ticket_id):
    """
    Admin endpoint to approve a pending ticket (change status to 'active')
    Only accessible by staff or superusers
    """
    if not _admin_staff_or_superuser(request):
        return Response(
            {'error': 'Permission denied. Admin access required.'},
            status=status.HTTP_403_FORBIDDEN
        )
    
    try:
        ticket = Ticket.objects.select_related('seller', 'event', 'event__venue_place', 'venue_section').get(id=ticket_id)
        
        if ticket.status != 'pending_approval':
            return Response(
                {'error': f'Ticket is not pending approval. Current status: {ticket.status}'},
                status=status.HTTP_400_BAD_REQUEST
            )

        seating = _optional_seating_from_request(request)
        apply_to_group = request_flag(request.data, 'apply_to_group', default=True)
        approve_group = request_flag(request.data, 'approve_group', default=False)
        updates = apply_admin_seating_to_ticket_or_group(
            ticket,
            seating,
            apply_to_group=apply_to_group,
        )

        approved_tickets = []
        for member, seating_fields in updates:
            should_approve = member.pk == ticket.pk or (
                approve_group and member.status == 'pending_approval'
            )
            if should_approve and member.status == 'pending_approval':
                member.status = 'active'
                member.verification_status = 'מאומת'
                member.save(
                    update_fields=['status', 'verification_status', 'updated_at', *seating_fields]
                )
                approved_tickets.append(member)
            elif seating_fields:
                member.save(update_fields=[*seating_fields, 'updated_at'])

        try:
            from .notifications import notify_ticket_approved

            for approved in approved_tickets:
                transaction.on_commit(lambda t=approved: notify_ticket_approved(t))
        except Exception:
            logger.exception('admin_approve_ticket: approval email dispatch failed ticket_id=%s', ticket_id)

        ticket.refresh_from_db()
        serializer = TicketSerializer(ticket, context={'request': request})
        return Response({
            'message': 'Ticket approved successfully',
            'ticket': serializer.data,
            'tickets': TicketSerializer(approved_tickets or [ticket], many=True, context={'request': request}).data,
        }, status=status.HTTP_200_OK)
        
    except Ticket.DoesNotExist:
        return Response(
            {'error': 'Ticket not found'},
            status=status.HTTP_404_NOT_FOUND
        )


@csrf_required
@api_view(['POST'])
@permission_classes([IsAuthenticated])
def admin_update_ticket_seating(request, ticket_id):
    """Save גוש/שורה/כיסא from the admin review queue without changing ticket status."""
    if not _admin_staff_or_superuser(request):
        return Response(
            {'error': 'Permission denied. Admin access required.'},
            status=status.HTTP_403_FORBIDDEN
        )

    seating = _optional_seating_from_request(request)
    if not seating:
        return Response(
            {'error': 'Provide section, row, and/or seat.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        ticket = Ticket.objects.select_related(
            'seller', 'event', 'event__venue_place', 'venue_section'
        ).get(id=ticket_id)
    except Ticket.DoesNotExist:
        return Response({'error': 'Ticket not found'}, status=status.HTTP_404_NOT_FOUND)

    allowed = ('pending_approval', 'active', 'reserved')
    if ticket.status not in allowed:
        return Response(
            {'error': f'Cannot edit seating in state {ticket.status}.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    apply_to_group = request_flag(request.data, 'apply_to_group', default=True)
    updates = apply_admin_seating_to_ticket_or_group(
        ticket,
        seating,
        apply_to_group=apply_to_group,
        allowed_statuses=allowed,
    )
    saved = []
    for member, seating_fields in updates:
        if seating_fields:
            member.save(update_fields=[*seating_fields, 'updated_at'])
        saved.append(member)
    ticket.refresh_from_db()
    serializer = TicketSerializer(ticket, context={'request': request})
    return Response(
        {
            'message': 'Ticket seating updated',
            'ticket': serializer.data,
            'tickets': TicketSerializer(saved, many=True, context={'request': request}).data,
        },
        status=status.HTTP_200_OK,
    )


@csrf_required
@api_view(['POST'])
@permission_classes([IsAuthenticated])
def admin_reject_ticket(request, ticket_id):
    """
    Admin endpoint to reject a pending ticket (change status to 'rejected')
    Only accessible by staff or superusers
    """
    if not _admin_staff_or_superuser(request):
        return Response(
            {'error': 'Permission denied. Admin access required.'},
            status=status.HTTP_403_FORBIDDEN
        )
    
    try:
        ticket = Ticket.objects.get(id=ticket_id)
        
        allowed = ('pending_approval', 'active', 'reserved')
        if ticket.status not in allowed:
            return Response(
                {
                    'error': f'Cannot reject ticket in state {ticket.status}. Allowed: {allowed}',
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Invalidate negotiation / checkout on this listing
        Offer.objects.filter(
            ticket_id=ticket.id,
            status__in=('pending', 'accepted'),
        ).update(status='rejected')

        ticket.status = 'rejected'
        clear_cart_hold_fields(ticket)
        ticket.save()

        serializer = TicketSerializer(ticket, context={'request': request})
        return Response({
            'message': 'Ticket rejected successfully',
            'ticket': serializer.data
        }, status=status.HTTP_200_OK)
        
    except Ticket.DoesNotExist:
        return Response(
            {'error': 'Ticket not found'},
            status=status.HTTP_404_NOT_FOUND
        )


@method_decorator(csrf_exempt, name='dispatch')
class OfferViewSet(viewsets.ModelViewSet):
    """
    ViewSet for Offer model - Bid/Ask Negotiation System
    Rate limited: 10 offers/min to prevent inventory lock spam

    CSRF exempt: cross-origin SPA on Render cannot rely on csrftoken cookie (PSL / third-party
    cookie policies). Mutations are protected by IsAuthenticated + JWT Bearer + CORS allowlist.

    PATCH/PUT/DELETE are disabled — offer state changes only via accept/reject/counter actions.
    """
    serializer_class = OfferSerializer
    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'offers'
    pagination_class = None  # Full negotiation history for dashboard (no 20-item page cut-off)
    http_method_names = ['get', 'post', 'head', 'options']

    def get_throttles(self):
        if getattr(self, 'action', None) in ('accept', 'reject', 'counter'):
            return [OffersMutationScopedThrottle()]
        return super().get_throttles()

    def _annotate_offer_flags(self, queryset):
        """One Exists subquery — avoids N+1 when serializing purchase_completed."""
        return queryset.annotate(
            _purchase_done=Exists(
                Order.objects.filter(
                    related_offer_id=OuterRef('pk'),
                    status__in=['paid', 'completed'],
                )
            )
        )
    
    def get_queryset(self):
        from django.utils import timezone
        from django.db.models import Q
        
        user = self.request.user
        # Get offers received (for sellers) - offers on tickets they own
        if self.action == 'received':
            user_scope = Q(ticket__seller=user)
        # Get offers sent (for buyers) - offers they made
        elif self.action == 'sent':
            user_scope = Q(buyer=user)
        else:
            user_scope = Q(buyer=user) | Q(ticket__seller=user)

        # Auto-expire old pending offers (plain queryset — no select_related on UPDATE)
        Offer.objects.filter(
            user_scope,
            status='pending',
            expires_at__lt=timezone.now(),
        ).update(status='expired')

        queryset = Offer.objects.select_related(
            'buyer',
            'ticket',
            'ticket__seller',
            'ticket__event',
            'ticket__event__artist',
            'ticket__event__venue_place',
            'parent_offer',
            'counter_offer',
        ).filter(user_scope)

        queryset = self._annotate_offer_flags(queryset)
        return queryset.order_by('-created_at')
    
    def perform_create(self, serializer):
        from django.utils import timezone
        from datetime import timedelta
        from rest_framework.exceptions import ValidationError

        ticket = serializer.validated_data['ticket']
        buyer = self.request.user
        ticket_pk = ticket.pk
        requested_quantity = int(serializer.validated_data.get('quantity') or 1)

        with transaction.atomic():
            # Lock the whole listing group so offer quantity validation cannot race
            # a concurrent purchase or another inventory mutation.
            if ticket.listing_group_id:
                locked_tickets = list(
                    Ticket.objects.select_for_update()
                    .filter(
                        listing_group_id=ticket.listing_group_id,
                        seller_id=ticket.seller_id,
                    )
                    .order_by('id')
                )
                ticket_locked = next((row for row in locked_tickets if row.pk == ticket_pk), None)
            else:
                locked_tickets = list(
                    Ticket.objects.select_for_update().filter(pk=ticket_pk)
                )
                ticket_locked = locked_tickets[0] if locked_tickets else None
            if ticket_locked is None:
                raise ValidationError({'ticket': ['This ticket is no longer available.']})

            recent_cutoff = timezone.now() - timedelta(seconds=5)
            if Offer.objects.filter(
                buyer=buyer,
                ticket_id=ticket_pk,
                offer_round_count=0,
                created_at__gte=recent_cutoff,
            ).exists():
                raise ValidationError(
                    {
                        'non_field_errors': [
                            'ההצעה נשלחה זה עתה. המתן רגע לפני ניסיון נוסף.',
                        ]
                    },
                    code='duplicate_offer',
                )

            if ticket_locked.seller_id == buyer.id:
                raise ValidationError(
                    {'ticket': ['You cannot make an offer on your own ticket.']},
                    code='invalid',
                )

            if not bool(getattr(ticket_locked, 'allow_negotiation', True)):
                raise ValidationError(
                    {
                        'non_field_errors': [
                            'המוכר אינו מאפשר הצעות מחיר על מודעה זו.',
                        ]
                    },
                    code='negotiation_disabled',
                )

            prior_offer_qs = Offer.objects.filter(
                buyer=buyer,
                offer_round_count=0,
                status__in=['pending', 'rejected'],
            )
            if listing_group_id := (getattr(ticket_locked, 'listing_group_id', None) or ''):
                prior_offer_qs = prior_offer_qs.filter(
                    ticket__listing_group_id=listing_group_id,
                    ticket__seller_id=ticket_locked.seller_id,
                )
            else:
                prior_offer_qs = prior_offer_qs.filter(ticket_id=ticket_locked.id)
            if prior_offer_qs.count() >= 2:
                raise ValidationError(
                    {
                        'non_field_errors': [
                            'ניתן לשלוח עד 2 הצעות מחיר לכל מודעה (כולל הצעות שנדחו).',
                        ]
                    },
                    code='offer_limit_reached',
                )

            if ticket_locked.listing_group_id:
                available_units = sum(
                    int(row.available_quantity or 0)
                    for row in locked_tickets
                    if row.status == 'active'
                )
            else:
                available_units = (
                    int(ticket_locked.available_quantity or 0)
                    if ticket_locked.status == 'active'
                    else 0
                )
            if requested_quantity > available_units:
                raise ValidationError(
                    {'quantity': ['Not enough tickets are available for this offer.']},
                    code='insufficient_inventory',
                )

            listing_group_id = getattr(ticket_locked, 'listing_group_id', None) or ''
            active_checkout = Offer.objects.filter(
                buyer=buyer,
                status='accepted',
                checkout_expires_at__gt=timezone.now(),
            )
            if listing_group_id:
                active_checkout = active_checkout.filter(
                    ticket__listing_group_id=listing_group_id,
                    ticket__seller_id=ticket_locked.seller_id,
                )
            else:
                active_checkout = active_checkout.filter(ticket_id=ticket_locked.id)
            if active_checkout.exists():
                raise ValidationError(
                    {
                        'non_field_errors': [
                            'כבר קיימת הצעה מאושרת למודעה זו. יש להשלים או להמתין לסיום חלון התשלום.',
                        ]
                    },
                    code='accepted_offer_exists',
                )

            old_pending = Offer.objects.filter(
                buyer=buyer,
                status='pending',
                offer_round_count=0,
            )
            if listing_group_id:
                old_pending = old_pending.filter(ticket__listing_group_id=listing_group_id)
            else:
                old_pending = old_pending.filter(ticket_id=ticket_locked.id)
            updated = old_pending.update(status='rejected')
            if updated:
                logger.info(
                    'Offer leak fix: cancelled %s pending offer(s) for buyer %s on listing %s',
                    updated,
                    buyer.id,
                    listing_group_id or ticket_locked.id,
                )

            if ticket_locked.status != 'active':
                raise PermissionDenied('This ticket is not available for offers.')

            if _is_event_past(ticket_locked):
                raise ValidationError(
                    {'ticket': ['This event has already passed.']},
                    code='invalid',
                )

            expires_at = timezone.now() + timedelta(hours=48)
            offer = serializer.save(
                buyer=buyer,
                ticket=ticket_locked,
                expires_at=expires_at,
                status='pending',
            )

        try:
            from .notifications import notify_new_offer

            notify_new_offer(offer)
        except Exception as e:
            logger.exception('Failed to send offer notification: %s', e)
    
    def _get_offer_recipient(self, offer):
        """Return the user who can accept/reject this offer (the recipient, not the creator)."""
        # Round 0, 2: buyer made the offer → seller is recipient
        # Round 1: seller countered → buyer is recipient
        round_count = getattr(offer, 'offer_round_count', 0)
        if round_count in (0, 2):
            return offer.ticket.seller
        return offer.buyer

    @action(detail=True, methods=['post'])
    def accept(self, request, pk=None):
        """Accept an offer - only the RECIPIENT (not creator) can accept."""
        from datetime import timedelta

        try:
            pk_int = int(pk)
        except (TypeError, ValueError):
            return Response({'error': 'Offer not found.'}, status=status.HTTP_404_NOT_FOUND)

        # Read only enough to discover the listing. The transaction below locks inventory first,
        # then locks all offers for that listing by id, preventing deadlocks between two accepts.
        target = (
            Offer.objects.select_related('ticket')
            .filter(pk=pk_int)
            .filter(Q(buyer=request.user) | Q(ticket__seller=request.user))
            .first()
        )
        if not target:
            return Response({'error': 'Offer not found.'}, status=status.HTTP_404_NOT_FOUND)

        with transaction.atomic():
            ticket_seed = target.ticket
            if ticket_seed.listing_group_id:
                locked_tickets = list(
                    Ticket.objects.select_for_update()
                    .filter(
                        listing_group_id=ticket_seed.listing_group_id,
                        seller_id=ticket_seed.seller_id,
                    )
                    .order_by('id')
                )
            else:
                locked_tickets = list(
                    Ticket.objects.select_for_update()
                    .filter(pk=ticket_seed.pk)
                    .order_by('id')
                )
            if not locked_tickets:
                return Response({'error': HE_TICKET_NOT_AVAILABLE}, status=status.HTTP_404_NOT_FOUND)

            group_ticket_ids = [t.id for t in locked_tickets]
            locked_offers = list(
                Offer.objects.select_for_update()
                .filter(ticket_id__in=group_ticket_ids)
                .order_by('id')
            )
            offer = next((o for o in locked_offers if o.id == pk_int), None)
            if not offer:
                return Response({'error': 'Offer not found.'}, status=status.HTTP_404_NOT_FOUND)

            ticket = next((t for t in locked_tickets if t.id == offer.ticket_id), None)
            if ticket is None:
                return Response({'error': HE_TICKET_NOT_AVAILABLE}, status=status.HTTP_404_NOT_FOUND)

            if offer.buyer_id != request.user.id and ticket.seller_id != request.user.id:
                return Response({'error': 'Offer not found.'}, status=status.HTTP_404_NOT_FOUND)

            round_count = getattr(offer, 'offer_round_count', 0)
            recipient_id = ticket.seller_id if round_count in (0, 2) else offer.buyer_id
            if request.user.pk != recipient_id:
                raise PermissionDenied("Only the recipient of this offer can accept it.")

            if offer.status != 'pending':
                return Response(
                    {'error': HE_OFFER_NOT_PENDING},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if timezone.now() > offer.expires_at:
                offer.status = 'expired'
                offer.save(update_fields=['status'])
                return Response(
                    {'error': HE_OFFER_EXPIRED},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            for t in locked_tickets:
                _sync_expired_cart_reservation(t)

            if ticket.status in ('sold', 'rejected', 'pending_payout', 'paid_out'):
                return Response(
                    {'error': HE_TICKET_NOT_AVAILABLE},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if ticket.status == 'pending_approval':
                return Response(
                    {'error': 'המודעה עדיין ממתינה לאישור.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if _group_reservation_blocks_seller_accept_offer(ticket, offer):
                return Response(
                    {
                        'error': HE_TICKET_HELD_BY_OTHER,
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            needed_qty = int(offer.quantity or 1)
            if ticket.listing_group_id:
                avail = _group_available_units_for_offer_accept(ticket, offer)
                if avail < needed_qty:
                    return Response(
                        {'error': HE_OFFER_NOT_ENOUGH_TICKETS},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
            elif ticket.available_quantity < needed_qty:
                return Response(
                    {'error': HE_OFFER_NOT_ENOUGH_TICKETS},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            offer.status = 'accepted'
            offer.accepted_at = timezone.now()
            offer.checkout_expires_at = timezone.now() + timedelta(hours=24)
            offer.save()

            competing_offer_ids = [
                o.id for o in locked_offers if o.id != offer.id and o.status == 'pending'
            ]
            if competing_offer_ids:
                Offer.objects.filter(id__in=competing_offer_ids).update(status='rejected')

            # Do NOT reserve inventory on accept. An accepted offer is a price agreement with a
            # 24h checkout window — the listing must stay active/visible on the marketplace so
            # other buyers can still purchase at full price. Inventory is locked only when the
            # offer buyer clicks Proceed to Payment (10-minute cart reservation).

        offer.refresh_from_db()
        try:
            from .notifications import notify_offer_accepted

            notify_offer_accepted(offer)
        except Exception:
            logger.exception('accept offer: buyer notification email failed')

        serializer = self.get_serializer(offer)
        return Response(serializer.data, status=status.HTTP_200_OK)
    
    @action(detail=True, methods=['post'])
    def reject(self, request, pk=None):
        """Reject an offer - only the RECIPIENT (not creator) can reject."""
        try:
            pk_int = int(pk)
        except (TypeError, ValueError):
            return Response({'error': 'Offer not found.'}, status=status.HTTP_404_NOT_FOUND)

        target = (
            Offer.objects.select_related('ticket')
            .filter(pk=pk_int)
            .filter(Q(buyer=request.user) | Q(ticket__seller=request.user))
            .first()
        )
        if not target:
            return Response({'error': 'Offer not found.'}, status=status.HTTP_404_NOT_FOUND)

        with transaction.atomic():
            # Keep lock ordering consistent with accept/counter: inventory first, offer second.
            Ticket.objects.select_for_update().get(pk=target.ticket_id)
            offer = (
                Offer.objects.select_for_update()
                .select_related('buyer', 'ticket__seller')
                .filter(pk=pk_int)
                .filter(Q(buyer=request.user) | Q(ticket__seller=request.user))
                .first()
            )
            if not offer:
                return Response({'error': 'Offer not found.'}, status=status.HTTP_404_NOT_FOUND)

            recipient = self._get_offer_recipient(offer)
            if recipient is None or request.user.pk != recipient.pk:
                raise PermissionDenied("Only the recipient of this offer can reject it.")

            if offer.expires_at and timezone.now() > offer.expires_at:
                offer.status = 'expired'
                offer.save(update_fields=['status', 'updated_at'])
                return Response(
                    {'error': HE_OFFER_EXPIRED},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if offer.status != 'pending':
                return Response(
                    {'error': 'This offer is no longer pending.'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            offer.status = 'rejected'
            offer.save(update_fields=['status', 'updated_at'])
        
        serializer = self.get_serializer(offer)
        return Response(serializer.data, status=status.HTTP_200_OK)
    
    @action(detail=True, methods=['post'])
    def counter(self, request, pk=None):
        """Create a counter-offer - enforces round limits and role validation (Ping-Pong rule)."""
        from datetime import timedelta
        from decimal import Decimal

        counter_amount = request.data.get('amount')

        if counter_amount is None or counter_amount == '':
            return Response(
                {'error': 'יש להזין סכום להצעת הנגד.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            counter_amount = Decimal(str(counter_amount))
            if not counter_amount.is_finite() or counter_amount <= 0:
                raise ValueError("Amount must be positive")
        except (ValueError, TypeError, InvalidOperation):
            return Response(
                {'error': 'סכום הצעת הנגד אינו תקין.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        from users.currency import iso4217_for_ticket_listing, quantize_money_decimal
        try:
            pk_int = int(pk)
        except (TypeError, ValueError):
            return Response({'error': 'Offer not found.'}, status=status.HTTP_404_NOT_FOUND)

        target = (
            Offer.objects.select_related('ticket')
            .filter(pk=pk_int)
            .filter(Q(buyer=request.user) | Q(ticket__seller=request.user))
            .first()
        )
        if not target:
            return Response({'error': 'Offer not found.'}, status=status.HTTP_404_NOT_FOUND)

        with transaction.atomic():
            # Lock inventory/listing first, then the offer row. This matches accept() and avoids
            # cross-action deadlocks (accept vs counter) on the same listing.
            ticket = Ticket.objects.select_for_update().get(pk=target.ticket_id)
            offer = (
                Offer.objects.select_for_update()
                .filter(pk=pk_int)
                .filter(Q(buyer=request.user) | Q(ticket__seller=request.user))
                .first()
            )
            if not offer:
                return Response({'error': 'Offer not found.'}, status=status.HTTP_404_NOT_FOUND)

            offer_cur = getattr(offer, 'currency', None) or iso4217_for_ticket_listing(ticket)
            counter_amount = quantize_money_decimal(counter_amount, offer_cur)
            if not counter_amount.is_finite() or counter_amount <= 0:
                return Response(
                    {'error': 'סכום הצעת הנגד אינו תקין.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if offer.expires_at and timezone.now() > offer.expires_at:
                offer.status = 'expired'
                offer.save(update_fields=['status'])
                return Response(
                    {'error': HE_OFFER_EXPIRED},
                    status=status.HTTP_400_BAD_REQUEST
                )

            if offer.status != 'pending':
                return Response(
                    {'error': HE_OFFER_NOT_PENDING},
                    status=status.HTTP_400_BAD_REQUEST
                )

            round_count = getattr(offer, 'offer_round_count', 0)
            if round_count >= 2:
                return Response(
                    {'error': 'הגעתם למספר המקסימלי של סבבי משא ומתן.'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            if round_count == 0:
                if request.user.id != ticket.seller_id:
                    raise PermissionDenied("Only the seller can counter this offer.")
            elif round_count == 1:
                if request.user.id != offer.buyer_id:
                    raise PermissionDenied("Only the buyer can counter this offer.")

            # Mark original as countered
            offer.status = 'countered'
            offer.save(update_fields=['status'])

            # Create new counter-offer (24h strict timer)
            new_round = round_count + 1
            expires_at = timezone.now() + timedelta(hours=24)

            new_offer = Offer.objects.create(
                buyer=offer.buyer,
                ticket=ticket,
                amount=counter_amount,
                currency=offer_cur,
                quantity=offer.quantity,
                offer_round_count=new_round,
                parent_offer=offer,
                status='pending',
                expires_at=expires_at,
            )

        try:
            from .notifications import notify_counter_offer

            notify_counter_offer(new_offer, offer)
        except Exception:
            logger.exception('counter offer: notification email failed')

        serializer = self.get_serializer(new_offer)
        return Response(serializer.data, status=status.HTTP_201_CREATED)
    
    @action(detail=False, methods=['get'], url_path='received')
    def received(self, request):
        """Full history: accepted, rejected, countered, expired — seller view."""
        queryset = self.filter_queryset(self.get_queryset())
        serializer = self.get_serializer(queryset, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=['get'], url_path='sent')
    def sent(self, request):
        """Full history — buyer view."""
        queryset = self.filter_queryset(self.get_queryset())
        serializer = self.get_serializer(queryset, many=True)
        return Response(serializer.data)


@method_decorator(csrf_required, name='dispatch')
class EventRequestViewSet(viewsets.GenericViewSet, viewsets.mixins.CreateModelMixin):
    """
    Logged-in sellers request a missing event/artist (Sell flow growth).
    """
    queryset = EventRequest.objects.select_related('user').all()
    serializer_class = EventRequestSerializer
    permission_classes = [IsAuthenticated]


@method_decorator(csrf_required, name='dispatch')
class ContactMessageViewSet(viewsets.GenericViewSet, viewsets.mixins.CreateModelMixin):
    """
    ViewSet for ContactMessage - allows unauthenticated POST requests
    """
    queryset = ContactMessage.objects.all()
    serializer_class = ContactMessageSerializer
    permission_classes = [AllowAny]  # No authentication required


# ── Analytics ─────────────────────────────────────────────────────────────────

_VALID_ANALYTICS_TYPES = frozenset(
    ['page_view', 'checkout_start', 'checkout_complete', 'offer_submitted', 'ticket_viewed']
)


ANALYTICS_TRACK_MAX_BODY_BYTES = 8192


@api_view(['POST'])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([AnalyticsTrackScopedThrottle])
def track_analytics_event(request):
    """
    Log a single analytics event from the frontend.

    No authentication: the SPA posts via navigator.sendBeacon, which carries the
    JWT cookie but cannot add an X-CSRFToken header, so cookie auth rejected every
    event from logged-in visitors with 403. Events are stored anonymously
    (session_id + hashed IP); the endpoint only writes an analytics row.
    Intentionally lenient: unknown/missing fields are silently coerced so a bad
    payload from the client never causes an unhandled error.
    Returns 204 No Content on success.
    """
    import hashlib
    import json

    # sendBeacon payloads are tiny; drop anything big before DRF parses it.
    try:
        content_length = int(request.META.get('CONTENT_LENGTH') or 0)
    except (TypeError, ValueError):
        content_length = 0
    if content_length > ANALYTICS_TRACK_MAX_BODY_BYTES:
        return Response(status=status.HTTP_204_NO_CONTENT)

    session_id = str(request.data.get('session_id', '') or '')[:64].strip()
    path = str(request.data.get('path', '') or '')[:500].strip()
    event_type = str(request.data.get('event_type', 'page_view') or 'page_view')
    if event_type not in _VALID_ANALYTICS_TYPES:
        event_type = 'page_view'

    event_data = request.data.get('event_data') or {}
    if not isinstance(event_data, dict):
        event_data = {}
    try:
        if len(json.dumps(event_data, default=str)) > 2000:
            event_data = {}
    except (TypeError, ValueError):
        event_data = {}

    if not session_id or not path:
        return Response(status=status.HTTP_204_NO_CONTENT)

    # Hash the client IP so we can count unique visitors without storing raw PII.
    from .consent import client_ip_from_meta

    raw_ip = client_ip_from_meta(request.META)
    ip_hash = hashlib.sha256(raw_ip.encode()).hexdigest()[:32] if raw_ip else ''

    AnalyticsEvent.objects.create(
        session_id=session_id,
        path=path,
        event_type=event_type,
        event_data=event_data,
        ip_hash=ip_hash,
        user=None,
    )
    return Response(status=status.HTTP_204_NO_CONTENT)
