from functools import partial
import logging
from decimal import Decimal
from datetime import timedelta

from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.core.exceptions import ObjectDoesNotExist
from django.db.models import Sum
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html, format_html_join
from django.utils.safestring import mark_safe
from .models import (
    AnnouncementBanner,
    AffiliatePartner,
    AnalyticsEvent,
    Artist,
    ContactMessage,
    Coupon,
    CouponRedemption,
    Event,
    EventRequest,
    GlobalFeeSettings,
    Offer,
    Order,
    PayMeWebhookIdempotency,
    PayMeWebhookLog,
    SellerBonusCampaign,
    SellerPayout,
    Ticket,
    User,
    Venue,
    VenueSection,
)
from .admin_pdf_url import get_ticket_pdf_admin_url, get_ticket_receipt_admin_url

_admin_log = logging.getLogger(__name__)


def _admin_pdf_safe_fallback():
    """Non-throwing HTML for admin when PDF URL/preview cannot be built or delivered."""
    return mark_safe('<span style="color:red;">File Error / Missing</span>')


def _admin_missing_media_message():
    try:
        return format_html(
            '<div style="padding:12px;border:1px solid #fecaca;background:#fef2f2;border-radius:8px;'
            'max-width:720px;color:#991b1b;line-height:1.45;">'
            '<strong>File not found or corrupted.</strong> '
            'The stored path may reference a file that no longer exists (for example legacy uploads on '
            'ephemeral disk before Cloudinary), or Cloudinary cannot deliver this asset (401/404).'
            '</div>'
        )
    except Exception as exc:
        _admin_log.warning('_admin_missing_media_message failed: %s', exc, exc_info=True)
        return _admin_pdf_safe_fallback()


def _admin_image_preview_html(fieldfile):
    """Signed Cloudinary URL or local storage; show missing banner if unreachable."""
    try:
        from django.conf import settings
        from users.serializers import resolved_image_url

        if not fieldfile:
            return format_html('<span style="color:#64748b;">אין קובץ</span>')
        if getattr(settings, 'USE_CLOUDINARY', False):
            url = resolved_image_url(None, fieldfile)
            if not url:
                return _admin_missing_media_message()
            return format_html(
                '<img src="{}" style="max-height:220px;border-radius:8px;border:1px solid #e2e8f0;" alt="" />',
                url,
            )
        try:
            if not fieldfile.storage.exists(fieldfile.name):
                return _admin_missing_media_message()
        except Exception:
            return _admin_missing_media_message()
        try:
            src = fieldfile.url
        except Exception:
            return _admin_missing_media_message()
        return format_html(
            '<img src="{}" style="max-height:220px;border-radius:8px;border:1px solid #e2e8f0;" alt="" />',
            src,
        )
    except Exception as exc:
        _admin_log.exception('_admin_image_preview_html failed: %s', exc)
        return _admin_pdf_safe_fallback()


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ['username', 'email', 'role', 'phone_number', 'agreed_to_marketing', 'is_active', 'date_joined']
    list_filter = ['role', 'agreed_to_marketing', 'is_active', 'is_staff', 'date_joined']
    
    # Properly handle fieldsets for Django 6.0 compatibility
    fieldsets = list(BaseUserAdmin.fieldsets) + [
        ('Additional Info', {
            'fields': (
                'role', 'phone_number', 'agreed_to_marketing',
                'marketing_opt_in_at', 'marketing_opt_in_ip', 'profile_image',
            ),
        }),
        (
            'Seller payout (bank transfer)',
            {
                'fields': (
                    'account_holder_name',
                    'bank_name',
                    'branch_number',
                    'account_number',
                    'payout_details',
                ),
                'classes': ('collapse',),
            },
        ),
    ]
    
    # Properly handle add_fieldsets for Django 6.0 compatibility  
    add_fieldsets = list(BaseUserAdmin.add_fieldsets) + [
        ('Additional Info', {'fields': ('role', 'phone_number', 'agreed_to_marketing', 'profile_image')}),
    ]


@admin.register(Ticket)
class TicketAdmin(admin.ModelAdmin):
    APPROVABLE_TICKET_STATUSES = ('pending_approval', 'active')

    list_display = [
        'id',
        'event_name_display',
        'seller_display',
        'risk_level',
        'verification_status',
        'ticket_type',
        'original_price',
        'status',
        'pdf_staff_link',
        'receipt_staff_link',
        'reservation_info',
        'created_at',
    ]
    list_filter = ['verification_status', 'ticket_type', 'status', 'split_type', 'is_obstructed_view', 'created_at', 'event_date']
    search_fields = ['event_name', 'seller__username', 'venue', 'section_legacy', 'custom_section_text', 'row']
    readonly_fields = ['created_at', 'updated_at']
    actions = [
        'approve_and_activate_selected',
        'force_release_expired_reservations',
        'force_release_all_reserved',
    ]
    fieldsets = (
        ('Event & Seller Information', {
            'fields': ('event', 'seller', 'event_name', 'event_date', 'venue')
        }),
        ('Ticket Details', {
            'fields': ('ticket_type', 'verification_status', 'pdf_file', 'receipt_file', 'delivery_method')
        }),
        ('Seating Information', {
            'fields': (
                'venue_section',
                'custom_section_text',
                'section_legacy',
                'row',
                'seat_numbers',
                'row_number',
                'seat_number',
                'seat_row',
                'is_obstructed_view',
                'is_together',
            )
        }),
        ('Pricing', {
            'fields': ('original_price', 'asking_price'),
            'description': 'For IL events, asking_price must not exceed face value (original_price). Receipt files are optional.'
        }),
        ('Quantity & Split Options', {
            'fields': ('available_quantity', 'split_type')
        }),
        ('Status & Reservations', {
            'fields': ('status', 'reserved_at', 'reserved_by', 'reservation_email')
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',)
        }),
    )

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        try:
            return qs.select_related('seller', 'event', 'event__venue_place', 'venue_section', 'reserved_by')
        except Exception as exc:
            _admin_log.warning('TicketAdmin.get_queryset select_related failed: %s', exc)
            return qs

    def event_name_display(self, obj):
        try:
            name = getattr(obj, 'event_name', None) or ''
            name = str(name).strip()
            return (name[:120] + '…') if len(name) > 120 else (name or '—')
        except Exception as exc:
            _admin_log.warning('TicketAdmin.event_name_display failed pk=%s: %s', getattr(obj, 'pk', None), exc)
            return '—'

    event_name_display.short_description = 'Event name'
    event_name_display.admin_order_field = 'event_name'

    def seller_display(self, obj):
        try:
            if not getattr(obj, 'seller_id', None):
                return '—'
            u = obj.seller
            if u is None:
                return '—'
            return u.get_username() or str(u.pk)
        except Exception as exc:
            _admin_log.warning('TicketAdmin.seller_display failed pk=%s: %s', getattr(obj, 'pk', None), exc)
            return '—'

    seller_display.short_description = 'Seller'
    seller_display.admin_order_field = 'seller__username'

    def get_readonly_fields(self, request, obj=None):
        ro = list(super().get_readonly_fields(request, obj))
        if obj and obj.pk:
            ro += [
                'event',
                'pdf_file_display',
                'pdf_inline_preview',
            ]
        return ro

    def get_fieldsets(self, request, obj=None):
        if obj is None:
            return self.fieldsets
        out = []
        for title, options in self.fieldsets:
            row = []
            for name in options.get('fields', ()):
                if name == 'pdf_file':
                    # Keep native FileField upload so staff can replace a bad PDF,
                    # plus the existing staff link / open-in-tab helpers.
                    row.extend(['pdf_file', 'pdf_file_display', 'pdf_inline_preview'])
                else:
                    row.append(name)
            out.append((title, {**options, 'fields': tuple(row)}))
        return tuple(out)

    def risk_level(self, obj):
        try:
            if not getattr(obj, 'seller_id', None):
                return '—'
            try:
                seller = obj.seller
            except ObjectDoesNotExist:
                return '—'
            if seller is None:
                return '—'
            fresh_cutoff = timezone.now() - timedelta(hours=48)
            op = getattr(obj, 'original_price', None)
            if op is None:
                op = Decimal('0')
            else:
                op = Decimal(str(op))
            price_high = op > Decimal('1000')
            dj = getattr(seller, 'date_joined', None)
            if dj is None:
                seller_new = False
            else:
                seller_new = dj > fresh_cutoff
            if price_high or seller_new:
                return mark_safe(
                    '<span style="color:#b91c1c;font-weight:700;" title="מחיר &gt; 1000 ₪ או מוכר חדש (&lt; 48 שעות)">אדום · High Risk</span>'
                )
            return mark_safe('<span style="color:#15803d;font-weight:600;">ירוק · Normal</span>')
        except Exception as exc:
            _admin_log.warning('TicketAdmin.risk_level failed pk=%s: %s', getattr(obj, 'pk', None), exc)
            return '—'

    risk_level.short_description = 'רמת סיכון / Risk Level'

    def pdf_staff_link(self, obj):
        try:
            pdf = getattr(obj, 'pdf_file', None)
            if not pdf or not str(getattr(pdf, 'name', None) or '').strip():
                return _admin_pdf_safe_fallback()
            try:
                url = get_ticket_pdf_admin_url(obj)
            except Exception as url_exc:
                _admin_log.warning(
                    'TicketAdmin.pdf_staff_link URL helper failed pk=%s: %s',
                    getattr(obj, 'pk', None),
                    url_exc,
                )
                return _admin_pdf_safe_fallback()
            if not url:
                return _admin_pdf_safe_fallback()
            try:
                return format_html(
                    '<a href="{}" target="_blank" rel="noopener noreferrer">PDF</a>',
                    url,
                )
            except Exception as fmt_exc:
                _admin_log.warning(
                    'TicketAdmin.pdf_staff_link format_html failed pk=%s: %s',
                    getattr(obj, 'pk', None),
                    fmt_exc,
                )
                return _admin_pdf_safe_fallback()
        except Exception as exc:
            _admin_log.warning(
                'TicketAdmin.pdf_staff_link failed pk=%s: %s',
                getattr(obj, 'pk', None),
                exc,
            )
            return _admin_pdf_safe_fallback()

    pdf_staff_link.short_description = 'PDF (סטאף)'

    def receipt_staff_link(self, obj):
        try:
            rf = getattr(obj, 'receipt_file', None)
            if not rf or not str(getattr(rf, 'name', None) or '').strip():
                return mark_safe('<span style="color:#64748b;">—</span>')
            url = get_ticket_receipt_admin_url(obj)
            if not url:
                return _admin_pdf_safe_fallback()
            return format_html(
                '<a href="{}" target="_blank" rel="noopener noreferrer">קבלה</a>',
                url,
            )
        except Exception:
            _admin_log.exception('TicketAdmin.receipt_staff_link failed pk=%s', getattr(obj, 'pk', None))
            return _admin_pdf_safe_fallback()

    receipt_staff_link.short_description = 'הוכחת קנייה'

    def pdf_file_display(self, obj):
        try:
            pdf = getattr(obj, 'pdf_file', None)
            if not pdf or not str(getattr(pdf, 'name', None) or '').strip():
                return _admin_pdf_safe_fallback()
            url = get_ticket_pdf_admin_url(obj)
            if not url:
                return _admin_pdf_safe_fallback()
            try:
                return format_html(
                    '<a class="button" style="padding:8px 12px;display:inline-block;margin-top:4px;" '
                    'href="{}" target="_blank" rel="noopener noreferrer">פתיחה / הורדת PDF (קישור חתום לסטאף)</a>',
                    url,
                )
            except Exception as fmt_exc:
                _admin_log.warning(
                    'TicketAdmin.pdf_file_display format_html failed pk=%s: %s',
                    getattr(obj, 'pk', None),
                    fmt_exc,
                    exc_info=True,
                )
                return _admin_pdf_safe_fallback()
        except Exception:
            _admin_log.exception('TicketAdmin.pdf_file_display failed pk=%s', getattr(obj, 'pk', None))
            return _admin_pdf_safe_fallback()

    pdf_file_display.short_description = 'קובץ PDF (גישת מנהל)'

    def pdf_inline_preview(self, obj):
        try:
            pdf = getattr(obj, 'pdf_file', None)
            if not pdf or not str(getattr(pdf, 'name', None) or '').strip():
                return _admin_pdf_safe_fallback()
            url = get_ticket_pdf_admin_url(obj)
            if not url:
                return _admin_pdf_safe_fallback()
            try:
                return format_html(
                    '<a href="{}" target="_blank" rel="noopener noreferrer" '
                    'style="display:inline-block;padding:14px 26px;background:linear-gradient(135deg,#0284c7 0%,#0369a1 100%);'
                    'color:#fff!important;font-weight:700;text-decoration:none;border-radius:10px;'
                    'box-shadow:0 3px 10px rgba(3,105,161,0.35);font-size:16px;line-height:1.35;'
                    'border:1px solid #0369a1;">פתח PDF מאובטח בחלון חדש</a>'
                    '<p style="margin-top:12px;color:#475569;font-size:13px;max-width:560px;line-height:1.5;">'
                    'דפדפנים מודרניים חוסמים לעיתים תצוגת PDF בתוך העמוד; פתיחה בלשונית חדשה היא הדרך התקינה לצפייה בסטאף.</p>',
                    url,
                )
            except Exception as fmt_exc:
                _admin_log.warning(
                    'TicketAdmin.pdf_inline_preview format_html failed pk=%s: %s',
                    getattr(obj, 'pk', None),
                    fmt_exc,
                    exc_info=True,
                )
                return _admin_pdf_safe_fallback()
        except Exception:
            _admin_log.exception('TicketAdmin.pdf_inline_preview failed pk=%s', getattr(obj, 'pk', None))
            return _admin_pdf_safe_fallback()

    pdf_inline_preview.short_description = 'PDF (פתיחה בלשונית חדשה)'

    @admin.action(description='Approve & Activate Selected Tickets (אישור והפעלת כרטיסים)')
    def approve_and_activate_selected(self, request, queryset):
        # Only listings still awaiting a decision (or already live) may be (re)activated.
        # Never flip sold / reserved / taken / payout-stage tickets back to 'active': that
        # would put an already-sold ticket on sale again (double sale).
        approvable = queryset.filter(status__in=self.APPROVABLE_TICKET_STATUSES)
        skipped = queryset.exclude(status__in=self.APPROVABLE_TICKET_STATUSES).count()
        updated = approvable.update(verification_status='מאומת', status='active')
        self.message_user(
            request,
            f'אושרו והופעלו {updated} כרטיסים · Approved and activated {updated} ticket(s).',
        )
        if skipped:
            self.message_user(
                request,
                f'דולגו {skipped} כרטיסים שכבר נמכרו, שמורים או בתשלום · '
                f'Skipped {skipped} sold/reserved/payout ticket(s).',
                level=messages.WARNING,
            )
    
    def reservation_info(self, obj):
        """Display reservation information in admin list"""
        try:
            from users.ticket_status import cart_locked_until, ticket_is_cart_locked

            if getattr(obj, 'status', None) == 'reserved':
                if ticket_is_cart_locked(obj):
                    until = cart_locked_until(obj)
                    time_remaining = until - timezone.now() if until else None
                    if time_remaining and time_remaining.total_seconds() > 0:
                        minutes = int(time_remaining.total_seconds() / 60)
                        try:
                            rb = obj.reserved_by
                            reserved_by = rb.username if rb else (obj.reservation_email or 'Guest')
                        except ObjectDoesNotExist:
                            reserved_by = obj.reservation_email or 'Guest'
                        return format_html(
                            '<span style="color: orange;">Reserved by {}<br/>{} min remaining</span>',
                            reserved_by,
                            minutes,
                        )
                if obj.reserved_at or obj.locked_until:
                    return mark_safe('<span style="color: red;">EXPIRED</span>')
            return '-'
        except Exception as exc:
            _admin_log.warning('TicketAdmin.reservation_info failed pk=%s: %s', getattr(obj, 'pk', None), exc)
            return '-'

    reservation_info.short_description = 'Reservation Info'
    
    @admin.action(description='Force Release Expired Reservations')
    def force_release_expired_reservations(self, request, queryset):
        """
        Admin action to force release all expired reservations immediately
        """
        import logging
        logger = logging.getLogger(__name__)
        
        from users.ticket_status import expired_cart_reservation_q

        expired_reservations = Ticket.objects.filter(expired_cart_reservation_q())
        
        count = expired_reservations.count()
        
        if count > 0:
            ticket_ids = list(expired_reservations.values_list('id', flat=True))
            logger.info(f'Admin {request.user.username} force-released {count} expired reservation(s) for tickets: {ticket_ids}')
            
            expired_reservations.update(
                status='active',
                reserved_at=None,
                locked_until=None,
                reserved_by=None,
                reservation_email=None
            )
            
            self.message_user(request, f'Successfully released {count} expired reservation(s).')
        else:
            self.message_user(request, 'No expired reservations found.')
    
    @admin.action(description='Force Release ALL Reserved Tickets')
    def force_release_all_reserved(self, request, queryset):
        """
        Admin action to force release ALL reserved tickets (regardless of expiry)
        Use this as a one-time fix to clear stuck reservations
        """
        import logging
        logger = logging.getLogger(__name__)
        
        all_reserved = Ticket.objects.filter(status='reserved')
        count = all_reserved.count()
        
        if count > 0:
            ticket_ids = list(all_reserved.values_list('id', flat=True))
            logger.info(f'Admin {request.user.username} force-released ALL {count} reserved ticket(s): {ticket_ids}')
            
            all_reserved.update(
                status='active',
                reserved_at=None,
                reserved_by=None,
                reservation_email=None
            )
            
            self.message_user(request, f'Successfully released ALL {count} reserved ticket(s).')
        else:
            self.message_user(request, 'No reserved tickets found.')
    
    force_release_expired_reservations.short_description = 'Force Release Expired Reservations'
    force_release_all_reserved.short_description = 'Force Release ALL Reserved Tickets'


@admin.register(Artist)
class ArtistAdmin(admin.ModelAdmin):
    list_display = ['name', 'ordering_priority', 'slug', 'category', 'genre', 'is_international', 'created_at']
    list_display_links = ['name']
    list_editable = ['ordering_priority']
    list_filter = ['category', 'is_international', 'genre', 'created_at']
    search_fields = ['name', 'slug', 'description', 'genre']
    readonly_fields = ['created_at', 'updated_at', 'slug', 'image_delivery_preview', 'cover_image_delivery_preview']
    fieldsets = (
        ('Basic Information', {
            'fields': ('name', 'slug', 'category', 'is_international', 'ordering_priority', 'genre', 'description', 'bottom_seo_text')
        }),
        ('Media & Images', {
            'fields': ('image', 'cover_image', 'image_delivery_preview', 'cover_image_delivery_preview')
        }),
        ('Social Links', {
            'fields': ('youtube_link', 'spotify_link')
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',)
        }),
    )

    @admin.display(description='Country', ordering='country')
    def country_display(self, obj):
        return obj.get_country_display() if obj else '—'

    def image_delivery_preview(self, obj):
        return _admin_image_preview_html(getattr(obj, 'image', None))

    image_delivery_preview.short_description = 'Image preview (delivery check)'

    def cover_image_delivery_preview(self, obj):
        return _admin_image_preview_html(getattr(obj, 'cover_image', None))

    cover_image_delivery_preview.short_description = 'Cover preview (delivery check)'


class VenueSectionInline(admin.TabularInline):
    model = VenueSection
    extra = 1


@admin.register(Venue)
class VenueAdmin(admin.ModelAdmin):
    list_display = ['name', 'city', 'created_at']
    search_fields = ['name', 'city']
    inlines = [VenueSectionInline]


class EventWhenFilter(admin.SimpleListFilter):
    title = 'מתי'
    parameter_name = 'when'

    def lookups(self, request, model_admin):
        return [('upcoming', 'אירועים עתידיים'), ('past', 'אירועים שעברו')]

    def queryset(self, request, queryset):
        now = timezone.now()
        if self.value() == 'upcoming':
            return queryset.filter(date__gte=now)
        if self.value() == 'past':
            return queryset.filter(date__lt=now)
        return queryset


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = [
        'name', 'ordering_priority', 'tickets_on_sale', 'site_link', 'artist', 'category', 'high_demand',
        'status', 'date', 'venue', 'city', 'home_team', 'away_team', 'country_display', 'created_at',
    ]
    list_display_links = ['name']
    list_editable = ['ordering_priority']
    list_filter = [EventWhenFilter, 'status', 'category', 'high_demand', 'artist', 'venue', 'city', 'country', 'age_restriction', 'date', 'created_at']
    date_hierarchy = 'date'
    autocomplete_fields = ['artist']
    list_per_page = 50

    def get_urls(self):
        from django.urls import path as dj_path

        custom = [
            dj_path(
                'import-winter-2027/',
                self.admin_site.admin_view(self.import_winter_2027_view),
                name='users_event_import_winter_2027',
            ),
        ]
        return custom + super().get_urls()

    def import_winter_2027_view(self, request):
        """
        Superuser-only button for ``add_winter_2027_events`` (no paid Render Shell needed).
        GET shows the dry-run preview; POST adds the events. Additive and idempotent:
        existing artists, venues and events are never edited.
        """
        from io import StringIO

        from django.core.management import call_command
        from django.shortcuts import render

        if not request.user.is_superuser:
            self.message_user(request, 'רק מנהל-על יכול להוסיף אירועים בכמות.', level=messages.ERROR)
            return redirect('admin:index')

        if request.method == 'POST':
            out = StringIO()
            try:
                call_command('add_winter_2027_events', '--apply', stdout=out)
            except Exception:
                logging.getLogger(__name__).exception('add_winter_2027_events failed from admin')
                self.message_user(request, 'ההוספה נכשלה ולא נשמר דבר. בדקו את הלוגים.', level=messages.ERROR)
                return redirect('admin:users_event_import_winter_2027')
            lines = [ln for ln in out.getvalue().strip().splitlines() if ln.startswith('נוספו')]
            summary = lines[-1] if lines else ''
            self.message_user(request, f'בוצע. {summary}', level=messages.SUCCESS)
            return redirect('admin:users_event_changelist')

        out = StringIO()
        call_command('add_winter_2027_events', stdout=out)
        context = {
            **self.admin_site.each_context(request),
            'title': 'הוספת הופעות חורף 2026-27',
            'preview': out.getvalue(),
            'opts': self.model._meta,
        }
        return render(request, 'admin/import_winter_2027_confirm.html', context)

    def get_queryset(self, request):
        from django.db.models import Count, Q

        return (
            super()
            .get_queryset(request)
            .select_related('artist')
            .annotate(
                _tickets_on_sale=Count(
                    'tickets', filter=Q(tickets__status='active', tickets__available_quantity__gt=0)
                )
            )
        )

    @admin.display(description='כרטיסים למכירה', ordering='_tickets_on_sale')
    def tickets_on_sale(self, obj):
        return getattr(obj, '_tickets_on_sale', None)

    @admin.display(description='באתר')
    def site_link(self, obj):
        from .seo import event_canonical_url

        if not obj or not obj.pk:
            return '—'
        return format_html('<a href="{}" target="_blank" rel="noopener">צפייה ↗</a>', event_canonical_url(obj))
    search_fields = ['name', 'slug', 'legacy_slug', 'venue', 'city', 'artist__name', 'home_team', 'away_team', 'tournament']
    readonly_fields = ['created_at', 'updated_at', 'view_count', 'image_delivery_preview', 'slug', 'legacy_slug']
    fieldsets = (
        ('Basic Information', {
            'fields': ('artist', 'name', 'slug', 'legacy_slug', 'category', 'status', 'high_demand', 'ordering_priority')
        }),
        ('Location & Timing', {
            'fields': ('venue', 'venue_place', 'city', 'country', 'date', 'ends_at', 'doors_open')
        }),
        ('Event Details', {
            'fields': ('age_restriction', 'image', 'image_delivery_preview', 'view_count')
        }),
        ('Sports Data', {
            'fields': ('home_team', 'away_team', 'tournament'),
            'classes': ('collapse',),
            'description': 'Optional fields for sports events only'
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',)
        }),
    )

    @admin.display(description='Country', ordering='country')
    def country_display(self, obj):
        return obj.get_country_display() if obj else '—'

    def image_delivery_preview(self, obj):
        return _admin_image_preview_html(getattr(obj, 'image', None))

    image_delivery_preview.short_description = 'Image preview (delivery check)'

    actions = ['duplicate_events', 'cancel_event_and_freeze_payouts']

    @admin.action(description='שכפל אירוע (למועד נוסף)')
    def duplicate_events(self, request, queryset):
        created = []
        for ev in queryset:
            ev.pk = None
            ev.id = None
            ev._state.adding = True
            ev.slug = None
            ev.legacy_slug = None
            ev.view_count = 0
            ev.name = f'{ev.name} (עותק)'
            ev.save()
            created.append(ev)
        if len(created) == 1:
            self.message_user(request, 'האירוע שוכפל. עדכנו תאריך ושם ושמרו.', level=messages.SUCCESS)
            return redirect(reverse('admin:users_event_change', args=[created[0].pk]))
        self.message_user(request, f'שוכפלו {len(created)} אירועים. עדכנו את התאריכים שלהם.', level=messages.SUCCESS)
        return None

    @admin.action(description='בטל אירוע והקפא תשלומים למוכרים')
    def cancel_event_and_freeze_payouts(self, request, queryset):
        """
        Cancel the event, move its paid orders to needs_refund (buyers must be refunded in PayMe),
        open a dispute so nothing is released, and cancel pending seller payouts. Transferred
        payouts get a clawback marker for manual recovery.
        """
        from django.core.exceptions import ValidationError
        from django.db import transaction

        from users.models import SellerPayout
        from users.payments import CLAWBACK_MARKER, _add_order_marker
        from wallets.services import cancel_seller_payout

        events = 0
        orders_count = 0
        payouts_cancelled = 0
        clawbacks = 0
        delisted = 0
        for event_pk in list(queryset.values_list('pk', flat=True)):
            with transaction.atomic():
                event = Event.objects.select_for_update().get(pk=event_pk)
                event.status = 'בוטל'
                event.save(update_fields=['status', 'updated_at'])
                events += 1
                orders = Order.objects.select_for_update().filter(
                    ticket__event=event, status__in=('paid', 'completed')
                )
                cancelled_order_ids = []
                for order in list(orders):
                    order.status = 'needs_refund'
                    order.dispute_open = True
                    fields = ['status', 'dispute_open', 'updated_at']
                    fields += _add_order_marker(order, 'event_cancelled', set_at=True)
                    orders_count += 1
                    payout = SellerPayout.objects.select_for_update().filter(order_id=order.pk).first()
                    if payout is not None:
                        clawback = None
                        if payout.payout_status == SellerPayout.PayoutStatus.TRANSFERRED:
                            clawback = f'{CLAWBACK_MARKER} payout={payout.pk} transferred'
                        elif payout.payout_status != SellerPayout.PayoutStatus.CANCELLED:
                            try:
                                with transaction.atomic():
                                    cancel_seller_payout(
                                        payout,
                                        reason=f'event #{event.pk} cancelled',
                                        acting_user=request.user,
                                    )
                                payouts_cancelled += 1
                            except Exception as exc:  # never abort the whole event cancel for one payout
                                _admin_log.warning(
                                    'cancel_event: payout reversal failed payout=%s: %s', payout.pk, exc
                                )
                                clawback = f'{CLAWBACK_MARKER} payout={payout.pk} reversal_failed'
                        if clawback:
                            fields += _add_order_marker(order, clawback)
                            clawbacks += 1
                    order.save(update_fields=sorted(set(fields)))
                    cancelled_order_ids.append(order.pk)
                if cancelled_order_ids:
                    # Tell buyers/sellers only after the cancel is durable; email failures are logged,
                    # never raised into the admin action.
                    transaction.on_commit(
                        partial(_notify_event_cancelled_safely, event.pk, tuple(cancelled_order_ids))
                    )
                # Pull every unsold listing of the cancelled event off the market (incl. live holds,
                # so an expiring hold can't bounce back to 'active' and be bought).
                delisted += Ticket.objects.filter(
                    event=event, status__in=('active', 'pending_approval', 'reserved')
                ).update(status='rejected', updated_at=timezone.now())
        self.message_user(
            request,
            f'בוטלו {events} אירועים; {delisted} כרטיסים הורדו מהמכירה; {orders_count} הזמנות סומנו להחזר כספי; '
            f'{payouts_cancelled} תשלומי מוכר בוטלו; {clawbacks} דורשים השבה ידנית מהמוכר.',
            level=messages.SUCCESS if not clawbacks else messages.WARNING,
        )


def _notify_event_cancelled_safely(event_id, order_ids):
    """Send event-cancelled emails off the admin request thread (sync under tests). Never raises."""
    import threading

    from django.conf import settings as dj_settings
    from django.db import close_old_connections

    def _run():
        try:
            from users.notifications import notify_event_cancelled

            notify_event_cancelled(event_id, order_ids)
        except Exception:
            _admin_log.exception('cancel_event: notification emails failed event=%s', event_id)

    if getattr(dj_settings, 'TESTING', False):
        _run()
        return

    def _threaded():
        close_old_connections()
        try:
            _run()
        finally:
            close_old_connections()

    try:
        threading.Thread(target=_threaded, name=f'tradetix-event-cancel-{event_id}', daemon=False).start()
    except Exception:
        _admin_log.exception('cancel_event: could not start notification thread event=%s', event_id)


class OrderAttentionFilter(admin.SimpleListFilter):
    """Orders that need a human: paid at PayMe but stuck, or refunds waiting too long."""

    title = 'דורש טיפול'
    parameter_name = 'attention'

    def lookups(self, request, model_admin):
        return [
            ('stuck_paid', 'שולם ב-PayMe אבל תקוע בהמתנה לתשלום'),
            ('refund_overdue', 'ממתין להחזר כספי יותר מ-24 שעות'),
        ]

    def queryset(self, request, queryset):
        if self.value() == 'stuck_paid':
            return queryset.filter(pk__in=stuck_paid_order_ids())
        if self.value() == 'refund_overdue':
            return queryset.filter(
                status='needs_refund', needs_refund_at__lt=timezone.now() - timedelta(hours=24)
            )
        return queryset


def stuck_paid_order_ids():
    """pending_payment orders whose stored PayMe status already looks completed (e.g. order 135)."""
    from .order_cleanup import payme_status_looks_completed

    rows = (
        Order.objects.filter(status='pending_payment')
        .exclude(payme_status__isnull=True)
        .exclude(payme_status='')
        .order_by('-pk')
        .values_list('pk', 'payme_status')[:2000]
    )
    return [pk for pk, st in rows if payme_status_looks_completed(st)]


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    """
    Orders awaiting PayMe: use action
    "Finalize stuck PayMe orders (mark paid)" after confirming payment in PayMe dashboard.
    """

    list_display = [
        'id',
        'user',
        'guest_email',
        'status',
        'payme_status',
        'payme_transaction_id_short',
        'total_amount',
        'coupon_code_snapshot',
        'affiliate_commission',
        'currency',
        'event_name',
        'payment_deadline',
        'needs_refund_at',
        'dispute_open',
        'created_at',
    ]
    # status includes 'needs_refund' (late PayMe payment, tickets gone): staff refund manually.
    list_filter = [OrderAttentionFilter, 'status', 'dispute_open', 'needs_refund_at', 'created_at']
    search_fields = [
        'id',
        'user__username',
        'user__email',
        'guest_email',
        'event_name',
        'coupon_code_snapshot',
        'payme_transaction_id',
    ]
    readonly_fields = [
        'created_at',
        'updated_at',
        'payment_confirm_token',
        'payment_deadline',
        'needs_refund_at',
        'needs_refund_reason',
    ]
    actions = [
        'resend_ticket_email',
        'finalize_stuck_payme_orders',
        'reconcile_paid_order_inventory',
        'mark_money_alerts_handled',
    ]
    list_per_page = 50
    list_select_related = ['user']
    show_full_result_count = False
    ordering = ['-id']

    _FINALIZE_MAX_ORDERS = 10

    @admin.action(description='סמן התראות כספיות כטופלו (חיוב כפול / גבייה חזרה / החזר חלקי)')
    def mark_money_alerts_handled(self, request, queryset):
        """Clears the order from the dashboard money alerts; the history stays in needs_refund_reason."""
        from django.db import transaction

        from users.payments import STAFF_RESOLVED_MARKER

        done = 0
        with transaction.atomic():
            for order in queryset.select_for_update()[:200]:
                reason = order.needs_refund_reason or ''
                if not reason or reason.endswith(STAFF_RESOLVED_MARKER):
                    continue
                note = f'{reason}; {STAFF_RESOLVED_MARKER}'
                order.needs_refund_reason = note[-255:]
                order.save(update_fields=['needs_refund_reason', 'updated_at'])
                done += 1
        _admin_log.info('money alerts marked handled orders=%s by_user_id=%s', done, request.user.pk)
        self.message_user(request, f'{done} הזמנות סומנו כטופלו.', level=messages.SUCCESS)

    def changelist_view(self, request, extra_context=None):
        try:
            stuck = stuck_paid_order_ids()
        except Exception:
            _admin_log.exception('stuck-paid order check failed')
            stuck = []
        if stuck:
            ids = ', '.join(f'#{pk}' for pk in stuck[:10])
            self.message_user(
                request,
                f'שימו לב: {len(stuck)} הזמנות סומנו כמשולמות ב-PayMe אבל עדיין בהמתנה לתשלום ({ids}). '
                'בדקו בלוח PayMe ובסינון "דורש טיפול".',
                level=messages.WARNING,
            )
        return super().changelist_view(request, extra_context=extra_context)

    def save_model(self, request, obj, form, change):
        """
        Manual status→paid in Django admin must run the same fulfillment path as
        the PayMe webhook: mark tickets sold + ensure SellerPayout / wallet ledger.
        """
        super().save_model(request, obj, form, change)
        if obj.status != 'paid':
            return
        from users.payments import finalize_pending_order_to_paid

        ok, err = finalize_pending_order_to_paid(
            obj.pk,
            source=f'admin_save_model:user={getattr(request.user, "pk", None)}',
            force_from_admin=True,
        )
        if ok:
            self.message_user(
                request,
                f'Order #{obj.pk}: inventory marked sold and seller payout ledger updated.',
                level=messages.SUCCESS,
            )
            return
        self.message_user(
            request,
            f'Order #{obj.pk}: paid, but fulfillment/payout reconcile failed: {err}',
            level=messages.ERROR,
        )
        _admin_log.warning(
            'OrderAdmin.save_model finalize failed order_id=%s err=%s',
            obj.pk,
            err,
        )

    @admin.action(description='Resend Ticket Email')
    def resend_ticket_email(self, request, queryset):
        """Send the same paid-order ticket/receipt email as send_order_receipt / the PayMe webhook."""
        from users.utils.emails import buyer_deliverable_email, send_receipt_with_pdf

        orders = list(
            queryset.select_related('user', 'ticket', 'ticket__event').order_by('id')[: self._FINALIZE_MAX_ORDERS]
        )
        if queryset.count() > self._FINALIZE_MAX_ORDERS:
            messages.warning(
                request,
                f'Only the first {self._FINALIZE_MAX_ORDERS} selected orders were processed.',
            )
        if not orders:
            messages.warning(request, 'No orders selected.')
            return
        for order in orders:
            try:
                if order.status not in ('paid', 'completed'):
                    raise ValueError(
                        f'Order #{order.pk} status={order.status!r} (expected paid/completed).'
                    )
                recipient = buyer_deliverable_email(order)
                if not recipient:
                    raise ValueError(f'Order #{order.pk} has no deliverable buyer email.')
                send_receipt_with_pdf(recipient, order)
                messages.success(request, 'Email sent successfully!')
            except Exception as e:
                _admin_log.exception(
                    'OrderAdmin.resend_ticket_email failed order_id=%s',
                    getattr(order, 'pk', None),
                )
                messages.error(request, f'Failed to send: {str(e)}')

    @admin.action(description='Reconcile paid orders (sold tickets + seller payout)')
    def reconcile_paid_order_inventory(self, request, queryset):
        """Fix orders already marked paid without inventory/payout side-effects."""
        from django.db import transaction

        from users.payments import _fulfill_paid_order_ticket_rows
        from users.payout_ledger import ensure_seller_payout_for_order

        ok_count = 0
        fail_details: list[str] = []
        for order in queryset.filter(status='paid').order_by('id')[: self._FINALIZE_MAX_ORDERS]:
            try:
                with transaction.atomic():
                    locked = Order.objects.select_for_update().get(pk=order.pk)
                    _fulfill_paid_order_ticket_rows(locked)
                    ensure_seller_payout_for_order(locked)
                ok_count += 1
            except Exception as exc:
                fail_details.append(f'#{order.pk}: {exc}')
        if ok_count:
            self.message_user(
                request,
                f'Reconciled {ok_count} paid order(s): tickets sold + seller payout ensured.',
                level=messages.SUCCESS,
            )
        if fail_details:
            self.message_user(
                request,
                'Failed: ' + '; '.join(fail_details[:10]),
                level=messages.ERROR,
            )
        skipped = queryset.exclude(status='paid').count()
        if skipped:
            self.message_user(
                request,
                f'Skipped {skipped} non-paid order(s).',
                level=messages.WARNING,
            )

    @admin.display(description='PayMe sale id', ordering='payme_transaction_id')
    def payme_transaction_id_short(self, obj):
        tid = (getattr(obj, 'payme_transaction_id', None) or '').strip()
        if not tid:
            return '—'
        if len(tid) <= 24:
            return tid
        return f'{tid[:10]}…{tid[-8:]}'

    @staticmethod
    def _payme_verify_before_force_finalize(order) -> str | None:
        """Ask PayMe whether the stored sale is really completed for this amount. None = OK to finalize."""
        from services.payme_service import confirm_payme_sale_status
        from users.payments import payme_api_amount_matches_order

        sale_id = (order.payme_transaction_id or '').strip()
        if not sale_id:
            return 'no PayMe sale id on this order; cannot verify payment, refusing to mark paid'
        try:
            result = confirm_payme_sale_status(payme_sale_id=sale_id, order_id=order.pk)
        except Exception as exc:
            return f'PayMe API unavailable ({exc}); retry later'
        if not isinstance(result, dict) or not result.get('ok'):
            err = result.get('error') if isinstance(result, dict) else None
            return f'PayMe API unavailable ({err or "unknown"}); retry later'
        if not result.get('found'):
            return 'PayMe sale not found; refusing to finalize'
        if result.get('status') != 'success':
            return f'PayMe sale is not completed (status={result.get("status")!r}); refusing to finalize'
        raw = result.get('raw') if isinstance(result.get('raw'), dict) else {}
        amount_ok, reason = payme_api_amount_matches_order(order, raw)
        if not amount_ok:
            return f'PayMe amount mismatch ({reason}); refusing to finalize'
        return None

    @admin.action(description='Finalize stuck PayMe orders (mark paid)')
    def finalize_stuck_payme_orders(self, request, queryset):
        """
        Manual recovery when PayMe shows Completed but TradeTix is stuck on
        pending_payment or cancelled (e.g. Apple Pay webhook miss + abandoned cleanup).
        Requires confirmation + a stored PayMe sale id. Force-claims tickets for the buyer.
        """
        from users.payments import _FINALIZE_ADMIN_FORCE_STATUSES, finalize_pending_order_to_paid

        eligible_statuses = tuple(_FINALIZE_ADMIN_FORCE_STATUSES)
        skipped_status = queryset.exclude(status__in=eligible_statuses).count()
        candidate_qs = queryset.filter(status__in=eligible_statuses)
        skipped_no_sale = candidate_qs.filter(payme_transaction_id__isnull=True).count() + candidate_qs.filter(
            payme_transaction_id=''
        ).count()
        eligible_qs = (
            candidate_qs.exclude(payme_transaction_id__isnull=True)
            .exclude(payme_transaction_id='')
            .order_by('id')
        )
        eligible = list(eligible_qs[: self._FINALIZE_MAX_ORDERS])

        if not eligible:
            self.message_user(
                request,
                (
                    'No eligible orders. Only pending_payment / cancelled / pending orders with a '
                    'non-empty payme_transaction_id can be force-finalized. '
                    f'Skipped (wrong status): {skipped_status}; '
                    f'skipped (no PayMe sale id): {skipped_no_sale}.'
                ),
                level=messages.WARNING,
            )
            return None

        # Intermediate confirmation (POST apply=1 from template).
        if request.POST.get('apply') != '1':
            opts = self.model._meta
            context = {
                **self.admin_site.each_context(request),
                'opts': opts,
                'title': 'Confirm finalize stuck PayMe orders',
                'orders': eligible,
                'action': 'finalize_stuck_payme_orders',
                'queryset_pks': [o.pk for o in eligible],
                'skipped_status': skipped_status,
                'skipped_no_sale': skipped_no_sale,
                'media': self.media,
            }
            return render(request, 'admin/finalize_stuck_payme_orders_confirm.html', context)

        ok_count = 0
        fail_details: list[str] = []
        # On confirm, Django rebuilds queryset from _selected_action; re-check safety gates.
        for order in (
            queryset.filter(status__in=eligible_statuses)
            .exclude(payme_transaction_id__isnull=True)
            .exclude(payme_transaction_id='')
            .order_by('id')[: self._FINALIZE_MAX_ORDERS]
        ):
            prior_status = order.status
            verify_err = self._payme_verify_before_force_finalize(order)
            if verify_err:
                fail_details.append(f'#{order.pk}: {verify_err}')
                _admin_log.warning(
                    'admin finalize_stuck_payme_orders refused order_id=%s admin_user_id=%s reason=%s',
                    order.pk,
                    request.user.pk,
                    verify_err,
                )
                continue
            ok, err = finalize_pending_order_to_paid(
                order.pk,
                source=f'admin_manual_finalize:user={request.user.pk}',
                force_from_admin=True,
            )
            if ok:
                ok_count += 1
                _admin_log.warning(
                    'admin finalize_stuck_payme_orders success order_id=%s admin_user_id=%s '
                    'prior_status=%s payme_transaction_id=%s',
                    order.pk,
                    request.user.pk,
                    prior_status,
                    order.payme_transaction_id,
                )
            else:
                fail_details.append(f'#{order.pk}: {err or "finalize_failed"}')
                _admin_log.warning(
                    'admin finalize_stuck_payme_orders failed order_id=%s admin_user_id=%s '
                    'prior_status=%s err=%s',
                    order.pk,
                    request.user.pk,
                    prior_status,
                    err,
                )

        if ok_count:
            self.message_user(
                request,
                (
                    f'Finalized {ok_count} order(s) to paid '
                    '(tickets sold to buyer, inventory claimed, payout ledger updated).'
                ),
                level=messages.SUCCESS,
            )
        if fail_details:
            self.message_user(
                request,
                'Failed: ' + '; '.join(fail_details[:12]),
                level=messages.ERROR,
            )
        return None


@admin.register(AffiliatePartner)
class AffiliatePartnerAdmin(admin.ModelAdmin):
    list_display = ['id', 'name', 'email', 'is_active', 'commission_rate', 'created_at']
    list_filter = ['is_active']
    search_fields = ['name', 'email']


@admin.register(GlobalFeeSettings)
class GlobalFeeSettingsAdmin(admin.ModelAdmin):
    """
    Singleton Platform Settings: one row editable in Admin — drives live checkout fees.
    (service_fee_percentage ≡ base_buyer_fee_percent)
    """

    list_display = [
        'base_buyer_fee_percent',
        'base_seller_fee_percent',
        'buyer_coupon_discount_percent',
        'affiliate_commission_percent',
        'updated_at',
    ]
    readonly_fields = ['updated_at']
    fieldsets = (
        (
            'Platform service fee',
            {
                'fields': (
                    'base_buyer_fee_percent',
                    'base_seller_fee_percent',
                ),
                'description': (
                    'base_buyer_fee_percent is the platform service/operation fee shown at checkout '
                    '(e.g. 7.00 = 7%). Change it here — no code deploy required. '
                    'With a coupon: buyer pays (base buyer − coupon discount); affiliate gets '
                    'affiliate commission (0% for platform coupons); platform keeps the remainder.'
                ),
            },
        ),
        (
            'Coupon split',
            {
                'fields': (
                    'buyer_coupon_discount_percent',
                    'affiliate_commission_percent',
                ),
            },
        ),
        ('Meta', {'fields': ('updated_at',)}),
    )

    def has_add_permission(self, request):
        return not GlobalFeeSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        obj = GlobalFeeSettings.load()
        return redirect(reverse('admin:users_globalfeesettings_change', args=[obj.pk]))


@admin.register(Coupon)
class CouponAdmin(admin.ModelAdmin):
    list_display = [
        'code',
        'coupon_type',
        'affiliate',
        'is_active',
        'redemption_count',
        'max_redemptions_total',
        'discount_amount',
        'buyer_discount_rate',
        'affiliate_commission_rate',
        'platform_net_rate',
    ]
    list_filter = ['is_active', 'coupon_type', 'affiliate']
    search_fields = ['code', 'affiliate__name']


@admin.register(CouponRedemption)
class CouponRedemptionAdmin(admin.ModelAdmin):
    list_display = [
        'id',
        'coupon',
        'buyer_key',
        'status',
        'discount_amount',
        'affiliate_commission',
        'platform_net_fee',
        'order',
        'created_at',
    ]
    list_filter = ['status', 'coupon']
    search_fields = ['buyer_key', 'guest_email', 'coupon__code']
    readonly_fields = ['created_at', 'updated_at', 'redeemed_at', 'released_at']


@admin.register(SellerBonusCampaign)
class SellerBonusCampaignAdmin(admin.ModelAdmin):
    list_display = [
        'is_active',
        'bonus_amount',
        'claimed_sales_count',
        'max_sales',
        'remaining_sales',
        'updated_at',
    ]
    readonly_fields = ['claimed_sales_count', 'updated_at']

    def has_add_permission(self, request):
        return not SellerBonusCampaign.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        obj = SellerBonusCampaign.load()
        return redirect(reverse('admin:users_sellerbonuscampaign_change', args=[obj.pk]))


@admin.register(AnnouncementBanner)
class AnnouncementBannerAdmin(admin.ModelAdmin):
    list_display = ['is_active', 'updated_at', 'banner_preview']
    readonly_fields = ['updated_at']
    fields = ['is_active', 'banner_text', 'updated_at']

    def banner_preview(self, obj):
        return (obj.banner_text or '').strip()[:80]

    def has_add_permission(self, request):
        return not AnnouncementBanner.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        obj = AnnouncementBanner.load()
        return redirect(reverse('admin:users_announcementbanner_change', args=[obj.pk]))


@admin.register(SellerPayout)
class SellerPayoutAdmin(admin.ModelAdmin):
    list_display = [
        'id',
        'seller',
        'order',
        'total_paid',
        'platform_fee',
        'net_payout',
        'seller_bonus_amount',
        'total_seller_payout',
        'payout_status',
        'seller_bank_summary',
        'transferred_at',
        'created_at',
    ]
    list_filter = [
        'payout_status',
        ('seller', admin.RelatedOnlyFieldListFilter),
        'created_at',
        'transferred_at',
    ]
    search_fields = [
        'seller__username',
        'seller__email',
        'order__id',
        'order__event_name',
        'seller__account_holder_name',
        'seller__account_number',
    ]
    readonly_fields = [
        'created_at',
        'seller_bank_details_panel',
        'seller_pending_total_panel',
        'order',
        'seller',
        'total_paid',
        'platform_fee',
        'net_payout',
        'seller_bonus_amount',
        'total_seller_payout',
        # Status changes go through the mark_transferred / mark_cancelled actions only, so the
        # wallet ledger (debit / credit reversal) always stays in sync with the payout row.
        'payout_status',
        'transferred_at',
        'transferred_by',
        'transfer_method',
        'transfer_reference',
        'transfer_note',
    ]
    # order__user: Order.__str__ renders the buyer username in the 'order' column.
    list_select_related = ['seller', 'order', 'order__user']
    ordering = ['-created_at']
    actions = ['mark_transferred', 'mark_cancelled']
    fieldsets = (
        (
            'Seller payout',
            {
                'fields': (
                    'order',
                    'seller',
                    'payout_status',
                    'total_paid',
                    'platform_fee',
                    'net_payout',
                    'seller_bonus_amount',
                    'total_seller_payout',
                    'transferred_at',
                    'created_at',
                    'seller_pending_total_panel',
                ),
            },
        ),
        (
            'Seller bank details (for manual transfer)',
            {
                'fields': ('seller_bank_details_panel',),
            },
        ),
        (
            'Transfer audit',
            {
                'fields': ('transferred_by', 'transfer_method', 'transfer_reference', 'transfer_note'),
            },
        ),
    )

    def changelist_view(self, request, extra_context=None):
        extra_context = extra_context or {}
        pending_qs = SellerPayout.objects.filter(payout_status=SellerPayout.PayoutStatus.PENDING)
        all_qs = SellerPayout.objects.exclude(payout_status=SellerPayout.PayoutStatus.CANCELLED)
        owed_parts = pending_qs.aggregate(net=Sum('net_payout'), bonus=Sum('seller_bonus_amount'))
        owed = Decimal(owed_parts['net'] or 0) + Decimal(owed_parts['bonus'] or 0)
        revenue = all_qs.aggregate(s=Sum('platform_fee'))['s'] or Decimal('0')
        extra_context['ledger_total_owed'] = Decimal(owed).quantize(Decimal('0.01'))
        extra_context['ledger_platform_revenue'] = Decimal(revenue).quantize(Decimal('0.01'))
        extra_context['ledger_pending_count'] = pending_qs.count()
        response = super().changelist_view(request, extra_context=extra_context)
        try:
            if hasattr(response, 'context_data') and response.context_data is not None:
                response.context_data.update(extra_context)
            self.message_user(
                request,
                (
                    f'Ledger summary — Total owed to sellers: ₪{extra_context["ledger_total_owed"]} '
                    f'({extra_context["ledger_pending_count"]} pending) · '
                    f'Platform revenue (fees): ₪{extra_context["ledger_platform_revenue"]}'
                ),
                level=messages.INFO,
            )
        except (TypeError, ValueError, KeyError, AttributeError):
            pass
        try:
            seller_id = request.GET.get('seller__id__exact')
            if seller_id and hasattr(response, 'context_data') and response.context_data:
                pending_total = SellerPayout.total_pending_for_seller_id(int(seller_id))
                count = SellerPayout.objects.filter(
                    seller_id=int(seller_id),
                    payout_status=SellerPayout.PayoutStatus.PENDING,
                ).count()
                self.message_user(
                    request,
                    f'Pending owed to this seller: ₪{pending_total} ({count} payout(s) awaiting transfer).',
                    level=messages.INFO,
                )
        except (TypeError, ValueError, KeyError):
            pass
        return response

    @admin.action(description='Mark selected payouts as transferred')
    def mark_transferred(self, request, queryset):
        from django.core.exceptions import ValidationError

        from wallets.services import mark_seller_payout_paid

        updated = 0
        failed = 0
        for payout in queryset.select_related('seller', 'order'):
            try:
                mark_seller_payout_paid(payout, acting_user=request.user)
                updated += 1
            except ValidationError:
                failed += 1
        if updated:
            self.message_user(request, f'Marked {updated} payout(s) as transferred.', level=messages.SUCCESS)
        if failed:
            self.message_user(request, f'{failed} payout(s) could not be transferred.', level=messages.WARNING)

    @admin.action(description='Mark selected payouts as cancelled')
    def mark_cancelled(self, request, queryset):
        from django.core.exceptions import ValidationError

        from wallets.services import cancel_seller_payout

        updated = 0
        failed = 0
        for payout in queryset.select_related('seller', 'order'):
            try:
                cancel_seller_payout(
                    payout,
                    reason=f'admin cancel by user {getattr(request.user, "pk", None)}',
                    acting_user=request.user,
                )
                updated += 1
            except ValidationError:
                failed += 1
        if updated:
            self.message_user(request, f'Marked {updated} payout(s) as cancelled.', level=messages.WARNING)
        if failed:
            self.message_user(
                request,
                f'{failed} payout(s) could not be cancelled (already transferred or wallet balance insufficient).',
                level=messages.ERROR,
            )

    @admin.display(description='Payout to (seller)')
    def seller_bank_summary(self, obj):
        if not obj or not obj.seller_id:
            return '—'
        s = obj.seller
        if (s.payout_method or 'bank') == 'bit':
            phone = (s.bit_phone_number or '').strip()
            tail = f'…{phone[-4:]}' if len(phone) >= 4 else (phone or '—')
            return f'Bit / {tail}'
        bank = (s.bank_name or '').strip() or '—'
        acct = (s.account_number or '').strip()
        tail = f'…{acct[-4:]}' if len(acct) >= 4 else (acct or '—')
        return f'Bank {bank} / {tail}'

    @admin.display(description='Seller pending total')
    def seller_pending_total_panel(self, obj):
        if not obj or not obj.seller_id:
            return format_html('<span style="color:#64748b;">No seller linked</span>')
        total = SellerPayout.total_pending_for_seller(obj.seller)
        count = SellerPayout.pending_for_seller(obj.seller).count()
        return format_html(
            '<p style="margin:0;font-size:1.05rem;"><strong>Total pending owed to this seller:</strong> '
            '₪{} <span style="color:#64748b;">({} pending payout(s))</span></p>',
            total,
            count,
        )

    @admin.display(description='Seller bank details')
    def seller_bank_details_panel(self, obj):
        if not obj or not obj.seller_id:
            return format_html('<span style="color:#64748b;">No seller linked</span>')
        s = obj.seller
        is_bit = (s.payout_method or 'bank') == 'bit'
        rows = [
            ('Payout method', 'Bit' if is_bit else 'Bank transfer'),
            ('Bit phone', (s.bit_phone_number or '').strip() or '—'),
            ('Account holder', (s.account_holder_name or '').strip() or '—'),
            ('Bank', (s.bank_name or '').strip() or '—'),
            ('Branch', (s.branch_number or '').strip() or '—'),
            ('Account number', (s.account_number or '').strip() or '—'),
            ('Email', (s.email or '').strip() or '—'),
            ('Phone', (s.phone_number or '').strip() or '—'),
        ]
        # Seller-controlled values: escape them (format_html_join), never mark_safe.
        lines = format_html_join(
            '',
            '<tr><th style="text-align:right;padding:6px 12px 6px 0;color:#475569;">{}</th>'
            '<td style="padding:6px 0;font-weight:600;">{}</td></tr>',
            rows,
        )
        return format_html(
            '<table style="border-collapse:collapse;direction:rtl;">{}</table>',
            lines,
        )


# Backward-compatible admin alias
PayoutAdmin = SellerPayoutAdmin


@admin.register(Offer)
class OfferAdmin(admin.ModelAdmin):
    list_display = ['id', 'buyer', 'ticket', 'amount', 'currency', 'status', 'expires_at', 'accepted_at', 'created_at']
    list_filter = ['status', 'created_at', 'expires_at']
    list_select_related = ['buyer', 'ticket__event', 'ticket__seller']
    search_fields = ['buyer__username', 'ticket__event_name', 'ticket__seller__username']
    readonly_fields = ['created_at', 'updated_at', 'expires_at', 'accepted_at', 'checkout_expires_at']
    fieldsets = (
        ('Offer Information', {
            'fields': ('buyer', 'ticket', 'amount', 'status')
        }),
        ('Timing', {
            'fields': ('expires_at', 'accepted_at', 'checkout_expires_at')
        }),
        ('Counter Offer', {
            'fields': ('counter_offer',),
            'classes': ('collapse',)
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',)
        }),
    )


@admin.register(EventRequest)
class EventRequestAdmin(admin.ModelAdmin):
    list_display = ['id', 'user', 'event_hint', 'category', 'submitted_email', 'created_at', 'is_handled']
    list_filter = ['is_handled', 'category', 'created_at']
    search_fields = ['event_hint', 'details', 'user__username', 'submitted_email']
    readonly_fields = ['user', 'submitted_email', 'created_at']
    ordering = ['-created_at']

    def has_add_permission(self, request):
        return False


@admin.register(ContactMessage)
class ContactMessageAdmin(admin.ModelAdmin):
    list_display = ['name', 'email', 'created_at', 'is_resolved']
    list_filter = ['is_resolved', 'created_at']
    search_fields = ['name', 'email', 'order_number', 'message']
    readonly_fields = ['created_at']
    fieldsets = (
        ('Contact Information', {
            'fields': ('name', 'email', 'order_number')
        }),
        ('Message', {
            'fields': ('message',)
        }),
        ('Status', {
            'fields': ('is_resolved',)
        }),
        ('Timestamps', {
            'fields': ('created_at',),
            'classes': ('collapse',)
        }),
    )


# ── PayMe webhook capture (offline HMAC debug / replay) ───────────────────────

@admin.register(PayMeWebhookLog)
class PayMeWebhookLogAdmin(admin.ModelAdmin):
    list_display = ['id', 'created_at', 'is_valid', 'error_message_short', 'raw_body_len']
    list_filter = ['is_valid', 'created_at']
    search_fields = ['error_message', 'raw_body']
    readonly_fields = ['created_at', 'raw_body', 'headers', 'is_valid', 'error_message']
    ordering = ['-created_at']
    actions = ['replay_webhook']

    @admin.display(description='error')
    def error_message_short(self, obj):
        msg = obj.error_message or ''
        return msg if len(msg) <= 80 else msg[:77] + '…'

    @admin.display(description='body bytes')
    def raw_body_len(self, obj):
        return len(obj.raw_body or '')

    @admin.action(description='Replay Selected Webhooks')
    def replay_webhook(self, request, queryset):
        from users.payme_webhook_replay import MAX_ADMIN_REPLAY_BATCH, replay_payme_webhook_log

        total = queryset.count()
        logs = list(queryset.order_by('id')[:MAX_ADMIN_REPLAY_BATCH])
        if not logs:
            self.message_user(request, 'No webhook logs selected.', messages.WARNING)
            return
        if total > MAX_ADMIN_REPLAY_BATCH:
            self.message_user(
                request,
                f'Selected {total} logs; replaying the first {MAX_ADMIN_REPLAY_BATCH} only.',
                messages.WARNING,
            )
        for log in logs:
            try:
                result = replay_payme_webhook_log(log)
            except Exception as exc:
                _admin_log.exception('PayMeWebhookLog replay failed id=%s', log.pk)
                self.message_user(
                    request,
                    f'Log #{log.pk}: replay crashed: {exc}',
                    messages.ERROR,
                )
                continue
            status_code = result.get('status_code')
            if result.get('ok'):
                level = messages.SUCCESS
            elif status_code is None or int(status_code or 0) >= 400:
                level = messages.ERROR
            else:
                level = messages.WARNING
            self.message_user(request, result.get('summary') or f'Log #{log.pk}: no result', level)


@admin.register(PayMeWebhookIdempotency)
class PayMeWebhookIdempotencyAdmin(admin.ModelAdmin):
    list_display = ['id', 'idempotency_key', 'order', 'status', 'created_at', 'completed_at']
    list_filter = ['status', 'created_at']
    search_fields = ['idempotency_key', 'payme_sale_id']
    readonly_fields = [
        'idempotency_key',
        'order',
        'payme_sale_id',
        'status',
        'created_at',
        'completed_at',
    ]
    ordering = ['-created_at']


# ── Analytics Admin ────────────────────────────────────────────────────────────

@admin.register(AnalyticsEvent)
class AnalyticsEventAdmin(admin.ModelAdmin):
    """
    Admin for AnalyticsEvent.
    The main list gives a raw event log; the custom /dashboard/ sub-page shows
    today's traffic summary (unique visitors, top pages, funnel drop-off).
    """
    list_display = ['timestamp', 'event_type', 'path', 'session_id', 'user']
    list_filter = ['event_type', 'timestamp']
    search_fields = ['path', 'session_id']
    readonly_fields = [
        'timestamp', 'session_id', 'path', 'event_type', 'event_data', 'ip_hash', 'user',
    ]
    ordering = ['-timestamp']

    def get_urls(self):
        from django.urls import path as dj_path
        urls = super().get_urls()
        custom = [
            dj_path(
                'reset-test-data/',
                self.admin_site.admin_view(self.reset_test_data_view),
                name='analyticsevent_reset_test_data',
            ),
            dj_path(
                'dashboard/',
                self.admin_site.admin_view(self.analytics_dashboard_view),
                name='analyticsevent_dashboard',
            ),
        ]
        return custom + urls

    # Link shown at the top of the change list to jump to the dashboard
    def changelist_view(self, request, extra_context=None):
        extra_context = extra_context or {}
        extra_context['dashboard_url'] = '../dashboard/'
        return super().changelist_view(request, extra_context=extra_context)

    def analytics_dashboard_view(self, request):
        from django.db.models import Count, Q
        from django.shortcuts import render

        today_start = timezone.now().replace(hour=0, minute=0, second=0, microsecond=0)
        today_qs = AnalyticsEvent.objects.filter(timestamp__gte=today_start)

        # 1. Unique visitors today (distinct session IDs)
        unique_visitors = today_qs.values('session_id').distinct().count()

        # 2. Top event pages (/event/<id>, legacy /events/<id>) by page_view count
        top_pages = list(
            today_qs
            .filter(event_type='page_view')
            .filter(Q(path__startswith='/event/') | Q(path__startswith='/events/'))
            .values('path')
            .annotate(views=Count('id'))
            .order_by('-views')[:10]
        )

        # 3. Checkout funnel
        checkout_starts = today_qs.filter(event_type='checkout_start').count()
        checkout_completes = today_qs.filter(event_type='checkout_complete').count()
        drop_off = checkout_starts - checkout_completes

        # 4. All-time totals (quick sanity figures)
        total_events = AnalyticsEvent.objects.count()

        context = {
            **self.admin_site.each_context(request),
            'title': 'Analytics Dashboard — Today',
            'unique_visitors': unique_visitors,
            'top_pages': top_pages,
            'checkout_starts': checkout_starts,
            'checkout_completes': checkout_completes,
            'drop_off': drop_off,
            'total_events': total_events,
            'today_label': today_start.strftime('%Y-%m-%d'),
            'show_reset_test_data_button': request.user.is_superuser,
        }
        return render(request, 'admin/analytics_dashboard.html', context)

    def reset_test_data_view(self, request):
        """
        Superuser-only: same behaviour as ``manage.py reset_test_data --execute``.
        GET shows a confirmation page; POST runs the wipe and redirects to the dashboard.
        Blocked in production (RENDER / DEBUG=False).
        """
        from django.core.exceptions import ImproperlyConfigured

        from users.production_safety import refuse_destructive
        from users.reset_test_data_core import get_reset_test_data_preview, run_reset_test_data

        if not request.user.is_superuser:
            self.message_user(
                request,
                'Only Django superusers can reset test data.',
                level=messages.ERROR,
            )
            return redirect('admin:index')

        try:
            refuse_destructive('admin reset_test_data')
        except ImproperlyConfigured as exc:
            self.message_user(request, str(exc), level=messages.ERROR)
            return redirect('admin:index')

        if request.method == 'POST':
            result = run_reset_test_data()
            messages.success(
                request,
                (
                    'Test data reset completed. Deleted %(offers)d offer(s) and %(orders)d order(s); '
                    'reset %(tickets)d ticket row(s) to active; restored quantity on %(qty)d active listing(s). '
                    'Platform sales stats should now read zero.'
                )
                % {
                    'offers': result['offers_deleted'],
                    'orders': result['orders_deleted'],
                    'tickets': result['tickets_reset'],
                    'qty': result['qty_restored'],
                },
            )
            return redirect(reverse('admin:analyticsevent_dashboard'))

        preview = get_reset_test_data_preview()
        context = {
            **self.admin_site.each_context(request),
            'title': 'Confirm reset test data',
            'preview': preview,
            'opts': self.model._meta,
            'has_permission': True,
        }
        return render(request, 'admin/reset_test_data_confirm.html', context)


# ---------------------------------------------------------------------------
# Owner dashboard on the admin home page (read-only aggregates + quick links).
# ---------------------------------------------------------------------------
admin.site.site_header = 'TradeTix — ניהול'
admin.site.site_title = 'TradeTix ניהול'
admin.site.index_title = 'לוח בקרה'
admin.site.index_template = 'admin/owner_index.html'

_original_admin_index = admin.site.index


def _owner_admin_index(request, extra_context=None):
    from .admin_dashboard import build_owner_dashboard

    context = build_owner_dashboard() if request.user.is_staff else {}
    context.update(extra_context or {})
    return _original_admin_index(request, extra_context=context)


admin.site.index = _owner_admin_index
