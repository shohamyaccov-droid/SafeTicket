import json
import re
from decimal import Decimal

from rest_framework import serializers
from django.contrib.auth.password_validation import validate_password
from django.utils import timezone
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from django.db.models import Min, Sum, Q
from .models import (
    User,
    Order,
    Ticket,
    Event,
    Artist,
    TicketAlert,
    Offer,
    ContactMessage,
    EventRequest,
    Venue,
    VenueSection,
)
from .schema_compat import safe_event_high_demand_bool
from .currency import (
    iso4217_for_country,
    currency_symbol,
    money_amount_for_api,
    iso4217_for_ticket_listing,
    quantize_money_decimal,
)


def normalize_required_phone(value, *, field_label='מספר טלפון'):
    """API-level required phone: non-blank, at least 9 digits. Model null/blank stays unchanged."""
    s = (value or '').strip()
    digits = ''.join(ch for ch in s if ch.isdigit())
    if not s or len(digits) < 9:
        raise serializers.ValidationError(f'נא להזין {field_label} תקין (לפחות 9 ספרות).')
    if len(digits) > 15:
        raise serializers.ValidationError(f'נא להזין {field_label} תקין.')
    return s


def build_profile_orders_serialization_context(request, orders_queryset):
    """
    Select-related orders + one batched ticket fetch for ProfileOrderSerializer
    (avoids N+1 in get_tickets / get_status_timeline).
    """
    orders = list(
        orders_queryset.select_related(
            'ticket',
            'ticket__event',
            'ticket__event__artist',
            'ticket__event__venue_place',
            'ticket__venue_section',
            'related_offer',
        )
    )
    ticket_ids = set()
    for o in orders:
        if o.ticket_id:
            ticket_ids.add(o.ticket_id)
        for tid in (o.ticket_ids or []):
            try:
                ticket_ids.add(int(tid))
            except (TypeError, ValueError):
                pass
    profile_tickets_by_id = {}
    if ticket_ids:
        profile_tickets_by_id = {
            t.id: t
            for t in Ticket.objects.filter(id__in=ticket_ids).select_related(
                'event', 'event__artist', 'event__venue_place', 'venue_section'
            )
        }
    return {
        'request': request,
        'profile_tickets_by_id': profile_tickets_by_id,
    }, orders


def build_listing_primary_order_map(listings):
    """
    Map ticket id → latest paid Order for sold listings (ProfileListingSerializer).
    Single forward scan of recent orders instead of one query per listing.
    """
    sold_ids = {
        t.id
        for t in listings
        if getattr(t, 'status', None) in ('sold', 'pending_payout', 'paid_out')
    }
    if not sold_ids:
        return {}
    orders = (
        Order.objects.filter(status__in=['paid', 'completed'])
        .order_by('created_at')
        .select_related('ticket')[:3000]
    )
    ticket_to_order = {}
    for o in orders:
        touched = []
        if o.ticket_id:
            touched.append(o.ticket_id)
        for x in (o.ticket_ids or []):
            try:
                touched.append(int(x))
            except (TypeError, ValueError):
                pass
        for tid in touched:
            if tid in sold_ids:
                ticket_to_order[tid] = o
    return ticket_to_order


def round_shekel_price(value):
    """Whole shekels for ticket face value (matches Ticket.save rounding)."""
    from decimal import Decimal, ROUND_HALF_UP
    if value is None:
        return None
    return Decimal(str(value)).quantize(Decimal('1'), rounding=ROUND_HALF_UP)


def price_as_int_for_json(value):
    """Whole shekels as int in API JSON (222, not 221.99)."""
    if value is None:
        return None
    from decimal import Decimal
    return int(Decimal(str(value)).quantize(Decimal('1')))


def user_can_access_ticket_pdf(user, ticket) -> bool:
    """Same rules as TicketViewSet.download_pdf: seller, staff, or buyer with paid/completed order."""
    if not user or not user.is_authenticated:
        return False
    if getattr(user, 'is_superuser', False):
        return True
    if getattr(user, 'is_staff', False) and user.is_staff:
        return True
    if ticket.seller_id == user.id:
        return True
    email = (getattr(user, 'email', None) or '').strip()
    q = Q(user=user)
    # Unverified signups must not inherit guest purchases that share an email address.
    if email and getattr(user, 'is_email_verified', False):
        q |= Q(guest_email__iexact=email)
    qs = Order.objects.filter(q, status__in=['paid', 'completed']).only(
        'ticket_id', 'ticket_ids', 'guest_email', 'user_id'
    )
    for o in qs.iterator():
        if o.covers_ticket(ticket.id):
            return True
    return False


def user_can_access_ticket_receipt(user, ticket) -> bool:
    """Proof of purchase: seller, superuser, or staff (not public / not buyers)."""
    if not user or not user.is_authenticated:
        return False
    if getattr(user, 'is_superuser', False):
        return True
    if getattr(user, 'is_staff', False):
        return True
    if ticket.seller_id == user.id:
        return True
    return False


def cloudinary_unsigned_https_image_url(fieldfile):
    """
    Unsigned https:// delivery URL from FieldFile.name (public_id).
    Signed URLs can be wrong for some uploads; storage-backed FieldFile.url is preferred in resolved_image_url.
    """
    from django.conf import settings

    if not fieldfile or not getattr(settings, 'USE_CLOUDINARY', False):
        return None
    name = (getattr(fieldfile, 'name', None) or '').strip()
    if not name:
        return None
    try:
        import cloudinary.utils
    except ImportError:
        return None

    public_id = name.replace('\\', '/')
    for opts in (
        {'resource_type': 'image', 'secure': True},
        {'resource_type': 'image', 'type': 'upload', 'secure': True},
    ):
        try:
            url, _ = cloudinary.utils.cloudinary_url(public_id, **opts)
            if url and str(url).startswith('https://'):
                return str(url)
        except Exception:
            continue
    return None


def resolved_image_url(request, fieldfile):
    """
    Prefer the storage layer URL (django-cloudinary-storage knows folder/version/delivery).
    Fallback: unsigned Cloudinary URL from public_id. Avoid signed URLs — they often 401/404 for some assets.
    """
    if not fieldfile:
        return None
    from django.conf import settings

    raw = None
    try:
        raw = fieldfile.url
    except (ValueError, AttributeError):
        raw = None
    if raw:
        s = str(raw).strip()
        if s.startswith('https://') or s.startswith('http://'):
            return s
        if s.startswith('//'):
            return f'https:{s}'
        if request and s.startswith('/'):
            try:
                return request.build_absolute_uri(s)
            except Exception:
                pass
    if getattr(settings, 'USE_CLOUDINARY', False):
        u = cloudinary_unsigned_https_image_url(fieldfile)
        if u:
            return u
    if raw and request and not str(raw).startswith('http'):
        try:
            return request.build_absolute_uri(str(raw).strip())
        except Exception:
            pass
    return None


def absolute_file_url(request, fieldfile):
    """Same resolution as resolved_image_url (single code path for catalog media)."""
    return resolved_image_url(request, fieldfile)


def artist_effective_image_field(artist):
    """
    Single source of truth for artist visuals: cover (banner) first, then profile image.
    Lets Shoham upload once on the artist and reuse everywhere.
    """
    if not artist:
        return None
    if getattr(artist, 'cover_image', None):
        return artist.cover_image
    if getattr(artist, 'image', None):
        return artist.image
    return None


def event_effective_image_field(event):
    """
    Event card/detail image: event-specific upload wins; else artist cover, then artist image.
    """
    if not event:
        return None
    if getattr(event, 'image', None):
        return event.image
    return artist_effective_image_field(getattr(event, 'artist', None))


def artist_image_file_candidates(artist):
    """
    Cover (banner) first, then profile image — same order as artist_effective_image_field,
    but returned as separate candidates so we can skip a broken cover and still use profile.
    """
    if not artist:
        return []
    out = []
    for attr in ('cover_image', 'image'):
        ff = getattr(artist, attr, None)
        if ff and getattr(ff, 'name', None):
            out.append(ff)
    return out


def first_resolved_image_url_for_artist(request, artist):
    for ff in artist_image_file_candidates(artist):
        u = resolved_image_url(request, ff)
        if u:
            return u
    return None


def first_resolved_image_url_for_event(request, event):
    if not event:
        return None
    if getattr(event, 'image', None) and getattr(event.image, 'name', None):
        u = resolved_image_url(request, event.image)
        if u:
            return u
    return first_resolved_image_url_for_artist(request, getattr(event, 'artist', None))


class UserRegistrationSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, required=True, validators=[validate_password])
    password2 = serializers.CharField(write_only=True, required=True)
    first_name = serializers.CharField(required=False, allow_blank=True, max_length=150)
    last_name = serializers.CharField(required=False, allow_blank=True, max_length=150)
    phone_number = serializers.CharField(required=True, allow_blank=False, max_length=30)
    agreed_to_marketing = serializers.BooleanField(required=False, default=False)
    
    class Meta:
        model = User
        fields = (
            'username', 'email', 'password', 'password2', 'first_name', 'last_name',
            'phone_number', 'agreed_to_marketing',
        )
        extra_kwargs = {
            'email': {'required': True, 'allow_blank': False},
            'first_name': {'required': False, 'allow_blank': True},
            'last_name': {'required': False, 'allow_blank': True},
        }

    def validate_email(self, value):
        s = (value or '').strip()
        if not s:
            raise serializers.ValidationError('נא להזין אימייל.')
        if User.objects.filter(email__iexact=s).exists():
            raise serializers.ValidationError('כתובת האימייל כבר רשומה במערכת.')
        return s

    def validate_phone_number(self, value):
        return normalize_required_phone(value)

    def validate_first_name(self, value):
        return (value or '').strip()

    def validate_last_name(self, value):
        return (value or '').strip()
    
    def validate(self, attrs):
        if attrs['password'] != attrs['password2']:
            raise serializers.ValidationError({"password": "Password fields didn't match."})
        return attrs
    
    def validate_agreed_to_marketing(self, value):
        from users.consent import is_explicit_marketing_opt_in

        return is_explicit_marketing_opt_in(value)

    def create(self, validated_data):
        validated_data.pop('password2')
        from users.consent import is_explicit_marketing_opt_in, request_client_ip
        from django.utils import timezone

        opted = is_explicit_marketing_opt_in(validated_data.get('agreed_to_marketing', False))
        extra = {}
        if opted:
            extra['marketing_opt_in_at'] = timezone.now()
            extra['marketing_opt_in_ip'] = request_client_ip(self.context.get('request'))
        user = User.objects.create_user(
            username=validated_data['username'],
            email=validated_data['email'],
            password=validated_data['password'],
            first_name=validated_data.get('first_name', ''),
            last_name=validated_data.get('last_name', ''),
            role='buyer',
            phone_number=validated_data['phone_number'],
            agreed_to_marketing=opted,
            is_email_verified=False,
            **extra,
        )
        return user


def mask_payout_details(raw) -> str:
    """Read-only view of the payout JSON: sensitive numbers keep only their last 4 digits."""
    raw = (raw or '').strip() if isinstance(raw, str) else ''
    if not raw:
        return ''
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return ''
    if not isinstance(data, dict):
        return ''
    for key in ('account_number', 'id_number'):
        value = str(data.get(key) or '')
        if value:
            data[key] = '****' + value[-4:]
    return json.dumps(data, ensure_ascii=False)


class UserSerializer(serializers.ModelSerializer):
    is_verified_seller = serializers.BooleanField(read_only=True)
    is_email_verified = serializers.BooleanField(read_only=True)
    has_payout_details = serializers.BooleanField(read_only=True)
    profile_image = serializers.SerializerMethodField()
    full_name = serializers.SerializerMethodField()
    payout_details = serializers.SerializerMethodField()

    def get_payout_details(self, obj):
        return mask_payout_details(getattr(obj, 'payout_details', ''))

    def get_profile_image(self, obj):
        try:
            field = getattr(obj, 'profile_image', None)
            if not field:
                return None
            return resolved_image_url(self.context.get('request'), field)
        except Exception:
            return None

    def get_full_name(self, obj):
        first = (getattr(obj, 'first_name', None) or '').strip()
        last = (getattr(obj, 'last_name', None) or '').strip()
        return f'{first} {last}'.strip()

    class Meta:
        model = User
        fields = (
            'id', 'username', 'email', 'role', 'first_name', 'last_name', 'full_name',
            'phone_number', 'payout_details',
            'payout_method', 'bit_phone_number', 'has_payout_details',
            'accepted_escrow_terms', 'agreed_to_marketing', 'profile_image', 'is_verified_seller', 'is_email_verified',
            'is_superuser', 'is_staff', 'date_joined',
        )
        read_only_fields = (
            'id', 'date_joined', 'is_verified_seller', 'is_email_verified', 'is_superuser', 'is_staff',
            'accepted_escrow_terms', 'agreed_to_marketing', 'full_name', 'has_payout_details',
        )


class UpgradeToSellerSerializer(serializers.Serializer):
    """
    Buyer → seller onboarding. Bank payout is stored as JSON in User.payout_details
    (Israeli clearing-house style fields).
    """

    phone_number = serializers.CharField(max_length=30, required=True)
    payout_method = serializers.ChoiceField(choices=['bank', 'bit'], required=False, default='bank')
    bit_phone_number = serializers.CharField(max_length=20, required=False, allow_blank=True, allow_null=True)
    account_holder_name = serializers.CharField(max_length=200, required=True, trim_whitespace=True)
    id_number = serializers.CharField(
        max_length=20, required=False, allow_blank=True, allow_null=True, trim_whitespace=True,
    )
    bank_name_or_code = serializers.CharField(max_length=120, required=False, allow_blank=True, trim_whitespace=True)
    branch_number = serializers.CharField(max_length=20, required=False, allow_blank=True, trim_whitespace=True)
    account_number = serializers.CharField(max_length=30, required=False, allow_blank=True, trim_whitespace=True)
    accepted_escrow_terms = serializers.BooleanField(required=True)

    def validate_phone_number(self, value):
        return normalize_required_phone(value)

    def validate_bit_phone_number(self, value):
        if value in (None, ''):
            return ''
        digits = ''.join(ch for ch in str(value) if ch.isdigit())
        if digits.startswith('972'):
            digits = '0' + digits[3:]
        if not (digits.startswith('05') and len(digits) == 10):
            raise serializers.ValidationError('נא להזין מספר טלפון ביט ישראלי תקין.')
        return digits

    def validate_accepted_escrow_terms(self, value):
        if not value:
            raise serializers.ValidationError('יש לאשר את תנאי שחרור התשלום.')
        return value

    def validate_account_holder_name(self, value):
        s = (value or '').strip()
        if len(s) < 2:
            raise serializers.ValidationError('נא להזין שם בעל חשבון מלא.')
        return s

    def validate_id_number(self, value):
        if value in (None, ''):
            return ''
        raw = str(value).replace('-', '').replace(' ', '')
        if not raw.isdigit() or not (5 <= len(raw) <= 9):
            raise serializers.ValidationError('תעודת זהות חייבת להכיל ספרות בלבד.')
        return ''

    def validate_branch_number(self, value):
        s = (value or '').strip()
        if s == '':
            return s
        if not s.isdigit():
            raise serializers.ValidationError('מספר סניף חייב להכיל ספרות בלבד.')
        if len(s) < 1 or len(s) > 10:
            raise serializers.ValidationError('נא להזין מספר סניף תקין.')
        return s

    def validate_account_number(self, value):
        s = (value or '').strip()
        if s == '':
            return s
        if not s.isdigit():
            raise serializers.ValidationError('מספר חשבון חייב להכיל ספרות בלבד.')
        if len(s) < 4 or len(s) > 20:
            raise serializers.ValidationError('נא להזין מספר חשבון תקין.')
        return s

    def validate_bank_name_or_code(self, value):
        s = (value or '').strip()
        if s == '':
            return s
        if len(s) < 1:
            raise serializers.ValidationError('נא לציין בנק (שם או מספר).')
        return s

    def validate(self, attrs):
        attrs.pop('id_number', None)
        payout_method = attrs.get('payout_method') or 'bank'
        bit_phone = attrs.get('bit_phone_number', '')

        if payout_method == 'bit':
            if not bit_phone:
                raise serializers.ValidationError({'bit_phone_number': 'נא להזין מספר טלפון לביט.'})
            payload = {
                'payout_method': 'bit',
                'bit_phone_number': bit_phone,
                'account_holder_name': attrs['account_holder_name'].strip(),
            }
        else:
            if not attrs.get('bank_name_or_code'):
                raise serializers.ValidationError({'bank_name_or_code': 'נא לציין בנק (שם או מספר).'})
            if not attrs.get('branch_number'):
                raise serializers.ValidationError({'branch_number': 'נא להזין מספר סניף.'})
            if not attrs.get('account_number'):
                raise serializers.ValidationError({'account_number': 'נא להזין מספר חשבון.'})
            payload = {
                'payout_method': 'bank',
                'account_holder_name': attrs['account_holder_name'].strip(),
                'bank_name_or_code': attrs['bank_name_or_code'].strip(),
                'branch_number': attrs['branch_number'],
                'account_number': attrs['account_number'],
            }
        dumped = json.dumps(payload, ensure_ascii=False)
        if len(dumped) > 8000:
            raise serializers.ValidationError('פרטי הבנק ארוכים מדי — נא לקצר.')
        attrs['payout_details'] = dumped
        return attrs


class CustomTokenObtainPairSerializer(TokenObtainPairSerializer):
    @classmethod
    def get_token(cls, user):
        token = super().get_token(user)
        # JWT payload must be JSON-serializable (no lazy proxies / odd types).
        token['role'] = str(getattr(user, 'role', '') or '')
        token['username'] = str(getattr(user, 'username', '') or '')
        return token


class AnnouncementBannerSerializer(serializers.Serializer):
    banner_text = serializers.CharField()
    is_active = serializers.BooleanField()



class OrderSerializer(serializers.ModelSerializer):
    ticket_info = serializers.SerializerMethodField()
    tickets = serializers.SerializerMethodField()
    quantity = serializers.IntegerField(default=1, min_value=1, max_value=10)
    agreed_to_marketing = serializers.BooleanField(required=False, default=False)
    
    class Meta:
        model = Order
        fields = (
            'id', 'user', 'ticket', 'ticket_info', 'tickets', 'ticket_ids', 'guest_email', 'guest_phone', 'status',
            'total_amount', 'currency', 'quantity', 'event_name', 'created_at',
            'related_offer', 'final_negotiated_price', 'buyer_service_fee', 'seller_service_fee',
            'total_paid_by_buyer', 'net_seller_revenue',
            'payout_status', 'payout_eligible_date',
            'payme_status',
            'agreed_to_marketing',
        )
        read_only_fields = (
            'id', 'created_at', 'status', 'ticket_info', 'tickets', 'ticket_ids', 'currency',
            'total_amount',
            'related_offer', 'final_negotiated_price', 'buyer_service_fee', 'seller_service_fee',
            'total_paid_by_buyer', 'net_seller_revenue',
            'payout_status', 'payout_eligible_date',
            'payme_status',
        )
    
    def validate_agreed_to_marketing(self, value):
        from users.consent import is_explicit_marketing_opt_in

        return is_explicit_marketing_opt_in(value)

    def create(self, validated_data):
        ticket = validated_data.get('ticket')
        validated_data['currency'] = iso4217_for_ticket_listing(ticket) if ticket else 'ILS'
        return super().create(validated_data)
    
    def get_tickets(self, obj):
        """Return array of tickets with id and pdf_file_url for multi-ticket downloads"""
        cache = self.context.get('profile_tickets_by_id') or {}
        ids = list(getattr(obj, 'ticket_ids', None) or [])
        if not ids and obj.ticket_id:
            ids = [obj.ticket_id]
        elif not ids and obj.ticket:
            ids = [obj.ticket.id]
        tickets = []
        request = self.context.get('request')
        for tid in ids:
            t = cache.get(tid)
            if t is None:
                try:
                    t = Ticket.objects.select_related('event', 'event__artist').get(id=tid)
                except Ticket.DoesNotExist:
                    continue
            url = None
            if t.pdf_file:
                if request:
                    url = request.build_absolute_uri(f'/api/users/tickets/{t.id}/download_pdf/')
                else:
                    url = f'/api/users/tickets/{t.id}/download_pdf/'
            tickets.append({
                'id': t.id,
                'pdf_file_url': url,
                'has_pdf_file': bool(t.pdf_file),
            })
        return tickets
    
    def get_ticket_info(self, obj):
        if obj.ticket:
            ev = obj.ticket.event
            return {
                'id': obj.ticket.id,
                'event_name': ev.name if ev else (obj.ticket.event_name or ''),
                'venue': ev.venue_display_name() if ev else (obj.ticket.venue or ''),
                'asking_price': str(obj.ticket.asking_price),
            }
        return None
    
    def validate(self, attrs):
        if not attrs.get('user'):
            guest_email = (attrs.get('guest_email') or '').strip()
            guest_phone = (attrs.get('guest_phone') or '').strip()
            errors = {}
            if not guest_email:
                errors['guest_email'] = 'נא להזין אימייל.'
            if not guest_phone:
                errors['guest_phone'] = 'נא להזין מספר טלפון.'
            if errors:
                raise serializers.ValidationError(errors)
        return attrs


class ArtistSerializer(serializers.ModelSerializer):
    """Serializer for Artist model"""
    image_url = serializers.SerializerMethodField()
    total_tickets_count = serializers.SerializerMethodField()
    
    class Meta:
        model = Artist
        fields = (
            'id', 'name', 'slug', 'image', 'image_url', 'description', 'category', 'is_international',
            'ordering_priority', 'total_tickets_count', 'created_at', 'updated_at'
        )
        read_only_fields = ('id', 'slug', 'created_at', 'updated_at', 'total_tickets_count')
    
    def get_image_url(self, obj):
        return first_resolved_image_url_for_artist(self.context.get('request'), obj)
    
    def get_total_tickets_count(self, obj):
        ann = getattr(obj, '_artist_tickets_total', None)
        if ann is not None:
            return int(ann) if ann else 0
        total = Ticket.objects.filter(
            event__artist=obj,
            event__date__gte=timezone.now(),
            event__status='פעיל',
            status='active',
            available_quantity__gt=0,
        ).aggregate(total=Sum('available_quantity'))['total']
        return total or 0


class ArtistDetailSerializer(ArtistSerializer):
    """Retrieve payload with programmatic SEO fields for artist hub pages."""

    seo_title = serializers.SerializerMethodField()
    seo_description = serializers.SerializerMethodField()
    canonical_url = serializers.SerializerMethodField()
    canonical_path = serializers.SerializerMethodField()
    json_ld = serializers.SerializerMethodField()

    class Meta(ArtistSerializer.Meta):
        fields = ArtistSerializer.Meta.fields + (
            'bottom_seo_text',
            'seo_title', 'seo_description', 'canonical_url', 'canonical_path', 'json_ld',
        )
        read_only_fields = fields

    def _seo(self, obj):
        cached = getattr(self, '_seo_cache', None)
        if cached is None:
            self._seo_cache = {}
            cached = self._seo_cache
        key = obj.pk
        if key not in cached:
            from users.seo import build_artist_seo_payload

            cached[key] = build_artist_seo_payload(obj, request=self.context.get('request'))
        return cached[key]

    def get_seo_title(self, obj):
        return self._seo(obj)['seo_title']

    def get_seo_description(self, obj):
        return self._seo(obj)['seo_description']

    def get_canonical_url(self, obj):
        return self._seo(obj)['canonical_url']

    def get_canonical_path(self, obj):
        return self._seo(obj)['canonical_path']

    def get_json_ld(self, obj):
        return self._seo(obj)['json_ld']


class ArtistListSerializer(serializers.ModelSerializer):
    """Simplified serializer for Artist list view"""
    image_url = serializers.SerializerMethodField()
    total_tickets_count = serializers.SerializerMethodField()
    
    class Meta:
        model = Artist
        fields = (
            'id', 'name', 'slug', 'image_url', 'category', 'is_international', 'ordering_priority', 'total_tickets_count'
        )
        read_only_fields = fields
    
    def get_image_url(self, obj):
        return first_resolved_image_url_for_artist(self.context.get('request'), obj)
    
    def get_total_tickets_count(self, obj):
        ann = getattr(obj, '_artist_tickets_total', None)
        if ann is not None:
            return int(ann) if ann else 0
        total = Ticket.objects.filter(
            event__artist=obj,
            event__date__gte=timezone.now(),
            event__status='פעיל',
            status='active',
            available_quantity__gt=0,
        ).aggregate(total=Sum('available_quantity'))['total']
        return total or 0


class ArtistCardSerializer(serializers.ModelSerializer):
    """Minimal artist nest for event lists (avoids per-row ticket aggregate queries)."""

    image_url = serializers.SerializerMethodField()

    class Meta:
        model = Artist
        fields = ('id', 'name', 'slug', 'image_url', 'category', 'ordering_priority')
        read_only_fields = fields

    def get_image_url(self, obj):
        return first_resolved_image_url_for_artist(self.context.get('request'), obj)


class VenueSectionBriefSerializer(serializers.ModelSerializer):
    class Meta:
        model = VenueSection
        fields = ('id', 'name', 'venue_id')
        read_only_fields = fields


class VenueDetailSerializer(serializers.ModelSerializer):
    sections = VenueSectionBriefSerializer(many=True, read_only=True)

    class Meta:
        model = Venue
        fields = ('id', 'name', 'city', 'sections')
        read_only_fields = fields


def _normalize_event_venue_api_label(venue):
    """Map legacy choice אחר to buyer-facing ישראל in API responses."""
    v = (venue or '').strip()
    if v == 'אחר':
        return 'ישראל'
    return v


class EventVenueApiNormalizeMixin:
    def to_representation(self, instance):
        data = super().to_representation(instance)
        if 'venue' in data:
            data['venue'] = _normalize_event_venue_api_label(data.get('venue'))
        return data


class EventWaitlistCountMixin:
    def get_waitlist_count(self, obj):
        ann = getattr(obj, '_waitlist_count', None)
        if ann is not None:
            return int(ann) if ann else 0
        qs = getattr(obj, 'alerts', None)
        if qs is None:
            return 0
        return int(qs.filter(notified=False).count())


class EventMinPriceMixin:
    """min_price / min_price_with_fee from the `_min_price` queryset annotation (fallback: one query)."""

    def _min_price_value(self, obj):
        if hasattr(obj, '_min_price'):
            return obj._min_price
        return obj.tickets.filter(status='active', available_quantity__gt=0).aggregate(
            m=Min('asking_price')
        )['m']

    def get_min_price(self, obj):
        value = self._min_price_value(obj)
        return None if value is None else str(Decimal(str(value)).quantize(Decimal('0.01')))

    def get_min_price_with_fee(self, obj):
        from .pricing import buyer_charge_from_base_amount

        value = self._min_price_value(obj)
        if value is None:
            return None
        return str(buyer_charge_from_base_amount(value)[2])


class EventSerializer(EventMinPriceMixin, EventWaitlistCountMixin, EventVenueApiNormalizeMixin, serializers.ModelSerializer):
    """Serializer for Event model"""
    image_url = serializers.SerializerMethodField()
    tickets_count = serializers.SerializerMethodField()
    waitlist_count = serializers.SerializerMethodField()
    min_price = serializers.SerializerMethodField()
    min_price_with_fee = serializers.SerializerMethodField()
    currency = serializers.SerializerMethodField()
    currency_symbol = serializers.SerializerMethodField()
    high_demand = serializers.SerializerMethodField()
    is_hot = serializers.SerializerMethodField()
    artist = ArtistSerializer(read_only=True)
    artist_id = serializers.PrimaryKeyRelatedField(queryset=Artist.objects.all(), source='artist', write_only=True, required=False, allow_null=True)
    venue_detail = VenueDetailSerializer(source='venue_place', read_only=True)
    seo_title = serializers.SerializerMethodField()
    seo_description = serializers.SerializerMethodField()
    canonical_url = serializers.SerializerMethodField()
    canonical_path = serializers.SerializerMethodField()
    json_ld = serializers.SerializerMethodField()
    og_image = serializers.SerializerMethodField()

    class Meta:
        model = Event
        fields = (
            'id', 'slug', 'artist', 'artist_id', 'name', 'date', 'ends_at', 'venue', 'venue_detail', 'city', 'country',
            'currency', 'currency_symbol',
            'image', 'image_url',
            'tickets_count', 'waitlist_count', 'min_price', 'min_price_with_fee', 'view_count', 'category', 'home_team', 'away_team', 'tournament', 'high_demand', 'is_hot',
            'ordering_priority',
            'seo_title', 'seo_description', 'canonical_url', 'canonical_path', 'og_image', 'json_ld',
            'created_at', 'updated_at',
        )
        read_only_fields = (
            'id', 'slug', 'created_at', 'updated_at', 'tickets_count', 'waitlist_count', 'view_count', 'currency', 'currency_symbol',
            'venue_detail', 'seo_title', 'seo_description', 'canonical_url', 'canonical_path', 'og_image', 'json_ld',
        )

    def _seo(self, obj):
        cached = getattr(self, '_seo_cache', None)
        if cached is None:
            self._seo_cache = {}
            cached = self._seo_cache
        key = obj.pk
        if key not in cached:
            from users.seo import build_event_seo_payload

            cached[key] = build_event_seo_payload(obj, request=self.context.get('request'))
        return cached[key]

    def get_currency(self, obj):
        return iso4217_for_country(getattr(obj, 'country', None))

    def get_currency_symbol(self, obj):
        return currency_symbol(iso4217_for_country(getattr(obj, 'country', None)))

    def get_image_url(self, obj):
        return first_resolved_image_url_for_event(self.context.get('request'), obj)

    def get_tickets_count(self, obj):
        ann = getattr(obj, '_active_tickets_total', None)
        if ann is not None:
            return int(ann) if ann else 0
        total = obj.tickets.filter(status='active').aggregate(total=Sum('available_quantity'))['total']
        return total or 0

    def get_high_demand(self, obj):
        return safe_event_high_demand_bool(obj)

    def get_is_hot(self, obj):
        return safe_event_high_demand_bool(obj)

    def get_seo_title(self, obj):
        return self._seo(obj)['seo_title']

    def get_seo_description(self, obj):
        return self._seo(obj)['seo_description']

    def get_canonical_url(self, obj):
        return self._seo(obj)['canonical_url']

    def get_canonical_path(self, obj):
        return self._seo(obj)['canonical_path']

    def get_og_image(self, obj):
        return self._seo(obj)['og_image']

    def get_json_ld(self, obj):
        return self._seo(obj)['json_ld']


class EventListSerializer(EventMinPriceMixin, EventWaitlistCountMixin, EventVenueApiNormalizeMixin, serializers.ModelSerializer):
    """Simplified serializer for Event list view"""
    image_url = serializers.SerializerMethodField()
    tickets_count = serializers.SerializerMethodField()
    waitlist_count = serializers.SerializerMethodField()
    min_price = serializers.SerializerMethodField()
    min_price_with_fee = serializers.SerializerMethodField()
    currency = serializers.SerializerMethodField()
    currency_symbol = serializers.SerializerMethodField()
    high_demand = serializers.SerializerMethodField()
    is_hot = serializers.SerializerMethodField()
    artist_name = serializers.SerializerMethodField()
    artist_detail = ArtistCardSerializer(source='artist', read_only=True, allow_null=True)
    venue_detail = VenueDetailSerializer(source='venue_place', read_only=True)
    seo_title = serializers.SerializerMethodField()
    canonical_path = serializers.SerializerMethodField()

    class Meta:
        model = Event
        fields = (
            'id', 'slug', 'artist', 'artist_detail', 'artist_name', 'name', 'date', 'venue', 'venue_detail', 'city', 'country',
            'currency', 'currency_symbol',
            'image_url',
            'tickets_count',
            'waitlist_count',
            'min_price', 'min_price_with_fee',
            'category', 'home_team', 'away_team', 'tournament', 'high_demand', 'is_hot',
            'ordering_priority',
            'seo_title', 'canonical_path',
        )
        read_only_fields = fields

    def get_currency(self, obj):
        return iso4217_for_country(getattr(obj, 'country', None))

    def get_currency_symbol(self, obj):
        return currency_symbol(iso4217_for_country(getattr(obj, 'country', None)))

    def get_image_url(self, obj):
        return first_resolved_image_url_for_event(self.context.get('request'), obj)

    def get_artist_name(self, obj):
        artist = getattr(obj, 'artist', None)
        return (getattr(artist, 'name', None) or '') if artist else ''

    def get_tickets_count(self, obj):
        ann = getattr(obj, '_active_tickets_total', None)
        if ann is not None:
            return int(ann) if ann else 0
        total = obj.tickets.filter(status='active').aggregate(total=Sum('available_quantity'))['total']
        return total or 0

    def get_high_demand(self, obj):
        return safe_event_high_demand_bool(obj)

    def get_is_hot(self, obj):
        return safe_event_high_demand_bool(obj)

    def get_seo_title(self, obj):
        from users.seo import build_seo_title

        return build_seo_title(obj)

    def get_canonical_path(self, obj):
        from users.seo import event_path

        key = (getattr(obj, 'slug', None) or '').strip() or str(obj.pk)
        return event_path(key)


class GuestCheckoutSerializer(serializers.Serializer):
    guest_first_name = serializers.CharField(
        max_length=100, required=False, allow_blank=True, default='', trim_whitespace=True
    )
    guest_last_name = serializers.CharField(
        max_length=100, required=False, allow_blank=True, default='', trim_whitespace=True
    )
    guest_email = serializers.EmailField(required=True, allow_blank=False)
    guest_phone = serializers.CharField(max_length=20, required=True, allow_blank=False)
    ticket_id = serializers.IntegerField(required=True)  # Used to find the ticket
    total_amount = serializers.DecimalField(max_digits=10, decimal_places=2, required=True)
    quantity = serializers.IntegerField(required=True, min_value=1, max_value=10)
    event_name = serializers.CharField(max_length=255, required=False)
    listing_group_id = serializers.CharField(required=False, allow_blank=True, max_length=120)
    coupon_code = serializers.CharField(required=False, allow_blank=True, max_length=40)
    accepted_terms = serializers.BooleanField(required=True)
    agreed_to_marketing = serializers.BooleanField(required=False, default=False)

    def validate_guest_phone(self, value):
        return normalize_required_phone(value)

    def validate_agreed_to_marketing(self, value):
        from users.consent import is_explicit_marketing_opt_in

        return is_explicit_marketing_opt_in(value)

    def validate_accepted_terms(self, value):
        if value is not True:
            raise serializers.ValidationError(
                'יש לאשר את התקנון ומדיניות ההחזרים לפני המשך לתשלום.'
            )
        return value


def _ticket_lock_fields(obj):
    from users.ticket_status import cart_locked_until, ticket_is_cart_locked

    locked = ticket_is_cart_locked(obj)
    until = cart_locked_until(obj) if locked else None
    return locked, (until.isoformat() if until is not None else None)


class TicketSerializer(serializers.ModelSerializer):
    seller_username = serializers.CharField(source='seller.username', read_only=True)
    seller_is_verified = serializers.BooleanField(source='seller.is_verified_seller', read_only=True)
    pdf_file_url = serializers.SerializerMethodField()
    receipt_file_url = serializers.SerializerMethodField()
    original_price = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        required=False,
        min_value=Decimal('0.01'),
    )
    listing_price = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        required=False,
        write_only=True,
        min_value=Decimal('0.01'),
        help_text='Listing / buyer price. If original_price is omitted, it is copied from this value.',
    )
    asking_price = serializers.DecimalField(
        max_digits=10,
        decimal_places=2,
        read_only=True,
        help_text='Buyer-facing price (equals face for IL cap; may differ abroad)',
    )
    delivery_method = serializers.ChoiceField(choices=Ticket.DELIVERY_CHOICES, default='instant', required=False)
    # Event data
    event = EventSerializer(read_only=True)
    event_id = serializers.PrimaryKeyRelatedField(queryset=Event.objects.all(), source='event', write_only=True, required=True)
    # Legacy fields for backward compatibility
    event_name = serializers.SerializerMethodField()
    event_date = serializers.SerializerMethodField()
    venue = serializers.SerializerMethodField()
    
    section = serializers.SerializerMethodField()
    venue_section = serializers.PrimaryKeyRelatedField(
        queryset=VenueSection.objects.select_related('venue'),
        required=False,
        allow_null=True,
    )
    custom_section_text = serializers.CharField(required=False, allow_blank=True, allow_null=True, default='')
    row = serializers.CharField(required=False, allow_blank=True, allow_null=True, default='')
    seat_numbers = serializers.CharField(required=False, allow_blank=True, allow_null=True, default='')
    row_number = serializers.CharField(required=False, allow_blank=True, allow_null=True, default='')
    seat_number = serializers.CharField(required=False, allow_blank=True, allow_null=True, default='')
    is_together = serializers.BooleanField(required=False, default=True)
    available_quantity = serializers.IntegerField(required=False, default=1, min_value=1, max_value=10)
    
    # Master Architecture fields
    ticket_type = serializers.CharField(
        required=False, allow_blank=True, allow_null=True, default='כרטיס אלקטרוני (PDF או תמונה)'
    )
    split_type = serializers.CharField(required=False, allow_blank=True, allow_null=True, default='כל כמות')
    is_obstructed_view = serializers.BooleanField(required=False, default=False)
    allow_negotiation = serializers.BooleanField(required=False, default=True)
    verification_status = serializers.CharField(required=False, allow_blank=True, allow_null=True, default='ממתין לאישור', read_only=True)
    has_pdf_file = serializers.SerializerMethodField()
    is_locked = serializers.SerializerMethodField()
    locked_until = serializers.SerializerMethodField()
    currency = serializers.SerializerMethodField()
    
    class Meta:
        model = Ticket
        fields = (
            'id', 'seller', 'seller_username', 'seller_is_verified', 'event', 'event_id',
            'event_name', 'event_date', 'venue', 'seat_row', 'section', 'venue_section', 'custom_section_text',
            'row', 'seat_numbers',
            'row_number', 'seat_number', 'listing_group_id',
            'original_price', 'listing_price', 'asking_price', 'currency', 'delivery_method',
            'is_together', 'available_quantity', 'pdf_file', 'pdf_file_url', 'receipt_file', 'receipt_file_url',
            'has_pdf_file', 'status', 'is_locked', 'locked_until',
            'ticket_type', 'split_type', 'is_obstructed_view', 'allow_negotiation', 'verification_status',
            'reserved_at', 'reserved_by', 'reservation_email', 'created_at', 'updated_at'
        )
        read_only_fields = (
            'id', 'seller', 'status', 'created_at', 'updated_at', 'asking_price', 'currency',
            'reserved_at', 'reserved_by', 'reservation_email', 'is_locked', 'locked_until',
            'event_name', 'event_date', 'venue',
            'section',
        )
        extra_kwargs = {
            'pdf_file': {'write_only': True, 'required': True, 'allow_empty_file': False},
            'receipt_file': {'write_only': True, 'required': False, 'allow_empty_file': False},
        }
    
    def get_event_name(self, obj):
        return obj.event.name if obj.event else (obj.event_name or '')
    
    def get_event_date(self, obj):
        return obj.event.date if obj.event else (obj.event_date or None)
    
    def get_venue(self, obj):
        if obj.event:
            return obj.event.venue_display_name()
        return (obj.venue or '').strip()

    def get_section(self, obj):
        return obj.get_section_display()
    
    def get_has_pdf_file(self, obj):
        return bool(obj.pdf_file)

    def get_is_locked(self, obj):
        locked, _until = _ticket_lock_fields(obj)
        return locked

    def get_locked_until(self, obj):
        _locked, until = _ticket_lock_fields(obj)
        return until
    
    def get_currency(self, obj):
        return iso4217_for_ticket_listing(obj)
    
    def get_pdf_file_url(self, obj):
        """
        Never expose raw Cloudinary/S3 URLs on the public API. Authorized users get the
        authenticated download endpoint (same authorization as download_pdf).
        """
        if not obj.pdf_file:
            return None
        request = self.context.get('request')
        user = request.user if request and request.user.is_authenticated else None
        if not user_can_access_ticket_pdf(user, obj):
            return None
        if request:
            return request.build_absolute_uri(f'/api/users/tickets/{obj.id}/download_pdf/')
        return f'/api/users/tickets/{obj.id}/download_pdf/'

    def get_receipt_file_url(self, obj):
        if not obj.receipt_file:
            return None
        request = self.context.get('request')
        user = request.user if request and request.user.is_authenticated else None
        if not user_can_access_ticket_receipt(user, obj):
            return None
        if request:
            return request.build_absolute_uri(f'/api/users/tickets/{obj.id}/download_receipt/')
        return f'/api/users/tickets/{obj.id}/download_receipt/'
    
    def validate_pdf_file(self, value):
        if not value:
            raise serializers.ValidationError('קובץ כרטיס נדרש (PDF או תמונה) / A ticket file is required.')
        if getattr(value, 'size', None) is not None and int(value.size) < 1:
            raise serializers.ValidationError('קובץ כרטיס ריק / Ticket file is empty.')
        return value

    def validate_receipt_file(self, value):
        if not value:
            return value
        from users.secure_ticket_storage import validate_receipt_upload

        error = validate_receipt_upload(value)
        if error:
            raise serializers.ValidationError(error)
        return value

    def validate(self, attrs):
        attrs.pop('asking_price', None)
        listing_price = attrs.pop('listing_price', None)

        from decimal import Decimal

        # Geo-pricing rules use Event.venue country ONLY (not artist nationality).
        event = attrs.get('event')
        country = 'IL'
        if event is not None:
            country = (getattr(event, 'country', None) or 'IL').strip().upper()
        if not country:
            country = 'IL'
        cur = iso4217_for_country(country)

        original_price = attrs.get('original_price')
        # Seller edits of an existing listing never carry a price (price edits use update-price).
        price_untouched = (
            self.instance is not None
            and original_price is None
            and listing_price is None
            and 'asking_price' not in (getattr(self, 'initial_data', None) or {})
        )
        if original_price is None and listing_price is None and not price_untouched:
            raise serializers.ValidationError({
                'listing_price': 'מחיר מכירה נדרש.'
            })

        if isinstance(original_price, (int, float, str, Decimal)):
            original_price = quantize_money_decimal(original_price, cur)
        if listing_price is not None and isinstance(listing_price, (int, float, str, Decimal)):
            listing_price = quantize_money_decimal(listing_price, cur)

        # Sell UI is a single price field: clients send listing_price (and usually the
        # same value as original_price). Persist that exact amount on BOTH columns so
        # Ticket.save() IL anti-scalping clamp cannot rewrite asking to a stale face.
        single_price_payload = (
            listing_price is not None
            and (original_price is None or original_price == listing_price)
        ) or (
            listing_price is None and original_price is not None
        )
        if single_price_payload:
            sell_price = listing_price if listing_price is not None else original_price
            attrs['original_price'] = sell_price
            attrs['asking_price'] = sell_price
            original_price = sell_price
            listing_price = sell_price
        elif not price_untouched:
            # Dual-price API (face vs ask): keep legacy IL/abroad rules.
            attrs['original_price'] = original_price
            if listing_price is None:
                listing_price = original_price

        request = self.context.get('request')
        legal_raw = None
        if request is not None:
            legal_raw = request.data.get('il_legal_declaration')
        legal_ok = legal_raw in (True, 'true', 'True', '1', 'on', 'yes')

        if price_untouched:
            pass
        elif country == 'IL':
            if not legal_ok:
                raise serializers.ValidationError({
                    'il_legal_declaration': 'יש לאשר את תנאי ההצהרה.'
                })
            if listing_price > original_price:
                raise serializers.ValidationError({
                    'listing_price': 'מחיר המכירה אינו יכול לעלות על מחיר הפנים (חוק ישראל).',
                    'original_price': 'מחיר הפנים חייב להיות גבוה או שווה למחיר המכירה.',
                })
            attrs['asking_price'] = listing_price
        else:
            attrs['asking_price'] = listing_price

        event_date = attrs.get('event_date')
        if event_date and isinstance(event_date, str):
            from datetime import datetime
            from zoneinfo import ZoneInfo

            try:
                if 'T' in event_date:
                    parts = event_date.split('T')
                    if len(parts) == 2 and '+' not in event_date and 'Z' not in event_date:
                        naive_dt = datetime.fromisoformat(event_date)
                        israel_tz = ZoneInfo('Asia/Jerusalem')
                        attrs['event_date'] = naive_dt.replace(tzinfo=israel_tz)
            except (ValueError, AttributeError, ImportError):
                try:
                    import pytz
                    if 'T' in event_date and '+' not in event_date and 'Z' not in event_date:
                        naive_dt = datetime.fromisoformat(event_date)
                        israel_tz = pytz.timezone('Asia/Jerusalem')
                        attrs['event_date'] = israel_tz.localize(naive_dt)
                except (ImportError, ValueError, AttributeError):
                    pass

        event = attrs.get('event')
        initial = getattr(self, 'initial_data', None)
        raw_section = initial.get('section') if isinstance(initial, dict) else None

        if raw_section not in (None, ''):
            rs = str(raw_section).strip()
            if rs and attrs.get('venue_section') is None:
                if rs.isdigit() and event and getattr(event, 'venue_place_id', None):
                    try:
                        attrs['venue_section'] = VenueSection.objects.get(
                            pk=int(rs), venue_id=event.venue_place_id,
                        )
                    except VenueSection.DoesNotExist:
                        if not (attrs.get('custom_section_text') or '').strip():
                            attrs['custom_section_text'] = rs
                elif not (attrs.get('custom_section_text') or '').strip():
                    attrs['custom_section_text'] = rs

        vs = attrs.get('venue_section')
        if vs is not None and event is not None:
            vplace = getattr(event, 'venue_place_id', None)
            if not vplace or vs.venue_id != event.venue_place_id:
                raise serializers.ValidationError({
                    'venue_section': 'This section does not belong to the selected event venue.'
                })

        return attrs
    
    def create(self, validated_data):
        # Status queue uses Event.country only (venue jurisdiction).
        event = validated_data.get('event')
        country = 'IL'
        if event is not None:
            country = (getattr(event, 'country', None) or 'IL').strip().upper()
        if not country:
            country = 'IL'
        if country == 'IL':
            validated_data['status'] = 'pending_approval'
            validated_data['verification_status'] = 'ממתין לאישור'
        else:
            validated_data['status'] = 'active'
            validated_data['verification_status'] = 'מאומת'
        return super().create(validated_data)
    
    # Fields that define what a buyer pays for / receives; frozen once a listing is not editable.
    _FROZEN_LISTING_FIELDS = (
        'pdf_file', 'receipt_file', 'original_price', 'listing_price', 'available_quantity',
        'event', 'delivery_method', 'is_together', 'split_type', 'ticket_type',
        'asking_price',
    )

    def _assert_listing_editable(self, instance, validated_data):
        from .models import Order, Ticket
        from .ticket_status import listing_lock_is_live

        touched = [f for f in self._FROZEN_LISTING_FIELDS if f in validated_data]
        if not touched:
            return
        # Serialize against concurrent checkout: lock the ticket row (needs an open atomic block).
        locked = Ticket.objects.select_for_update().filter(pk=instance.pk).first()
        current_status = locked.status if locked is not None else instance.status
        status_ok = current_status in ('pending_approval', 'active')
        busy = (
            Order.objects.filter(
                ticket=instance, status__in=('pending_payment', 'paid', 'completed'),
            ).exists()
            or listing_lock_is_live(instance)
        )
        if not status_ok or busy:
            raise serializers.ValidationError({
                'error': 'לא ניתן לערוך מודעה שנמכרה, שמורה או בתהליך רכישה.',
            })
        # The event is fixed once the listing left its initial (pre-approval) state.
        if 'event' in touched:
            new_event = validated_data.get('event')
            if new_event is not None and getattr(new_event, 'pk', new_event) != instance.event_id:
                old_country = (getattr(instance.event, 'country', None) or 'IL').strip().upper() or 'IL'
                initial_state = instance.status == 'pending_approval' or (
                    instance.status == 'active' and old_country != 'IL'
                )
                if not initial_state:
                    raise serializers.ValidationError({
                        'error': 'לא ניתן לשנות את האירוע לאחר אישור המודעה. פנה לתמיכה.',
                    })
        # After admin approval the file the admin verified must not be swapped.
        if instance.status != 'pending_approval' and ('pdf_file' in touched or 'receipt_file' in touched):
            raise serializers.ValidationError({
                'error': 'לא ניתן להחליף קובץ כרטיס לאחר אישור המודעה. פנה לתמיכה.',
            })

    def _enforce_face_value_cap(self, instance, validated_data):
        """IL: after approval the face value is frozen and asking may not exceed it."""
        if instance.status == 'pending_approval':
            return
        if 'asking_price' not in validated_data and 'original_price' not in validated_data:
            return
        country = (getattr(instance.event, 'country', None) or 'IL').strip().upper() or 'IL'
        if country != 'IL' or instance.original_price is None:
            return
        new_ask = validated_data.get('asking_price', validated_data.get('original_price'))
        if new_ask is not None and new_ask > instance.original_price:
            raise serializers.ValidationError({
                'listing_price': 'מחיר המכירה אינו יכול לעלות על מחיר הפנים (חוק ישראל).',
            })
        validated_data.pop('original_price', None)
        validated_data['asking_price'] = new_ask

    def update(self, instance, validated_data):
        from django.db import transaction

        with transaction.atomic():
            self._assert_listing_editable(instance, validated_data)
            validated_data.pop('listing_price', None)
            self._enforce_face_value_cap(instance, validated_data)
            if 'original_price' in validated_data and 'asking_price' not in validated_data:
                # Single-price edits: keep face and ask in lockstep.
                validated_data['asking_price'] = validated_data['original_price']
            return super().update(instance, validated_data)

    def to_representation(self, instance):
        ret = super().to_representation(instance)
        cur = iso4217_for_ticket_listing(instance)
        for k in ('original_price', 'asking_price'):
            if k in ret and ret[k] is not None:
                ret[k] = money_amount_for_api(getattr(instance, k), cur)
        request = self.context.get('request')
        user = getattr(request, 'user', None) if request else None
        is_privileged = bool(
            user
            and getattr(user, 'is_authenticated', False)
            and (
                instance.seller_id == getattr(user, 'id', None)
                or getattr(user, 'is_staff', False)
                or getattr(user, 'is_superuser', False)
            )
        )
        if not is_privileged:
            ret.pop('reservation_email', None)
            ret.pop('reserved_by', None)
        return ret


class TicketListSerializer(serializers.ModelSerializer):
    """Simplified serializer for listing tickets (hides PDF)"""
    seller = serializers.PrimaryKeyRelatedField(read_only=True)  # Add seller ID for security checks
    seller_username = serializers.CharField(source='seller.username', read_only=True)
    seller_is_verified = serializers.BooleanField(source='seller.is_verified_seller', read_only=True)
    original_price = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    asking_price = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    delivery_method = serializers.ChoiceField(choices=Ticket.DELIVERY_CHOICES, read_only=True)
    split_type = serializers.CharField(required=False, allow_blank=True, allow_null=True, read_only=True)
    has_pdf_file = serializers.SerializerMethodField()
    is_reserved_slot = serializers.SerializerMethodField()
    is_locked = serializers.SerializerMethodField()
    locked_until = serializers.SerializerMethodField()
    is_taken = serializers.SerializerMethodField()
    currency = serializers.SerializerMethodField()
    # Event data
    event_name = serializers.SerializerMethodField()
    event_date = serializers.SerializerMethodField()
    venue = serializers.SerializerMethodField()
    event_venue = serializers.SerializerMethodField()
    event_city = serializers.SerializerMethodField()
    event_country = serializers.SerializerMethodField()
    section = serializers.SerializerMethodField()
    
    class Meta:
        model = Ticket
        fields = (
            'id', 'seller', 'seller_username', 'seller_is_verified', 'event', 'event_name', 'event_date', 
            'venue', 'event_venue', 'event_city', 'event_country', 'seat_row', 'section', 'row', 'seat_numbers',
            'row_number', 'seat_number', 'listing_group_id',
            'original_price', 'asking_price', 'currency', 'delivery_method',
            'is_together', 'available_quantity', 'split_type', 'allow_negotiation', 'status', 'has_pdf_file',
            'is_reserved_slot', 'is_locked', 'locked_until', 'is_taken', 'created_at'
        )
        read_only_fields = fields

    def get_currency(self, obj):
        return iso4217_for_ticket_listing(obj)

    def get_is_reserved_slot(self, obj):
        return obj.status == 'reserved'

    def get_is_locked(self, obj):
        locked, _until = _ticket_lock_fields(obj)
        return locked

    def get_locked_until(self, obj):
        _locked, until = _ticket_lock_fields(obj)
        return until

    def get_is_taken(self, obj):
        from users.ticket_status import ticket_is_taken_flag

        return ticket_is_taken_flag(obj)
    
    def get_event_name(self, obj):
        return obj.event.name if obj.event else (obj.event_name or '')
    
    def get_event_date(self, obj):
        return obj.event.date if obj.event else (obj.event_date or None)
    
    def get_venue(self, obj):
        if obj.event:
            return obj.event.venue_display_name()
        return (obj.venue or '').strip()

    def get_event_venue(self, obj):
        return self.get_venue(obj)

    def get_event_city(self, obj):
        return (obj.event.city or '').strip() if obj.event else ''

    def get_event_country(self, obj):
        return (obj.event.country or '').strip() if obj.event else ''

    def get_section(self, obj):
        return obj.get_section_display()
    
    def get_has_pdf_file(self, obj):
        return bool(obj.pdf_file)

    def to_representation(self, instance):
        ret = super().to_representation(instance)
        cur = iso4217_for_ticket_listing(instance)
        for k in ('original_price', 'asking_price'):
            if k in ret and ret[k] is not None:
                ret[k] = money_amount_for_api(getattr(instance, k), cur)
        return ret


class ProfileOrderSerializer(serializers.ModelSerializer):
    """Enhanced serializer for orders in dashboard view - includes ticket details, event image, and receipt"""
    ticket_details = serializers.SerializerMethodField()
    pdf_download_url = serializers.SerializerMethodField()
    tickets = serializers.SerializerMethodField()
    receipt_url = serializers.SerializerMethodField()
    event_image_url = serializers.SerializerMethodField()
    status_timeline = serializers.SerializerMethodField()
    
    class Meta:
        model = Order
        fields = (
            'id', 'ticket', 'ticket_ids', 'ticket_details', 'tickets', 'status', 'total_amount', 'currency', 'quantity',
            'event_name', 'created_at', 'pdf_download_url', 'receipt_url',
            'event_image_url', 'status_timeline',
            'related_offer', 'final_negotiated_price', 'buyer_service_fee', 'seller_service_fee',
            'total_paid_by_buyer', 'net_seller_revenue',
            'payout_status', 'payout_eligible_date',
        )
        read_only_fields = fields

    def _order_ticket_id_list(self, obj):
        ids = []
        for tid in list(getattr(obj, 'ticket_ids', None) or []):
            try:
                ids.append(int(tid))
            except (TypeError, ValueError):
                continue
        if not ids and obj.ticket_id:
            ids = [int(obj.ticket_id)]
        return ids

    def _resolve_ticket(self, obj, ticket_id=None):
        """Prefer FK, then ticket_ids / cache (orders may SET_NULL the FK while JSON ids remain)."""
        cache = self.context.get('profile_tickets_by_id') or {}
        if ticket_id is not None:
            try:
                tid = int(ticket_id)
            except (TypeError, ValueError):
                return None
            t = cache.get(tid)
            if t is not None:
                return t
            try:
                return Ticket.objects.select_related(
                    'event', 'event__artist', 'event__venue_place', 'venue_section'
                ).get(id=tid)
            except Ticket.DoesNotExist:
                return None
        if obj.ticket_id and obj.ticket:
            return obj.ticket
        if obj.ticket_id:
            return self._resolve_ticket(obj, obj.ticket_id)
        ids = self._order_ticket_id_list(obj)
        if ids:
            return self._resolve_ticket(obj, ids[0])
        return None

    def get_tickets(self, obj):
        """Return array of tickets with id and pdf_file_url for multi-ticket downloads"""
        ids = self._order_ticket_id_list(obj)
        tickets = []
        request = self.context.get('request')
        for tid in ids:
            t = self._resolve_ticket(obj, tid)
            if t is None:
                continue
            url = None
            if t.pdf_file:
                if request:
                    url = request.build_absolute_uri(f'/api/users/tickets/{t.id}/download_pdf/')
                else:
                    url = f'/api/users/tickets/{t.id}/download_pdf/'
            tickets.append({
                'id': t.id,
                'pdf_file_url': url,
                'has_pdf_file': bool(t.pdf_file),
                'section': t.get_section_display(),
                'row': (getattr(t, 'row', None) or getattr(t, 'row_number', None) or '') or '',
                'seat_numbers': (getattr(t, 'seat_numbers', None) or getattr(t, 'seat_number', None) or '') or '',
                'seat_row': getattr(t, 'seat_row', None) or '',
            })
        return tickets
    
    def get_ticket_details(self, obj):
        ticket = self._resolve_ticket(obj)
        if ticket:
            ev = ticket.event
            vlabel = ev.venue_display_name() if ev else (ticket.venue or '')
            row = (getattr(ticket, 'row', None) or getattr(ticket, 'row_number', None) or '') or ''
            seat = (getattr(ticket, 'seat_numbers', None) or getattr(ticket, 'seat_number', None) or '') or ''
            td = {
                'id': ticket.id,
                'event_name': ev.name if ev else (ticket.event_name or 'Unknown Event'),
                'event_date': ev.date if ev else ticket.event_date,
                'venue': vlabel,
                'event_venue': vlabel,
                'city': ev.city if ev else '',
                'country': ev.country if ev else '',
                'seat_row': getattr(ticket, 'seat_row', None) or '',
                'section': ticket.get_section_display() or '',
                'section_legacy': getattr(ticket, 'section_legacy', None) or '',
                'custom_section_text': getattr(ticket, 'custom_section_text', None) or '',
                'row': row,
                'row_number': getattr(ticket, 'row_number', None) or '',
                'seat_numbers': seat,
                'seat_number': getattr(ticket, 'seat_number', None) or '',
                'original_listing_price': str(ticket.asking_price),
                'asking_price': str(ticket.asking_price),
            }
            if obj.final_negotiated_price is not None:
                td['final_negotiated_price'] = str(obj.final_negotiated_price)
            return td
        return {
            'event_name': obj.event_name,
        }
    
    def get_pdf_download_url(self, obj):
        ticket = self._resolve_ticket(obj)
        if ticket and ticket.pdf_file:
            request = self.context.get('request')
            if request:
                return request.build_absolute_uri(f'/api/users/tickets/{ticket.id}/download_pdf/')
            return f'/api/users/tickets/{ticket.id}/download_pdf/'
        # Still expose a download URL when the file may exist but wasn't eager-loaded
        ids = self._order_ticket_id_list(obj)
        if ids:
            tid = ids[0]
            request = self.context.get('request')
            if request:
                return request.build_absolute_uri(f'/api/users/tickets/{tid}/download_pdf/')
            return f'/api/users/tickets/{tid}/download_pdf/'
        return None
    
    def get_receipt_url(self, obj):
        """Generate receipt URL for the order"""
        request = self.context.get('request')
        if request:
            return request.build_absolute_uri(f'/api/users/orders/{obj.id}/receipt/')
        return f'/api/users/orders/{obj.id}/receipt/'
    
    def get_event_image_url(self, obj):
        """Event card image: event upload, or artist cover/image (fixes artists like Omar Adam with no per-event image)."""
        ticket = self._resolve_ticket(obj)
        if not ticket:
            return None
        ev = ticket.event
        if not ev:
            return None
        return first_resolved_image_url_for_event(self.context.get('request'), ev)
    
    def get_status_timeline(self, obj):
        """Paid/completed: step 2 is payment confirmed; only step 3 is ready to download."""
        ready_for_download = obj.status in ['paid', 'completed']
        current_step = 3 if ready_for_download else (2 if obj.status == 'paid' else (1 if obj.status == 'pending' else 0))
        step2_label = 'תשלום אושר' if ready_for_download else 'מעבד'
        current_label = 'מוכן להורדה' if ready_for_download else ('מעבד' if current_step == 2 else 'הזמנה אושרה')
        return {
            'current_step': current_step,
            'current_label': current_label,
            'steps': [
                {'step': 1, 'label': 'הזמנה אושרה', 'completed': obj.status in ['paid', 'completed']},
                {'step': 2, 'label': step2_label, 'completed': ready_for_download},
                {'step': 3, 'label': 'מוכן להורדה', 'completed': ready_for_download},
            ]
        }


class BuyerRefundOrderSerializer(serializers.ModelSerializer):
    """Dashboard row for a buyer order awaiting/after refund (event cancelled, late payment, chargeback).

    Deliberately exposes no ticket ids, PDF or receipt links: these orders are no longer
    downloadable, and PDF access stays tied to paid/completed orders only.
    """

    event_name = serializers.SerializerMethodField()
    event_date = serializers.SerializerMethodField()
    venue = serializers.SerializerMethodField()
    event_image_url = serializers.SerializerMethodField()
    refund_reason = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = (
            'id', 'status', 'event_name', 'event_date', 'venue', 'event_image_url', 'quantity',
            'total_amount', 'total_paid_by_buyer', 'currency', 'created_at', 'refund_reason',
        )
        read_only_fields = fields

    def _event(self, obj):
        ticket = obj.ticket if obj.ticket_id else None
        return getattr(ticket, 'event', None) if ticket is not None else None

    def get_event_name(self, obj):
        ev = self._event(obj)
        return (ev.name if ev else None) or obj.event_name or ''

    def get_event_date(self, obj):
        ev = self._event(obj)
        return ev.date.isoformat() if ev and ev.date else None

    def get_venue(self, obj):
        ev = self._event(obj)
        if not ev:
            return ''
        return ', '.join(part for part in (ev.venue or '', ev.city or '') if part)

    def get_event_image_url(self, obj):
        ev = self._event(obj)
        if not ev:
            return None
        return first_resolved_image_url_for_event(self.context.get('request'), ev)

    def get_refund_reason(self, obj):
        ev = self._event(obj)
        if 'event_cancelled' in (obj.needs_refund_reason or ''):
            return 'event_cancelled'
        if ev is not None and ev.status in ('בוטל', 'נדחה'):
            return 'event_cancelled'
        return 'other'


class ProfileListingSerializer(serializers.ModelSerializer):
    """Serializer for user's ticket listings in profile view"""
    asking_price = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    event_image_url = serializers.SerializerMethodField()
    event_name_display = serializers.SerializerMethodField()
    event_date_display = serializers.SerializerMethodField()
    venue_display = serializers.SerializerMethodField()
    event_city = serializers.SerializerMethodField()
    event_country = serializers.SerializerMethodField()
    section = serializers.SerializerMethodField()
    expected_payout = serializers.SerializerMethodField()
    order_count = serializers.SerializerMethodField()
    escrow_payout_status = serializers.SerializerMethodField()
    escrow_payout_eligible_date = serializers.SerializerMethodField()
    currency = serializers.SerializerMethodField()
    quantity = serializers.SerializerMethodField()
    order_id = serializers.SerializerMethodField()
    listing_group_id = serializers.CharField(read_only=True, allow_null=True)
    
    event_id = serializers.SerializerMethodField()
    event_slug = serializers.SerializerMethodField()

    class Meta:
        model = Ticket
        fields = (
            'id', 'event_id', 'event_slug', 'event_name', 'event_date', 'venue', 'seat_row',
            'section', 'row', 'seat_numbers', 'row_number', 'seat_number',
            'original_price', 'asking_price', 'is_together', 'available_quantity',
            'quantity', 'order_id', 'listing_group_id',
            'status', 'created_at',
            'event_image_url', 'event_name_display', 'event_date_display', 'venue_display',
            'event_city', 'event_country',
            'expected_payout', 'order_count',
            'escrow_payout_status', 'escrow_payout_eligible_date', 'currency',
        )
        read_only_fields = fields

    def get_event_id(self, obj):
        return obj.event_id

    def get_event_slug(self, obj):
        ev = getattr(obj, 'event', None)
        return (getattr(ev, 'slug', None) or '').strip() or None

    def _primary_order_for_sold_ticket(self, obj):
        if obj.status not in ['sold', 'pending_payout', 'paid_out']:
            return None
        cache_map = self.context.get('listing_primary_order_map')
        if isinstance(cache_map, dict) and obj.id in cache_map:
            return cache_map[obj.id]
        order = (
            Order.objects.filter(status__in=['paid', 'completed'])
            .filter(Q(ticket_id=obj.id) | Q(ticket_ids__contains=[obj.id]))
            .order_by('-created_at')
            .first()
        )
        if order is None:
            for o in Order.objects.filter(status__in=['paid', 'completed']).order_by('-created_at')[:200]:
                if o.covers_ticket(obj.id):
                    order = o
                    break
        return order

    def get_order_id(self, obj):
        order = self._primary_order_for_sold_ticket(obj)
        return order.id if order else None

    def get_quantity(self, obj):
        """
        Tickets sold in a multi-seat order must report order quantity — not available_quantity
        (which is 0 after sale and was incorrectly falling back to 1 in the UI).
        """
        if obj.status in ['sold', 'pending_payout', 'paid_out']:
            order = self._primary_order_for_sold_ticket(obj)
            if order is not None:
                ids = order.ticket_ids or []
                n_ids = len(ids) if isinstance(ids, (list, tuple)) else 0
                try:
                    n_qty = int(order.quantity or 0)
                except (TypeError, ValueError):
                    n_qty = 0
                return max(n_qty, n_ids, 1)
            return 1
        try:
            avail = int(obj.available_quantity or 0)
        except (TypeError, ValueError):
            avail = 0
        return avail if avail > 0 else 1
    
    def get_event_image_url(self, obj):
        if obj.event and obj.event.image:
            return absolute_file_url(self.context.get('request'), obj.event.image)
        return None
    
    def get_event_name_display(self, obj):
        return obj.event.name if obj.event else (obj.event_name or 'Unknown Event')
    
    def get_event_date_display(self, obj):
        return obj.event.date if obj.event else obj.event_date
    
    def get_venue_display(self, obj):
        if obj.event:
            return obj.event.venue_display_name()
        return (obj.venue or '').strip()

    def get_event_city(self, obj):
        return (obj.event.city or '').strip() if obj.event else ''

    def get_event_country(self, obj):
        return (obj.event.country or '').strip() if obj.event else ''

    def get_section(self, obj):
        return obj.get_section_display()
    
    def get_expected_payout(self, obj):
        """Sold listing: seller net from order row when present, else listing asking_price."""
        if obj.status not in ['sold', 'pending_payout', 'paid_out']:
            return None
        order = self._primary_order_for_sold_ticket(obj)
        if order and order.net_seller_revenue is not None:
            return float(order.net_seller_revenue)
        return float(obj.asking_price)

    def get_escrow_payout_status(self, obj):
        order = self._primary_order_for_sold_ticket(obj)
        if not order:
            return None
        return order.payout_status

    def get_escrow_payout_eligible_date(self, obj):
        order = self._primary_order_for_sold_ticket(obj)
        if not order or not order.payout_eligible_date:
            return None
        return order.payout_eligible_date.isoformat()

    def get_order_count(self, obj):
        """Get number of orders for this ticket"""
        return len(list(obj.orders.all()))

    def get_currency(self, obj):
        if obj.status in ('sold', 'pending_payout', 'paid_out'):
            order = self._primary_order_for_sold_ticket(obj)
            if order and getattr(order, 'currency', None):
                return str(order.currency).strip().upper()
        return iso4217_for_ticket_listing(obj)


_ALERT_QUERY_DOMAIN_RE = re.compile(r'\w+\.(com|co|il|net|org|io|ly|me)\b', re.IGNORECASE)


class TicketAlertSubscribeSerializer(serializers.Serializer):
    """Payload for POST /api/alerts/subscribe/ (guest or authenticated)."""
    event = serializers.PrimaryKeyRelatedField(
        queryset=Event.objects.all(),
        required=False,
        allow_null=True,
    )
    artist = serializers.PrimaryKeyRelatedField(
        queryset=Artist.objects.all(),
        required=False,
        allow_null=True,
    )
    email = serializers.EmailField(required=False, allow_blank=True)
    phone = serializers.CharField(required=False, allow_blank=True, max_length=32, default='')
    full_name = serializers.CharField(required=False, allow_blank=True, max_length=120, default='')
    event_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        required=False,
        allow_empty=False,
    )
    query = serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True,
        max_length=120,
        default='',
        help_text='Free-text search for a waitlist with no artist/event.',
    )
    desired_quantity = serializers.IntegerField(
        required=False,
        allow_null=True,
        min_value=0,
        max_value=50,
        default=None,
        help_text='Desired ticket count. Null/0 = any quantity.',
    )

    def validate(self, attrs):
        event = attrs.get('event')
        artist = attrs.get('artist')
        event_ids = attrs.get('event_ids') or []
        watched = []
        if event_ids:
            unique_ids = list(dict.fromkeys(event_ids))
            found = {e.pk: e for e in Event.objects.filter(pk__in=unique_ids)}
            missing = [eid for eid in unique_ids if eid not in found]
            if missing:
                raise serializers.ValidationError({'event_ids': 'One or more event dates are invalid.'})
            watched = [found[eid] for eid in unique_ids]
            if event and event.pk not in found:
                raise serializers.ValidationError('event must be included in event_ids.')
            if not event:
                attrs['event'] = watched[0]
                event = attrs['event']
        attrs['watched_events'] = watched
        if event and artist:
            raise serializers.ValidationError('Provide either event or artist, not both.')
        query = ' '.join(str(attrs.get('query') or '').split())
        if event or artist:
            query = ''
        if not event and not artist and not query:
            raise serializers.ValidationError('event, artist or query is required.')
        if query:
            if len(query) < 3:
                raise serializers.ValidationError({'query': 'החיפוש חייב להכיל לפחות 3 תווים.'})
            if (
                '<' in query or '>' in query or '://' in query
                or 'www.' in query.lower() or _ALERT_QUERY_DOMAIN_RE.search(query)
            ):
                raise serializers.ValidationError({'query': 'החיפוש מכיל תווים או כתובת שאינם מותרים.'})
        attrs['query'] = query
        qty = attrs.get('desired_quantity', None)
        if qty is not None and qty <= 0:
            attrs['desired_quantity'] = None
        return attrs


class TicketAlertSerializer(serializers.ModelSerializer):
    """Serializer for TicketAlert model"""
    event_name = serializers.CharField(source='event.name', read_only=True, allow_null=True)
    artist_name = serializers.CharField(source='artist.name', read_only=True, allow_null=True)
    email = serializers.EmailField(required=False, allow_blank=True)
    phone = serializers.CharField(required=False, allow_blank=True, max_length=32, default='')
    full_name = serializers.CharField(required=False, allow_blank=True, max_length=120, default='')
    watched_event_ids = serializers.PrimaryKeyRelatedField(
        source='watched_events',
        many=True,
        read_only=True,
    )
    desired_quantity = serializers.IntegerField(
        required=False,
        allow_null=True,
        min_value=0,
        max_value=50,
        default=None,
    )

    class Meta:
        model = TicketAlert
        fields = (
            'id', 'user', 'event', 'event_name', 'artist', 'artist_name',
            'email', 'phone', 'full_name', 'watched_event_ids',
            'desired_quantity', 'query', 'created_at', 'notified', 'notified_at',
        )
        read_only_fields = ('id', 'user', 'created_at', 'notified', 'notified_at')
        extra_kwargs = {
            'event': {'required': False, 'allow_null': True},
            'artist': {'required': False, 'allow_null': True},
            'email': {'required': False, 'allow_blank': True},
            'desired_quantity': {'required': False, 'allow_null': True},
        }

    def validate(self, attrs):
        event = attrs.get('event')
        artist = attrs.get('artist')
        if event and artist:
            raise serializers.ValidationError('Provide either event or artist, not both.')
        if not event and not artist and not (attrs.get('query') or '').strip():
            raise serializers.ValidationError('event, artist or query is required.')
        return attrs


class OfferSerializer(serializers.ModelSerializer):
    """Serializer for Offer model"""
    buyer_username = serializers.CharField(source='buyer.username', read_only=True)
    ticket_details = TicketListSerializer(source='ticket', read_only=True)
    is_expired = serializers.SerializerMethodField()
    is_checkout_expired = serializers.SerializerMethodField()
    time_remaining = serializers.SerializerMethodField()
    checkout_time_remaining = serializers.SerializerMethodField()
    purchase_completed = serializers.SerializerMethodField()
    ticket_listing_status = serializers.CharField(source='ticket.status', read_only=True)
    
    class Meta:
        model = Offer
        fields = (
            'id', 'buyer', 'buyer_username', 'ticket', 'ticket_details',
            'amount', 'currency', 'quantity', 'status', 'expires_at', 'accepted_at', 'checkout_expires_at',
            'offer_round_count', 'parent_offer', 'counter_offer',
            'is_expired', 'is_checkout_expired',
            'time_remaining', 'checkout_time_remaining',
            'purchase_completed', 'ticket_listing_status',
            'created_at', 'updated_at'
        )
        read_only_fields = (
            'id', 'buyer', 'currency', 'expires_at', 'accepted_at', 'checkout_expires_at',
            'created_at', 'updated_at',
            'status', 'amount', 'ticket', 'quantity', 'offer_round_count',
            'parent_offer', 'counter_offer',
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # POST create still needs ticket/amount/quantity; PATCH is blocked on the viewset.
        if self.instance is None:
            from .models import Ticket
            self.fields['ticket'].read_only = False
            self.fields['amount'].read_only = False
            self.fields['quantity'].read_only = False
            self.fields['ticket'].queryset = Ticket.objects.all()
    
    def get_purchase_completed(self, obj):
        v = getattr(obj, '_purchase_done', None)
        if v is not None:
            return bool(v)
        return Order.objects.filter(
            related_offer_id=obj.id,
            status__in=['paid', 'completed'],
        ).exists()
    
    def get_is_expired(self, obj):
        from django.utils import timezone
        if obj.status == 'expired':
            return True
        if obj.status == 'accepted':
            # Pending-offer expires_at must not mark accepted offers "expired" while checkout is open
            if obj.checkout_expires_at:
                return timezone.now() > obj.checkout_expires_at
            return False
        if obj.expires_at:
            return timezone.now() > obj.expires_at
        return False
    
    def get_is_checkout_expired(self, obj):
        from django.utils import timezone
        if obj.status == 'accepted' and obj.checkout_expires_at:
            return timezone.now() > obj.checkout_expires_at
        return False
    
    def get_time_remaining(self, obj):
        from django.utils import timezone
        if obj.expires_at:
            remaining = obj.expires_at - timezone.now()
            return max(0, int(remaining.total_seconds()))
        return None
    
    def get_checkout_time_remaining(self, obj):
        from django.utils import timezone
        if obj.status == 'accepted' and obj.checkout_expires_at:
            remaining = obj.checkout_expires_at - timezone.now()
            return max(0, int(remaining.total_seconds()))
        return None

    def validate(self, attrs):
        ticket = attrs.get('ticket')
        if ticket is None and getattr(self, 'instance', None) is not None:
            ticket = self.instance.ticket

        if 'amount' in attrs and attrs['amount'] is not None:
            from decimal import Decimal

            try:
                amt = Decimal(str(attrs['amount']))
            except Exception:
                raise serializers.ValidationError({'amount': 'Invalid offer amount.'})
            if amt <= 0:
                raise serializers.ValidationError({'amount': 'Offer amount must be greater than zero.'})

            if ticket is not None:
                cur = iso4217_for_ticket_listing(ticket)
                attrs['amount'] = quantize_money_decimal(amt, cur)
                if attrs['amount'] <= 0:
                    raise serializers.ValidationError({'amount': 'Offer amount must be greater than zero.'})

        if 'quantity' in attrs:
            quantity = attrs.get('quantity')
            if isinstance(quantity, bool) or quantity is None or quantity < 1:
                raise serializers.ValidationError(
                    {'quantity': 'Offer quantity must be at least one.'}
                )
        return attrs

    def create(self, validated_data):
        ticket = validated_data['ticket']
        validated_data['currency'] = iso4217_for_ticket_listing(ticket)
        return super().create(validated_data)

    def to_representation(self, instance):
        ret = super().to_representation(instance)
        cur = instance.currency or iso4217_for_ticket_listing(instance.ticket)
        if 'amount' in ret and ret['amount'] is not None:
            ret['amount'] = money_amount_for_api(instance.amount, cur)
        ret['currency'] = cur
        return ret


class EventRequestSerializer(serializers.ModelSerializer):
    """Authenticated seller submits a missing-event request from the Sell flow."""

    class Meta:
        model = EventRequest
        fields = ('id', 'event_hint', 'details', 'category', 'created_at')
        read_only_fields = ('id', 'created_at')

    def validate_details(self, value):
        text = (value or '').strip()
        if len(text) < 8:
            raise serializers.ValidationError('נא לתת לפחות משפט אחד עם פרטי האירוע.')
        return text

    def create(self, validated_data):
        request = self.context['request']
        user = request.user
        return EventRequest.objects.create(
            user=user,
            submitted_email=(getattr(user, 'email', None) or '').strip(),
            **validated_data,
        )


class ContactMessageSerializer(serializers.ModelSerializer):
    """Serializer for ContactMessage model"""
    
    class Meta:
        model = ContactMessage
        fields = ('id', 'name', 'email', 'order_number', 'message', 'created_at', 'is_resolved')
        read_only_fields = ('id', 'created_at', 'is_resolved')

    def validate_message(self, value):
        if len(value or '') > 5000:
            raise serializers.ValidationError('ההודעה ארוכה מדי (עד 5,000 תווים).')
        return value
