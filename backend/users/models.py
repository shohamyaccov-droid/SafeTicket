from decimal import Decimal

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone

from users.secure_ticket_storage import ticket_pdf_upload_to, ticket_receipt_upload_to


class User(AbstractUser):
    PAYOUT_METHOD_CHOICES = [
        ('bank', 'Bank transfer'),
        ('bit', 'Bit'),
    ]

    """
    Custom User model with roles (Buyer/Seller) and additional fields
    """
    ROLE_CHOICES = [
        ('buyer', 'Buyer'),
        ('seller', 'Seller'),
    ]
    
    role = models.CharField(max_length=10, choices=ROLE_CHOICES, default='buyer')
    phone_number = models.CharField(max_length=20, blank=True, null=True)
    payout_details = models.TextField(
        blank=True,
        default='',
        help_text='Legacy JSON blob from seller onboarding (see structured bank fields below)',
    )
    account_holder_name = models.CharField(
        max_length=200,
        blank=True,
        default='',
        help_text='Legal name on the seller bank account (for manual payouts)',
    )
    bank_name = models.CharField(
        max_length=120,
        blank=True,
        default='',
        help_text='Bank name or Israeli bank code',
    )
    branch_number = models.CharField(
        max_length=20,
        blank=True,
        default='',
        help_text='Bank branch number',
    )
    account_number = models.CharField(
        max_length=30,
        blank=True,
        default='',
        help_text='Bank account number for seller payouts',
    )
    payout_method = models.CharField(
        max_length=10,
        choices=PAYOUT_METHOD_CHOICES,
        default='bank',
        help_text='Preferred manual payout destination (bank or Bit).',
    )
    bit_phone_number = models.CharField(
        max_length=20,
        blank=True,
        null=True,
        help_text='Bit payout phone number when payout_method=bit.',
    )
    accepted_escrow_terms = models.BooleanField(default=False)
    escrow_terms_accepted_at = models.DateTimeField(null=True, blank=True)
    agreed_to_marketing = models.BooleanField(
        default=False,
        help_text='Explicit opt-in to marketing email/WhatsApp (Israeli spam law). Never default True.',
    )
    marketing_opt_in_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text='When the user first explicitly opted in to marketing (legal audit trail).',
    )
    marketing_opt_in_ip = models.GenericIPAddressField(
        null=True,
        blank=True,
        help_text='Client IP at first marketing opt-in (legal audit trail).',
    )
    profile_image = models.ImageField(upload_to='profile_images/', blank=True, null=True)
    is_verified_seller = models.BooleanField(default=False, help_text="Verified seller badge (for trust indicators)")
    is_email_verified = models.BooleanField(
        default=False,
        help_text='True only after the user proves they own this email. Existing rows are not rewritten.',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    @property
    def has_payout_details(self) -> bool:
        """True when bank or Bit payout can be executed; listing does not require this."""
        method = (self.payout_method or 'bank').strip() or 'bank'
        if method == 'bit':
            return bool((self.bit_phone_number or '').strip())
        return bool(
            (self.account_holder_name or '').strip()
            and (self.bank_name or '').strip()
            and (self.account_number or '').strip()
        )

    def __str__(self):
        return f"{self.username} ({self.get_role_display()})"
    
    class Meta:
        db_table = 'users'
        constraints = [
            models.UniqueConstraint(
                Lower('email'),
                condition=models.Q(email__gt=''),
                name='users_user_email_ci_uniq',
            ),
        ]


class Artist(models.Model):
    """
    Artist model for grouping events by artist/performer
    """
    CATEGORY_CHOICES = [
        ('music', 'Music'),
        ('standup', 'Standup'),
        ('sports', 'Sports'),
        ('theater', 'Theater'),
    ]

    name = models.CharField(max_length=255, help_text="Artist name")
    image = models.ImageField(upload_to='artists/images/', blank=True, null=True, help_text="Artist image/photo")
    description = models.TextField(blank=True, null=True, help_text="Artist description")
    genre = models.CharField(max_length=100, blank=True, null=True, help_text="Genre (e.g., Pop, Rock, Sports)")
    category = models.CharField(
        max_length=20,
        choices=CATEGORY_CHOICES,
        default='music',
        help_text='Homepage category for marketplace discovery rows',
    )
    is_international = models.BooleanField(
        default=False,
        help_text='Hide from local-market homepage discovery when enabled',
    )
    ordering_priority = models.IntegerField(
        default=0,
        db_index=True,
        help_text='Homepage sort: higher numbers appear first.',
    )
    cover_image = models.ImageField(upload_to='artist_covers/', blank=True, null=True, help_text="Artist cover/banner image")
    youtube_link = models.URLField(blank=True, null=True, help_text="YouTube channel or video link")
    spotify_link = models.URLField(blank=True, null=True, help_text="Spotify artist page link")
    slug = models.SlugField(
        max_length=220,
        unique=True,
        blank=True,
        null=True,
        db_index=True,
        allow_unicode=True,
        help_text='URL-friendly unique slug for artist SEO pages (auto-generated).',
    )
    bottom_seo_text = models.TextField(
        blank=True,
        null=True,
        help_text='Long-form SEO copy rendered at the bottom of the public artist hub page.',
    )

    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        creating = self.pk is None
        if not (self.slug or '').strip():
            from users.seo import build_artist_slug_base, ensure_unique_artist_slug

            self.slug = ensure_unique_artist_slug(self, build_artist_slug_base(self))
        super().save(*args, **kwargs)
        if creating and self.pk:
            from users.seo import build_artist_slug_base, ensure_unique_artist_slug

            desired = ensure_unique_artist_slug(self, build_artist_slug_base(self))
            if desired != self.slug:
                Artist.objects.filter(pk=self.pk).update(slug=desired)
                self.slug = desired

    def __str__(self):
        return self.name
    
    class Meta:
        ordering = ['-ordering_priority', 'name']
        indexes = [
            models.Index(fields=['name']),
            models.Index(fields=['-ordering_priority', 'name']),
        ]


class Venue(models.Model):
    """Structured venue record for seating maps and relational sections."""

    name = models.CharField(max_length=255)
    city = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f'{self.name}, {self.city}'

    class Meta:
        ordering = ['name', 'city']
        constraints = [
            models.UniqueConstraint(fields=['name', 'city'], name='users_venue_unique_name_city'),
        ]


class VenueSection(models.Model):
    """A seating / gate / block label belonging to one Venue."""

    venue = models.ForeignKey(
        Venue,
        on_delete=models.CASCADE,
        related_name='sections',
    )
    name = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f'{self.name} ({self.venue})'

    class Meta:
        ordering = ['venue', 'name']
        constraints = [
            models.UniqueConstraint(fields=['venue', 'name'], name='users_venuesection_unique_venue_name'),
        ]


def _ticket_pdf_storage():
    """
    Ticket PDFs must upload as resource_type=raw on Cloudinary (authenticated delivery).
    Images (Artist/Event/User) use STORAGES['default'] → MediaCloudinaryStorage.
    Local/dev uses STORAGES['ticket_pdfs'] → FileSystemStorage (see settings.STORAGES).
    """
    from django.core.files.storage import storages

    return storages['ticket_pdfs']


def _ticket_receipt_storage():
    """Receipt files use the same authenticated raw storage backend as ticket PDFs."""
    from django.core.files.storage import storages

    return storages['ticket_receipts']


class Event(models.Model):
    """
    Centralized Event model for grouping tickets
    """
    VENUE_CHOICES = [
        ('היכל מנורה מבטחים', 'היכל מנורה מבטחים'),
        ('אצטדיון בלומפילד', 'אצטדיון בלומפילד'),
        ('אצטדיון בלומפילד (הופעות)', 'אצטדיון בלומפילד (הופעות)'),
        ('פיס ארנה ירושלים', 'פיס ארנה ירושלים'),
        ('סמי עופר', 'סמי עופר'),
        ('בארבי תל אביב', 'בארבי תל אביב'),
        ('ישראל', 'ישראל'),
    ]
    
    artist = models.ForeignKey(
        'Artist',
        on_delete=models.PROTECT,
        related_name='events',
        null=True,
        blank=True,
        help_text="The artist/performer for this event"
    )
    name = models.CharField(max_length=255, help_text="Event name")
    date = models.DateTimeField(help_text="Event date and time")
    venue = models.CharField(
        max_length=255,
        choices=VENUE_CHOICES,
        default='היכל מנורה מבטחים',
        help_text="Venue name"
    )
    venue_place = models.ForeignKey(
        'Venue',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='events',
        help_text='Optional structured venue (seating sections); leave empty for legacy/text-only events.',
    )
    city = models.CharField(max_length=100, help_text="City where event takes place")
    image = models.ImageField(upload_to='events/images/', blank=True, null=True, help_text="Event image/photo")
    view_count = models.IntegerField(default=0, help_text="Number of times this event page has been viewed (for popularity tracking)")
    
    # Event categorization and status
    CATEGORY_CHOICES = [
        ('concert', 'הופעות'),
        ('sport', 'ספורט'),
        ('football', 'כדורגל'),
        ('basketball', 'כדורסל'),
        ('theater', 'תיאטרון'),
        ('festival', 'פסטיבלים'),
        ('standup', 'סטנדאפ'),
    ]
    # Legacy listings used category='sport'; new matches use football/basketball.
    SPORT_CATEGORY_VALUES = ('sport', 'football', 'basketball')
    category = models.CharField(
        max_length=50,
        choices=CATEGORY_CHOICES,
        default='concert',
        help_text="Event category (concert, football, basketball, sport, …)"
    )
    
    STATUS_CHOICES = [
        ('פעיל', 'פעיל'),
        ('בוטל', 'בוטל'),
        ('נדחה', 'נדחה'),
        ('סולד אאוט', 'סולד אאוט'),
    ]
    status = models.CharField(
        max_length=50,
        choices=STATUS_CHOICES,
        default='פעיל',
        help_text="Event status"
    )
    
    # Event timing details
    doors_open = models.TimeField(blank=True, null=True, help_text="Time when doors open")
    
    # Age restrictions
    AGE_RESTRICTION_CHOICES = [
        ('ללא הגבלה', 'ללא הגבלה'),
        ('18+', '18+'),
        ('21+', '21+'),
    ]
    age_restriction = models.CharField(
        max_length=50,
        choices=AGE_RESTRICTION_CHOICES,
        default='ללא הגבלה',
        help_text="Age restriction for the event"
    )
    
    # Sports-specific fields
    home_team = models.CharField(max_length=255, blank=True, null=True, help_text="Home team name (for sports events)")
    away_team = models.CharField(max_length=255, blank=True, null=True, help_text="Away team name (for sports events)")
    tournament = models.CharField(max_length=255, blank=True, null=True, help_text="Tournament/League name (e.g., Champions League, Premier League)")
    
    # Geo / regulatory jurisdiction — stored as ISO 3166-1 alpha-2; admin shows full names.
    COUNTRY_CHOICES = [
        ('IL', 'Israel'),
        ('US', 'United States'),
        ('GB', 'United Kingdom'),
        ('ES', 'Spain'),
        ('FR', 'France'),
        ('DE', 'Germany'),
        ('IT', 'Italy'),
        ('GR', 'Greece'),
        ('CY', 'Cyprus'),
        ('AE', 'United Arab Emirates'),
    ]
    country = models.CharField(
        max_length=2,
        choices=COUNTRY_CHOICES,
        default='IL',
        help_text='Event location country (anti-scalping rules use this field, not city).',
    )
    ends_at = models.DateTimeField(
        blank=True,
        null=True,
        help_text='When the show ends (optional). Escrow payout uses ends_at + 36h when set; else date + 36h.',
    )

    high_demand = models.BooleanField(
        default=False,
        help_text='Show high-demand urgency badge on discovery (e.g. official launch headliners).',
    )
    ordering_priority = models.IntegerField(
        default=0,
        db_index=True,
        help_text='Homepage sort: higher numbers appear first.',
    )

    slug = models.SlugField(
        max_length=220,
        unique=True,
        blank=True,
        null=True,
        db_index=True,
        allow_unicode=True,
        help_text='ASCII URL slug: artist English slug + event date (e.g. itay-levi-2026-08-29).',
    )
    legacy_slug = models.SlugField(
        max_length=220,
        unique=True,
        blank=True,
        null=True,
        db_index=True,
        allow_unicode=True,
        help_text='Previous Hebrew/unicode slug kept so old /event/… links still resolve.',
    )

    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def venue_display_name(self):
        """Buyer-facing venue: prefer linked Venue.name (full hall) over the choice field (e.g. ישראל)."""
        vp = getattr(self, 'venue_place', None)
        if vp is not None:
            name = (vp.name or '').strip()
            if name:
                return name
        raw = (self.venue or '').strip()
        if raw in ('אחר', 'ישראל', ''):
            return 'ישראל'
        return raw

    def save(self, *args, **kwargs):
        # ASCII artist-date slug; preserve the previous public slug on legacy_slug.
        update_fields = kwargs.get('update_fields')
        slug_fields = {'slug', 'legacy_slug', 'artist', 'date', 'name'}
        skip_slug = update_fields is not None and slug_fields.isdisjoint(update_fields)
        creating = self.pk is None
        if not skip_slug:
            from users.seo import apply_event_ascii_slug

            apply_event_ascii_slug(self)
            if update_fields is not None:
                kwargs['update_fields'] = list(dict.fromkeys([*update_fields, 'slug', 'legacy_slug']))
        super().save(*args, **kwargs)
        if creating and self.pk:
            from users.seo import apply_event_ascii_slug

            previous = self.slug
            apply_event_ascii_slug(self)
            if self.slug != previous or getattr(self, 'legacy_slug', None):
                Event.objects.filter(pk=self.pk).update(slug=self.slug, legacy_slug=self.legacy_slug)

    def __str__(self):
        # For sports events with teams, show team matchup
        if self.category in self.SPORT_CATEGORY_VALUES:
            if self.home_team and self.away_team:
                tournament_str = f" - {self.tournament}" if self.tournament else ""
                return f"{self.home_team} vs {self.away_team}{tournament_str}"
        # Standard format for all other events
        return f"{self.name} - {self.venue}, {self.city}"
    
    class Meta:
        ordering = ['-ordering_priority', '-date', 'name']
        indexes = [
            models.Index(fields=['-date', 'name']),
            models.Index(fields=['city']),
            models.Index(fields=['-ordering_priority', '-date']),
            models.Index(fields=['status', 'date'], name='evt_status_date'),
            models.Index(fields=['category', 'date'], name='evt_category_date'),
        ]


class Ticket(models.Model):
    """
    Ticket listing model for sellers to list their tickets
    """
    STATUS_CHOICES = [
        ('pending_approval', 'Pending Approval'),
        ('active', 'Active'),
        ('reserved', 'Reserved'),
        # Permanent marketplace lock (demo/QA inventory) — distinct from cart "reserved".
        ('taken', 'Taken'),
        ('sold', 'Sold'),
        ('pending_payout', 'Pending Payout'),
        ('paid_out', 'Paid Out'),
        ('rejected', 'Rejected'),
    ]
    
    seller = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='tickets'
    )
    
    # Link to Event model
    event = models.ForeignKey(
        'Event',
        on_delete=models.PROTECT,
        related_name='tickets',
        null=True,
        blank=True,
        help_text="The event this ticket is for"
    )
    
    # Legacy fields - kept for backward compatibility during migration
    event_name = models.CharField(max_length=255, blank=True, null=True, help_text="Legacy field - use event.name instead")
    event_date = models.DateTimeField(blank=True, null=True, help_text="Legacy field - use event.date instead")
    venue = models.CharField(max_length=255, blank=True, null=True, help_text="Legacy field - use event.venue instead")
    seat_row = models.CharField(max_length=100, blank=True, null=True, help_text="Optional seat/row information (legacy field)")
    
    # Detailed seating information — section_legacy holds migrated/free-text history; prefer venue_section / custom_section_text.
    section_legacy = models.CharField(
        max_length=100,
        blank=True,
        null=True,
        help_text='Legacy section label (e.g. Gate 11); kept for migrated rows and display fallback.',
    )
    venue_section = models.ForeignKey(
        'VenueSection',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='tickets',
        help_text='Structured section when the event venue defines sections',
    )
    custom_section_text = models.CharField(
        max_length=100,
        blank=True,
        null=True,
        help_text='User-entered section when no structured sections exist',
    )
    row = models.CharField(max_length=50, blank=True, null=True, help_text="Row number (e.g., Row 12)")
    seat_numbers = models.CharField(max_length=200, blank=True, null=True, help_text="Seat numbers (e.g., 12-15). Not shown to buyers before purchase.")
    
    # Individual seat data for each ticket
    row_number = models.CharField(max_length=50, blank=True, null=True, help_text="Specific row number for this individual ticket")
    seat_number = models.CharField(max_length=50, blank=True, null=True, help_text="Specific seat number for this individual ticket")
    
    # Listing grouping - tickets created together share the same listing_group_id
    listing_group_id = models.CharField(max_length=100, blank=True, null=True, help_text="UUID to group tickets from the same listing session")
    
    # Pricing - Israeli Consumer Protection Law: resale price must equal face value
    original_price = models.DecimalField(max_digits=10, decimal_places=2, help_text="Face value of the ticket (final price)")
    asking_price = models.DecimalField(max_digits=10, decimal_places=2, help_text="Price (always equals original_price per Israeli law)")
    
    def get_section_display(self):
        """Buyer-facing section label (structured name, custom text, or legacy)."""
        vid = getattr(self, 'venue_section_id', None)
        if vid:
            vs = getattr(self, 'venue_section', None)
            if vs is not None:
                return (vs.name or '').strip()
            try:
                vs = VenueSection.objects.filter(pk=vid).values_list('name', flat=True).first()
                return (vs or '').strip()
            except Exception:
                pass
        txt = (self.custom_section_text or '').strip()
        if txt:
            return txt
        return (self.section_legacy or '').strip()

    def save(self, *args, **kwargs):
        # Quantize per listing currency (ILS: whole units; global: 0.01).
        from decimal import Decimal
        from .currency import quantize_money_decimal, iso4217_for_country
        country = 'IL'
        if self.event_id:
            try:
                ev = getattr(self, 'event', None)
                if ev is not None and getattr(ev, 'pk', None) == self.event_id:
                    country = (getattr(ev, 'country', None) or 'IL').strip().upper()
                else:
                    country = (
                        Event.objects.filter(pk=self.event_id).values_list('country', flat=True).first() or 'IL'
                    )
                    country = (country or 'IL').upper()
            except Exception:
                country = 'IL'
        cur = iso4217_for_country(country)
        if self.original_price is not None:
            if isinstance(self.original_price, (int, float, str, Decimal)):
                self.original_price = quantize_money_decimal(self.original_price, cur)
        if self.asking_price is not None:
            if isinstance(self.asking_price, (int, float, str, Decimal)):
                self.asking_price = quantize_money_decimal(self.asking_price, cur)
        # Jurisdiction from linked Event.venue country only (not artist).
        country = 'IL'
        if self.event_id:
            try:
                ev = getattr(self, 'event', None)
                if ev is not None and getattr(ev, 'pk', None) == self.event_id and getattr(ev, 'country', None):
                    country = (ev.country or 'IL').upper()
                else:
                    country = (
                        Event.objects.filter(pk=self.event_id).values_list('country', flat=True).first() or 'IL'
                    )
                    country = (country or 'IL').upper()
            except Exception:
                country = 'IL'
        if self.venue_section_id:
            vs = getattr(self, 'venue_section', None)
            if vs is None:
                vs = VenueSection.objects.filter(pk=self.venue_section_id).first()
            if vs is not None:
                self.section_legacy = (vs.name or '')[:100]
        elif (self.custom_section_text or '').strip():
            self.section_legacy = (self.custom_section_text or '')[:100]
        if self.asking_price is None and self.original_price is not None:
            self.asking_price = self.original_price
        # IL anti-scalping: never persist asking above face (serializer should already enforce).
        # Only clamp DOWN when asking exceeds face — never invent a different sell price
        # when face and ask were intentionally equal (single-price Sell flow).
        elif country == 'IL' and self.original_price is not None and self.asking_price is not None:
            if self.asking_price > self.original_price:
                self.asking_price = self.original_price
        super().save(*args, **kwargs)
    
    # PDF file (raw storage on Cloudinary — see _ticket_pdf_storage / settings.STORAGES)
    pdf_file = models.FileField(
        upload_to=ticket_pdf_upload_to,
        storage=_ticket_pdf_storage,
        help_text="Upload the PDF ticket file (can contain multiple tickets)",
    )
    
    receipt_file = models.FileField(
        upload_to=ticket_receipt_upload_to,
        storage=_ticket_receipt_storage,
        blank=True,
        null=True,
        help_text='Optional proof of purchase / receipt file',
    )
    
    # Seating information
    is_together = models.BooleanField(default=True, help_text="Are the seats together (next to each other)?")
    available_quantity = models.IntegerField(default=1, help_text="Number of tickets available for sale (1-10)")
    
    # Delivery method
    DELIVERY_CHOICES = [
        ('instant', 'Instant Download'),
        ('mobile', 'Mobile Transfer'),
        ('physical', 'Physical'),
    ]
    delivery_method = models.CharField(
        max_length=20,
        choices=DELIVERY_CHOICES,
        default='instant',
        help_text="How the ticket will be delivered to buyer"
    )
    
    # Ticket type and verification
    TICKET_TYPE_CHOICES = [
        ('כרטיס אלקטרוני / PDF', 'כרטיס אלקטרוני / PDF'),
        ('כרטיס אלקטרוני (PDF או תמונה)', 'כרטיס אלקטרוני (PDF או תמונה)'),
        ('העברה באפליקציה', 'העברה באפליקציה'),
        ('כרטיס נייר פיזי', 'כרטיס נייר פיזי'),
    ]
    ticket_type = models.CharField(
        max_length=50,
        choices=TICKET_TYPE_CHOICES,
        default='כרטיס אלקטרוני (PDF או תמונה)',
        help_text="Type of ticket"
    )
    
    VERIFICATION_STATUS_CHOICES = [
        ('ממתין לאישור', 'ממתין לאישור'),
        ('מאומת', 'מאומת'),
        ('נדחה', 'נדחה'),
    ]
    verification_status = models.CharField(
        max_length=50,
        choices=VERIFICATION_STATUS_CHOICES,
        default='ממתין לאישור',
        help_text="Ticket verification status (admin approval required)"
    )
    
    # View quality and split options
    is_obstructed_view = models.BooleanField(
        default=False,
        help_text="Does this ticket have an obstructed view? (Important for buyer trust)"
    )
    
    SPLIT_TYPE_CHOICES = [
        ('כל כמות', 'כל כמות'),
        ('זוגות בלבד', 'זוגות בלבד'),
        ('מכור הכל יחד', 'מכור הכל יחד'),
    ]
    split_type = models.CharField(
        max_length=50,
        choices=SPLIT_TYPE_CHOICES,
        default='כל כמות',
        help_text="How tickets can be split/sold"
    )
    
    # Seller bonus campaign eligibility — set True for tickets created via the /sell funnel
    # during an active ad campaign. Checked at payout time to decide whether to award the bonus.
    eligible_for_bonus = models.BooleanField(
        default=False,
        help_text='Whether this ticket qualifies for the seller bonus when sold.',
    )
    allow_negotiation = models.BooleanField(
        default=True,
        help_text='When True, buyers may submit price offers on this listing.',
    )

    # Status
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending_approval')
    
    # Reservation fields
    reserved_at = models.DateTimeField(null=True, blank=True, help_text="Timestamp when ticket was reserved")
    locked_until = models.DateTimeField(
        null=True,
        blank=True,
        db_index=True,
        help_text='When the temporary cart/PayMe hold expires. Stage 1 (Buy Now) is 2 minutes; stage 2 (order created) is 10 minutes.',
    )
    reserved_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reserved_tickets',
        help_text="User who reserved this ticket (null for guest reservations)"
    )
    reservation_email = models.EmailField(null=True, blank=True, help_text="Email of guest who reserved (if not logged in)")
    
    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    def __str__(self):
        try:
            ev = getattr(self, 'event', None)
            event_name = ev.name if ev else (self.event_name or 'Unknown Event')
            seller = getattr(self, 'seller', None)
            if seller is None:
                seller_name = '?'
            elif hasattr(seller, 'get_username'):
                seller_name = seller.get_username() or str(seller.pk)
            else:
                seller_name = str(getattr(seller, 'username', '')) or str(seller.pk)
            return f'{event_name} - {seller_name} (₪{self.asking_price})'
        except Exception:
            return f'Ticket #{getattr(self, "pk", "") or "—"}'
    
    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['status', '-created_at']),
            models.Index(fields=['seller', 'status']),
            models.Index(fields=['listing_group_id', 'status'], name='tkt_group_status'),
            models.Index(fields=['event', 'status', 'available_quantity'], name='tkt_event_status_qty'),
        ]


class Order(models.Model):
    """
    Order model supporting both registered users and guest checkout
    """
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('pending_payment', 'Pending payment'),
        ('paid', 'Paid'),
        ('completed', 'Completed'),
        ('cancelled', 'Cancelled'),
        # PayMe confirmed a payment AFTER the reservation expired and the tickets are gone.
        # Money is held; staff must refund manually (no automatic refund is issued).
        ('needs_refund', 'Needs refund'),
        # PayMe refund / chargeback notification received for a paid order.
        ('refunded', 'Refunded'),
    ]
    
    # Optional user field for registered users
    user = models.ForeignKey(
        User, 
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True,
        related_name='orders'
    )
    
    # Link to ticket
    ticket = models.ForeignKey(
        Ticket,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='orders'
    )
    
    # Guest checkout fields
    guest_email = models.EmailField(blank=True, null=True)
    guest_phone = models.CharField(max_length=20, blank=True, null=True)
    guest_first_name = models.CharField(max_length=100, blank=True, null=True)
    guest_last_name = models.CharField(max_length=100, blank=True, null=True)
    agreed_to_marketing = models.BooleanField(
        default=False,
        help_text='Checkout marketing opt-in captured for this order (guest or registered).',
    )
    
    # Order details
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    total_amount = models.DecimalField(max_digits=10, decimal_places=2)
    currency = models.CharField(
        max_length=3,
        default='ILS',
        help_text='ISO 4217; matches Event.country at listing time',
    )
    quantity = models.IntegerField(default=1, help_text="Number of tickets purchased in this order")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    # Event name (can be derived from ticket, but kept for guest orders)
    event_name = models.CharField(max_length=255, blank=True)
    
    # Multi-ticket support: list of ticket IDs for download (when quantity > 1)
    ticket_ids = models.JSONField(default=list, blank=True, help_text='List of ticket IDs in this order')

    # Price integrity (negotiated vs list; buyer total; seller net)
    related_offer = models.ForeignKey(
        'Offer',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='orders',
        help_text='Accepted offer this order fulfilled, if any',
    )
    final_negotiated_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        help_text='Seller bundle price: offer amount if negotiated, else asking × quantity',
    )
    buyer_service_fee = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0,
        help_text='Buyer-side service fee added on top of final_negotiated_price (base 15%, or 10% with affiliate coupon)',
    )
    seller_service_fee = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0,
        help_text='0% seller-side platform fee — sellers keep 100% of their asking price',
    )
    total_paid_by_buyer = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        help_text='Total charged to buyer (mirrors total_amount when set)',
    )
    net_seller_revenue = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        help_text='Amount seller receives after seller_service_fee (currently 0%) on final_negotiated_price',
    )

    # Escrow / seller payout (funds held until after event + 36h)
    PAYOUT_STATUS_CHOICES = [
        ('locked', 'Locked'),
        ('eligible', 'Eligible'),
        ('paid', 'Paid'),
    ]
    payout_status = models.CharField(
        max_length=20,
        choices=PAYOUT_STATUS_CHOICES,
        default='locked',
        help_text='Escrow lifecycle: locked -> eligible (after event+36h) -> paid',
    )
    payout_eligible_date = models.DateTimeField(
        null=True,
        blank=True,
        help_text='When seller payout becomes eligible (36 hours after event)',
    )

    # Single-row multi-qty: inventory held on the ticket row until payment confirms or order expires
    held_ticket = models.ForeignKey(
        'Ticket',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='pending_payment_holds',
        help_text='Ticket row with decremented available_quantity while order is pending_payment',
    )
    held_quantity = models.PositiveIntegerField(
        default=0,
        help_text='Quantity subtracted from held_ticket.available_quantity for this pending order',
    )
    pending_offer = models.ForeignKey(
        'Offer',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='pending_orders',
        help_text='Negotiated offer associated with this checkout before payment confirms',
    )
    # One-time secret returned with the pending order so the client can call confirm-payment
    # without a global webhook secret (cleared when the order becomes paid).
    payment_confirm_token = models.CharField(max_length=64, blank=True, null=True)

    payme_transaction_id = models.CharField(
        max_length=120,
        blank=True,
        null=True,
        help_text='Payme gateway transaction / sale id',
    )
    payme_status = models.CharField(
        max_length=64,
        blank=True,
        null=True,
        help_text='Last known Payme payment status (webhook / API)',
    )
    payme_previous_sale_ids = models.JSONField(
        null=True,
        blank=True,
        default=None,
        help_text='Earlier PayMe sale ids of THIS order (re-init creates a new sale). Exact-match binding only.',
    )
    payment_deadline = models.DateTimeField(
        null=True,
        blank=True,
        db_index=True,
        help_text='Server-authoritative end of the payment window; set once at checkout, never extended.',
    )
    dispute_open = models.BooleanField(
        default=False,
        db_index=True,
        help_text='Open buyer/seller dispute: seller payout release is blocked until staff clears this.',
    )
    needs_refund_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text='When a late successful payment was recorded without available tickets.',
    )
    needs_refund_reason = models.CharField(
        max_length=255,
        blank=True,
        default='',
        help_text='Why a refund is needed (includes PayMe sale id and amount).',
    )

    # Affiliate coupon applied at checkout (redemption row owns uniqueness).
    coupon = models.ForeignKey(
        'Coupon',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='orders',
    )
    coupon_code_snapshot = models.CharField(max_length=40, blank=True, default='')
    buyer_fee_discount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0,
        help_text='Amount of buyer fee waived by affiliate coupon (5% of base when applied)',
    )
    affiliate_commission = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0,
        help_text='Affiliate payout share of base (5% when coupon applied)',
    )
    platform_net_fee = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=0,
        help_text='Platform keep after affiliate split (15% without coupon; 5% with coupon)',
    )
    review_request_sent_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text='When the buyer post-event review email was sent. Null means not sent.',
    )
    seller_review_request_sent_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text='When the seller post-event review email was sent. Null means not sent.',
    )
    buyer_reminder_sent_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text='When the buyer event-day reminder email was sent. Null means not sent.',
    )

    def covers_ticket(self, ticket_id):
        """True if this order includes the given ticket (FK or JSON list; int/str safe)."""
        if ticket_id is None:
            return False
        if self.ticket_id is not None:
            try:
                if int(self.ticket_id) == int(ticket_id):
                    return True
            except (TypeError, ValueError):
                if str(self.ticket_id) == str(ticket_id):
                    return True
        for x in (self.ticket_ids or []):
            try:
                if int(x) == int(ticket_id):
                    return True
            except (TypeError, ValueError):
                if str(x) == str(ticket_id):
                    return True
        return False
    
    def __str__(self):
        if self.user:
            return f"Order {self.id} - {self.user.username}"
        else:
            return f"Order {self.id} - Guest ({self.guest_email})"
    
    class Meta:
        ordering = ['-created_at']
        constraints = [
            # One PayMe sale can belong to at most one order. NULL / '' (never initialized) may repeat.
            models.UniqueConstraint(
                fields=['payme_transaction_id'],
                condition=models.Q(payme_transaction_id__isnull=False) & ~models.Q(payme_transaction_id=''),
                name='uniq_order_payme_transaction_id_nonempty',
            ),
        ]
        indexes = [
            models.Index(fields=['user', '-created_at'], name='ord_user_created'),
            models.Index(fields=['guest_email'], name='ord_guest_email'),
            models.Index(fields=['status', 'payout_status', 'payout_eligible_date'], name='ord_status_payout'),
        ]


class SellerPayout(models.Model):
    """
    Financial ledger: one row per paid order — platform fee vs seller net payout.
    """

    class PayoutStatus(models.TextChoices):
        PENDING = 'pending', 'Pending'
        TRANSFERRED = 'transferred', 'Transferred'
        CANCELLED = 'cancelled', 'Cancelled'

    PLATFORM_FEE_RATE = Decimal('0.15')

    order = models.OneToOneField(
        Order,
        on_delete=models.PROTECT,
        related_name='seller_payout',
    )
    seller = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='seller_payouts',
    )
    total_paid = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        help_text='Total amount the buyer paid via PayMe',
    )
    platform_fee = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        help_text='TradeTix platform fee (buyer Security Fee plus any seller-side fee)',
    )
    net_payout = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        help_text='Amount owed to the seller after seller-side fees',
    )
    seller_bonus_amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text='Platform-funded promotional bonus, separate from ticket-price economics.',
    )
    payout_status = models.CharField(
        max_length=20,
        choices=PayoutStatus.choices,
        default=PayoutStatus.PENDING,
        db_index=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    transferred_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text='When the net payout was transferred to the seller',
    )
    # Audit trail of the manual transfer (who / how / bank reference). Written once by
    # wallets.services.mark_seller_payout_paid; additive + nullable so it is safe on existing rows.
    transferred_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='payouts_marked_transferred',
        help_text='Staff user who marked this payout as transferred',
    )
    transfer_method = models.CharField(
        max_length=10,
        blank=True,
        default='',
        help_text='How the money was sent (bank / bit)',
    )
    transfer_reference = models.CharField(
        max_length=120,
        blank=True,
        default='',
        help_text='Bank / Bit confirmation number (אסמכתא), optional',
    )
    transfer_note = models.TextField(
        blank=True,
        default='',
        help_text='Free-text staff note about the transfer, optional',
    )

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['payout_status', '-created_at']),
            models.Index(fields=['seller', 'payout_status']),
        ]
        verbose_name = 'Seller payout'
        verbose_name_plural = 'Seller payouts'

    def __str__(self):
        return (
            f'SellerPayout #{self.pk} order={self.order_id} seller={self.seller_id} '
            f'{self.payout_status} net={self.net_payout} bonus={self.seller_bonus_amount}'
        )

    @property
    def total_seller_payout(self) -> Decimal:
        """Actual amount owed: seller ticket net plus any platform-funded bonus."""
        return (
            Decimal(self.net_payout or 0) + Decimal(self.seller_bonus_amount or 0)
        ).quantize(Decimal('0.01'))

    @classmethod
    def compute_amounts(cls, total_paid: Decimal) -> tuple[Decimal, Decimal, Decimal]:
        """Legacy fallback: return (total_paid, platform_fee, net_payout) from gross amount."""
        total = Decimal(total_paid).quantize(Decimal('0.01'))
        fee = (total * cls.PLATFORM_FEE_RATE).quantize(Decimal('0.01'))
        net = (total - fee).quantize(Decimal('0.01'))
        return total, fee, net

    @classmethod
    def total_pending_for_seller(cls, seller) -> Decimal:
        """Sum of ticket net plus promotional bonuses still owed to this seller."""
        from django.db.models import Sum

        totals = (
            cls.objects.filter(seller=seller, payout_status=cls.PayoutStatus.PENDING)
            .aggregate(net=Sum('net_payout'), bonus=Sum('seller_bonus_amount'))
        )
        return (
            Decimal(totals.get('net') or 0) + Decimal(totals.get('bonus') or 0)
        ).quantize(Decimal('0.01'))

    @classmethod
    def total_pending_for_seller_id(cls, seller_id: int) -> Decimal:
        from django.db.models import Sum

        totals = (
            cls.objects.filter(seller_id=seller_id, payout_status=cls.PayoutStatus.PENDING)
            .aggregate(net=Sum('net_payout'), bonus=Sum('seller_bonus_amount'))
        )
        return (
            Decimal(totals.get('net') or 0) + Decimal(totals.get('bonus') or 0)
        ).quantize(Decimal('0.01'))

    @classmethod
    def pending_for_seller(cls, seller):
        """All pending payout rows for a seller (for admin / reporting)."""
        return cls.objects.filter(seller=seller, payout_status=cls.PayoutStatus.PENDING)

    def save(self, *args, **kwargs):
        if self.total_paid is not None and (self.platform_fee is None or self.net_payout is None):
            _, fee, net = self.compute_amounts(self.total_paid)
            self.platform_fee = fee
            self.net_payout = net
        if self.payout_status == self.PayoutStatus.TRANSFERRED and not self.transferred_at:
            self.transferred_at = timezone.now()
        super().save(*args, **kwargs)

    def clean(self):
        if self.net_payout is not None and self.net_payout < 0:
            raise ValidationError({'net_payout': 'Net payout cannot be negative.'})
        if self.seller_bonus_amount is not None and self.seller_bonus_amount < 0:
            raise ValidationError({'seller_bonus_amount': 'Seller bonus cannot be negative.'})


class SellerBonusCampaign(models.Model):
    """Singleton counter that atomically caps the launch bonus claims."""

    is_active = models.BooleanField(default=True)
    show_on_site = models.BooleanField(
        default=True,
        help_text='Show the top marketing banner on the site (independent of remaining bonus slots).',
    )
    banner_text = models.TextField(
        blank=True,
        default='🎁 20 ₪ בונוס למוכרים!',
        help_text='Marketing banner message. Edit anytime in Admin — no code deploy needed.',
    )
    banner_coupon_code = models.CharField(
        max_length=40,
        blank=True,
        default='SAFE20',
        help_text='Optional coupon code shown in bold after the banner text (leave blank to hide).',
    )
    bonus_amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal('20.00'),
    )
    max_sales = models.PositiveIntegerField(default=100)
    claimed_sales_count = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Seller bonus campaign'
        verbose_name_plural = 'Seller bonus campaign'

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    @property
    def remaining_sales(self) -> int:
        return max(0, int(self.max_sales or 0) - int(self.claimed_sales_count or 0))

    def __str__(self):
        return (
            f'Seller bonus ₪{self.bonus_amount}: '
            f'{self.claimed_sales_count}/{self.max_sales} claimed'
        )


class AnnouncementBanner(models.Model):
    """Singleton site-wide announcement banner controlled from Django admin."""

    banner_text = models.TextField(
        blank=True,
        default='',
        help_text='Top-of-site announcement text shown when active.',
    )
    is_active = models.BooleanField(
        default=False,
        help_text='When enabled, show the announcement banner across the site.',
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Announcement banner'
        verbose_name_plural = 'Announcement banner'

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def __str__(self):
        state = 'active' if self.is_active else 'inactive'
        text = (self.banner_text or '').strip()
        return f'Announcement banner ({state}): {text[:60] or "empty"}'


# Backward-compatible alias (deprecated — use SellerPayout)
Payout = SellerPayout


class TicketAlert(models.Model):
    """
    Waitlist/Alert: notify when tickets become available for an event or any future show by an artist.
    """
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='ticket_alerts',
        null=True,
        blank=True,
        help_text='Registered user (optional — guests use email only)',
    )
    artist = models.ForeignKey(
        'Artist',
        on_delete=models.CASCADE,
        related_name='ticket_alerts',
        null=True,
        blank=True,
        help_text='Subscribe to all future shows for this artist',
    )
    event = models.ForeignKey(
        'Event',
        on_delete=models.CASCADE,
        related_name='alerts',
        null=True,
        blank=True,
        help_text='Subscribe to a specific event (anchor date for unique email constraint)',
    )
    watched_events = models.ManyToManyField(
        'Event',
        related_name='waitlist_alerts',
        blank=True,
        help_text='All event dates this waitlist registration should match',
    )
    full_name = models.CharField(
        max_length=120,
        blank=True,
        default='',
        help_text='Buyer name from waitlist signup',
    )
    email = models.EmailField(help_text="Email address to notify when tickets become available")
    phone = models.CharField(
        max_length=32,
        blank=True,
        default='',
        help_text='Optional phone for SMS / WhatsApp follow-up',
    )
    desired_quantity = models.PositiveIntegerField(
        null=True,
        blank=True,
        default=None,
        help_text='Desired ticket count. Null/0 = any quantity (ברירת מחדל).',
    )
    query = models.CharField(
        max_length=120,
        blank=True,
        default='',
        help_text='Free-text search (no artist/event): notify when a new event name/artist contains it',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    notified = models.BooleanField(default=False, help_text="Whether this alert has been sent")
    notified_at = models.DateTimeField(null=True, blank=True, help_text="When the notification was sent")

    class Meta:
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(
                fields=['event', 'email'],
                condition=models.Q(event__isnull=False),
                name='unique_ticket_alert_event_email',
            ),
            models.UniqueConstraint(
                fields=['artist', 'email'],
                condition=models.Q(artist__isnull=False, event__isnull=True),
                name='unique_ticket_alert_artist_email',
            ),
            models.UniqueConstraint(
                fields=['email', 'query'],
                condition=models.Q(artist__isnull=True, event__isnull=True) & ~models.Q(query=''),
                name='unique_ticket_alert_query_email',
            ),
        ]
        indexes = [
            models.Index(fields=['event', 'notified']),
            models.Index(fields=['artist', 'notified']),
        ]

    def clean(self):
        if not self.event_id and not self.artist_id and not (self.query or '').strip():
            raise ValidationError('TicketAlert requires event, artist or query.')
        if self.event_id and self.artist_id:
            raise ValidationError('TicketAlert cannot target both event and artist.')

    def __str__(self):
        if self.event_id:
            return f"Alert for {self.event.name} - {self.email}"
        if self.artist_id:
            return f"Alert for artist {self.artist.name} - {self.email}"
        if self.query:
            return f"Alert for query {self.query!r} - {self.email}"
        return f"Alert - {self.email}"


class Offer(models.Model):
    """
    Bid/Ask Negotiation System - Offers from buyers to sellers
    """
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('accepted', 'Accepted'),
        ('rejected', 'Rejected'),
        ('countered', 'Countered'),
        ('expired', 'Expired'),
        ('completed', 'Completed'),
    ]
    
    buyer = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='offers_sent',
        help_text="The buyer making the offer"
    )
    ticket = models.ForeignKey(
        Ticket,
        on_delete=models.PROTECT,
        related_name='offers',
        help_text="The ticket being offered on"
    )
    amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        help_text="The offer amount (bid price)"
    )
    currency = models.CharField(
        max_length=3,
        default='ILS',
        help_text='ISO 4217; locked to listing/event — no mixed-currency negotiation',
    )
    offer_round_count = models.PositiveSmallIntegerField(
        default=0,
        help_text="0=initial buyer offer, 1=seller counter, 2=buyer counter (max)"
    )
    parent_offer = models.ForeignKey(
        'self',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='counter_offers',
        help_text="The previous offer in this negotiation chain"
    )
    quantity = models.IntegerField(
        default=1,
        help_text="Number of tickets in this offer"
    )
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='pending',
        help_text="Current status of the offer"
    )
    expires_at = models.DateTimeField(
        help_text="When the offer expires (48 hours from creation)"
    )
    accepted_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When the offer was accepted"
    )
    checkout_expires_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When the checkout window expires (24 hours after acceptance)"
    )
    counter_offer = models.ForeignKey(
        'self',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='original_offer',
        help_text="If this is a counter-offer, link to the original offer"
    )
    
    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        from .currency import quantize_money_decimal
        if self.amount is not None:
            cur = getattr(self, 'currency', None) or 'ILS'
            self.amount = quantize_money_decimal(self.amount, cur)
        super().save(*args, **kwargs)
    
    def __str__(self):
        return f"Offer #{self.id}: {self.buyer.username} → {self.ticket.seller.username} - {self.amount} {self.currency} ({self.status})"
    
    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['buyer', 'status']),
            models.Index(fields=['ticket', 'status']),
            models.Index(fields=['status', 'expires_at']),
            models.Index(fields=['checkout_expires_at']),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount__gt=Decimal('0.00')),
                name='users_offer_amount_positive',
            ),
            models.CheckConstraint(
                condition=models.Q(quantity__gte=1),
                name='users_offer_quantity_positive',
            ),
            models.CheckConstraint(
                condition=models.Q(offer_round_count__lte=2),
                name='users_offer_round_max_two',
            ),
        ]

    def clean(self):
        errors = {}
        if self.amount is None or not Decimal(self.amount).is_finite() or self.amount <= 0:
            errors['amount'] = 'Offer amount must be greater than zero.'
        if self.quantity is None or self.quantity < 1:
            errors['quantity'] = 'Offer quantity must be at least one.'
        if self.offer_round_count is None or not 0 <= self.offer_round_count <= 2:
            errors['offer_round_count'] = 'Offer round must be between zero and two.'
        if self.buyer_id and self.ticket_id and self.ticket.seller_id == self.buyer_id:
            errors['buyer'] = 'A seller cannot make an offer on their own ticket.'
        if errors:
            raise ValidationError(errors)


class EventRequest(models.Model):
    """
    Seller request to add a missing event/artist to the catalog (growth / ops queue).

    Must stay defined here: users.admin, serializers, and views import EventRequest from this module.
    Migration: users.0030_eventrequest.
    """
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='event_requests',
    )
    submitted_email = models.EmailField(blank=True, help_text='Email at time of submission')
    event_hint = models.CharField(
        max_length=400,
        blank=True,
        help_text='Artist, teams, or event name',
    )
    details = models.TextField(help_text='Date, venue, category, or other context')
    category = models.CharField(max_length=50, blank=True, help_text='Sell flow category (e.g. concert, sport)')
    created_at = models.DateTimeField(auto_now_add=True)
    is_handled = models.BooleanField(default=False)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        hint = (self.event_hint or '')[:60]
        return f'Event request #{self.id} — {self.user.username}: {hint}'


class ContactMessage(models.Model):
    """
    Customer service contact messages from users
    """
    name = models.CharField(max_length=255, help_text="Contact name")
    email = models.EmailField(help_text="Contact email")
    order_number = models.CharField(max_length=100, blank=True, null=True, help_text="Optional order number reference")
    message = models.TextField(help_text="Message content")
    created_at = models.DateTimeField(auto_now_add=True)
    is_resolved = models.BooleanField(default=False, help_text="Whether this message has been resolved")
    
    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['is_resolved', '-created_at']),
            models.Index(fields=['email']),
        ]
    
    def __str__(self):
        return f"Contact from {self.name} ({self.email}) - {self.created_at.strftime('%Y-%m-%d')}"


class AnalyticsEvent(models.Model):
    """
    Lightweight funnel / traffic event store. No external dependencies.
    One row per user action; designed to stay small — purge rows older than 90 days periodically.
    """
    EVENT_TYPE_CHOICES = [
        ('page_view', 'Page View'),
        ('checkout_start', 'Checkout Start'),
        ('checkout_complete', 'Purchase Complete'),
        ('offer_submitted', 'Offer Submitted'),
        ('ticket_viewed', 'Ticket Viewed'),
    ]

    session_id = models.CharField(
        max_length=64,
        db_index=True,
        help_text='Anonymous browser session UUID (localStorage); no PII.',
    )
    path = models.CharField(max_length=500, help_text='URL path, e.g. /events/12')
    event_type = models.CharField(
        max_length=30,
        choices=EVENT_TYPE_CHOICES,
        db_index=True,
    )
    event_data = models.JSONField(
        default=dict,
        blank=True,
        help_text='Optional extra context (event_id, ticket_id, etc.).',
    )
    ip_hash = models.CharField(
        max_length=64,
        blank=True,
        help_text='First 32 chars of SHA-256(client IP) — allows unique-visitor counts without storing raw PII.',
    )
    user = models.ForeignKey(
        'User',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='analytics_events',
    )
    timestamp = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-timestamp']
        indexes = [
            models.Index(fields=['timestamp', 'event_type']),
            models.Index(fields=['session_id', 'timestamp']),
        ]

    def __str__(self):
        return f'{self.event_type} {self.path} @ {self.timestamp:%Y-%m-%d %H:%M}'


class AffiliatePartner(models.Model):
    """Affiliate / influencer partner who earns commission on referred checkouts."""

    name = models.CharField(max_length=200)
    email = models.EmailField(blank=True)
    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='affiliate_profiles',
        help_text='Optional linked TradeTix user for payout attribution',
    )
    is_active = models.BooleanField(default=True)
    commission_rate = models.DecimalField(
        max_digits=5,
        decimal_places=4,
        default=Decimal('0.0500'),
        help_text='Default affiliate share of listing base when their coupon is used (0.05 = 5%)',
    )
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class GlobalFeeSettings(models.Model):
    """
    Singleton admin-editable fee configuration.

    Percents are whole numbers (e.g. 7.0 = 7%). Checkout math converts to rates (/100).
    Coupon splits: buyer pays (base_buyer - buyer_coupon_discount); affiliate gets
    affiliate_commission (0 for platform coupons); platform keeps the remainder.
    """

    base_buyer_fee_percent = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        default=Decimal('7.00'),
        help_text='Buyer service fee with no coupon (default 7%).',
    )
    base_seller_fee_percent = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text='Seller-side fee withheld from listing base (default 0%).',
    )
    buyer_coupon_discount_percent = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        default=Decimal('5.00'),
        help_text='Fee reduction for the buyer when any coupon applies (default 5%).',
    )
    affiliate_commission_percent = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        default=Decimal('2.00'),
        help_text='Affiliate share of listing base when an affiliate coupon applies (default 2%).',
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Platform settings (fees)'
        verbose_name_plural = 'Platform settings (fees)'

    def __str__(self):
        return (
            f'Fees: buyer {self.base_buyer_fee_percent}% / '
            f'seller {self.base_seller_fee_percent}% / '
            f'coupon −{self.buyer_coupon_discount_percent}% / '
            f'affiliate {self.affiliate_commission_percent}%'
        )

    def clean(self):
        from django.core.exceptions import ValidationError

        errors = {}
        for field in (
            'base_buyer_fee_percent',
            'base_seller_fee_percent',
            'buyer_coupon_discount_percent',
            'affiliate_commission_percent',
        ):
            val = getattr(self, field)
            if val is None or val < 0:
                errors[field] = 'Must be zero or greater.'
            elif val > 100:
                errors[field] = 'Must be at most 100.'
        if not errors:
            if self.buyer_coupon_discount_percent > self.base_buyer_fee_percent:
                errors['buyer_coupon_discount_percent'] = (
                    'Coupon discount cannot exceed the base buyer fee.'
                )
            remaining = self.base_buyer_fee_percent - self.buyer_coupon_discount_percent
            if self.affiliate_commission_percent > remaining:
                errors['affiliate_commission_percent'] = (
                    'Affiliate commission plus buyer discount cannot exceed the base buyer fee.'
                )
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.pk = 1
        self.full_clean()
        super().save(*args, **kwargs)
        try:
            from users.fee_settings import clear_fee_settings_cache

            clear_fee_settings_cache()
        except Exception:
            pass

    def delete(self, *args, **kwargs):
        # Singleton: never remove the row.
        return

    @classmethod
    def load(cls) -> 'GlobalFeeSettings':
        obj, _created = cls.objects.get_or_create(pk=1)
        return obj

    def as_rates(self) -> dict[str, Decimal]:
        """Fractional rates (0.12 for 12%) for checkout math."""
        q = Decimal('0.0001')

        def pct_to_rate(p: Decimal) -> Decimal:
            return (Decimal(str(p)) / Decimal('100')).quantize(q)

        buyer = pct_to_rate(self.base_buyer_fee_percent)
        seller = pct_to_rate(self.base_seller_fee_percent)
        discount = pct_to_rate(self.buyer_coupon_discount_percent)
        affiliate = pct_to_rate(self.affiliate_commission_percent)
        return {
            'base_buyer_fee_rate': buyer,
            'base_seller_fee_rate': seller,
            'buyer_coupon_discount_rate': discount,
            'affiliate_commission_rate': affiliate,
            'affiliate_platform_net_rate': max(buyer - discount - affiliate, Decimal('0.0000')),
            'platform_coupon_platform_net_rate': max(buyer - discount, Decimal('0.0000')),
        }


class Coupon(models.Model):
    """
    Discount / promo code. Supports:
      - AFFILIATE: requires AffiliatePartner; typical split 5% buyer / 5% partner / 5% platform
      - PLATFORM: TradeTix-owned; affiliate FK null; commission forced to 0% (e.g. 5/0/10)

    Per-buyer one-time use is enforced via CouponRedemption UniqueConstraint.
    """

    TYPE_AFFILIATE = 'affiliate'
    TYPE_PLATFORM = 'platform'
    COUPON_TYPE_CHOICES = [
        (TYPE_AFFILIATE, 'Affiliate'),
        (TYPE_PLATFORM, 'Platform'),
    ]

    code = models.CharField(max_length=40, unique=True, db_index=True)
    coupon_type = models.CharField(
        max_length=20,
        choices=COUPON_TYPE_CHOICES,
        default=TYPE_AFFILIATE,
        db_index=True,
        help_text='affiliate = partner-owned; platform = TradeTix-owned (no affiliate commission)',
    )
    affiliate = models.ForeignKey(
        AffiliatePartner,
        on_delete=models.PROTECT,
        related_name='coupons',
        null=True,
        blank=True,
        help_text='Required for affiliate coupons; must be null for platform coupons',
    )
    is_active = models.BooleanField(default=True)
    discount_amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal('0.00'),
        help_text='Fixed amount deducted from checkout total; 0 keeps percentage-based coupon pricing.',
    )
    starts_at = models.DateTimeField(null=True, blank=True)
    ends_at = models.DateTimeField(null=True, blank=True)
    max_redemptions_total = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text='Global cap across all users; null = unlimited',
    )
    # Split of PLATFORM_BUYER_SERVICE_FEE_RATE when coupon applies (buyer_discount + affiliate + platform ≈ full fee).
    buyer_discount_rate = models.DecimalField(
        max_digits=5,
        decimal_places=4,
        default=Decimal('0.0500'),
        help_text='Buyer saves this rate off listing base (fee drops from 15% by this amount)',
    )
    affiliate_commission_rate = models.DecimalField(
        max_digits=5,
        decimal_places=4,
        default=Decimal('0.0500'),
        help_text='Affiliate share of base; must be 0 for platform coupons',
    )
    platform_net_rate = models.DecimalField(
        max_digits=5,
        decimal_places=4,
        default=Decimal('0.0500'),
        help_text='Platform keep of base when coupon applies (affiliate: 5%; platform coupon: typically 10%)',
    )
    redemption_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['code']
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(coupon_type='affiliate', affiliate__isnull=False)
                    | models.Q(coupon_type='platform', affiliate__isnull=True)
                ),
                name='users_coupon_type_affiliate_fk_consistency',
            ),
            models.CheckConstraint(
                condition=(
                    ~models.Q(coupon_type='platform')
                    | models.Q(affiliate_commission_rate=Decimal('0.0000'))
                ),
                name='users_coupon_platform_zero_affiliate_rate',
            ),
            models.CheckConstraint(
                condition=models.Q(discount_amount__gte=Decimal('0.00')),
                name='users_coupon_discount_amount_nonnegative',
            ),
        ]

    def __str__(self):
        return self.code

    @property
    def is_platform(self) -> bool:
        return self.coupon_type == self.TYPE_PLATFORM

    @property
    def is_affiliate(self) -> bool:
        return self.coupon_type == self.TYPE_AFFILIATE

    def normalized_code(self) -> str:
        return (self.code or '').strip().upper()

    def clean(self):
        from django.core.exceptions import ValidationError

        if self.discount_amount is not None and self.discount_amount < 0:
            raise ValidationError({'discount_amount': 'Discount amount cannot be negative.'})
        if self.discount_amount and self.coupon_type != self.TYPE_PLATFORM:
            raise ValidationError(
                {'discount_amount': 'Fixed-amount coupons must be platform coupons.'}
            )
        if self.coupon_type == self.TYPE_PLATFORM:
            if self.affiliate_id is not None:
                raise ValidationError({'affiliate': 'Platform coupons must not link an affiliate partner.'})
            rate = Decimal(str(self.affiliate_commission_rate or 0)).quantize(Decimal('0.0001'))
            if rate != Decimal('0.0000'):
                raise ValidationError(
                    {'affiliate_commission_rate': 'Platform coupons must have affiliate commission rate of 0.'}
                )
            self.affiliate = None
            self.affiliate_commission_rate = Decimal('0.0000')
        elif self.coupon_type == self.TYPE_AFFILIATE:
            if self.affiliate_id is None and self.affiliate is None:
                raise ValidationError({'affiliate': 'Affiliate coupons require an affiliate partner.'})

    def save(self, *args, **kwargs):
        # Validate first so invalid platform + non-zero affiliate rate is rejected (not silently coerced).
        if self.coupon_type == self.TYPE_PLATFORM:
            self.affiliate = None
        self.full_clean()
        super().save(*args, **kwargs)

class CouponRedemption(models.Model):
    """
    Ledger of coupon claims. UNIQUE(coupon, buyer_key) is the concurrency seatbelt:
    only one successful claim per user (or guest email) per coupon code.
    """

    STATUS_PENDING = 'pending'
    STATUS_REDEEMED = 'redeemed'
    STATUS_RELEASED = 'released'
    STATUS_CHOICES = [
        (STATUS_PENDING, 'Pending checkout'),
        (STATUS_REDEEMED, 'Redeemed'),
        (STATUS_RELEASED, 'Released'),
    ]

    coupon = models.ForeignKey(Coupon, on_delete=models.PROTECT, related_name='redemptions')
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='coupon_redemptions',
    )
    guest_email = models.EmailField(blank=True, default='')
    buyer_key = models.CharField(
        max_length=180,
        db_index=True,
        help_text='Stable identity: user:<id> or guest:<email> — uniqueness anchor',
    )
    order = models.OneToOneField(
        'Order',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='coupon_redemption',
    )
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_PENDING)
    discount_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    affiliate_commission = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    platform_net_fee = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    buyer_fee_paid = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    redeemed_at = models.DateTimeField(null=True, blank=True)
    released_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [
            # Active claim: one pending/redeemed row per coupon+buyer (released rows free the slot).
            models.UniqueConstraint(
                fields=['coupon', 'buyer_key'],
                condition=models.Q(status__in=['pending', 'redeemed']),
                name='users_couponredemption_unique_active_buyer',
            ),
        ]
        indexes = [
            models.Index(fields=['coupon', 'status']),
            models.Index(fields=['buyer_key', 'status']),
        ]

    def __str__(self):
        return f'{self.coupon_id}:{self.buyer_key}:{self.status}'


class PayMeWebhookLog(models.Model):
    """
    Immutable capture of every PayMe IPN/notify for offline HMAC debug + replay.
    Saved before any DRF/business parsing so raw_body matches the wire bytes.
    """
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    raw_body = models.TextField(help_text='Exact request.body decoded as UTF-8')
    headers = models.JSONField(default=dict, blank=True)
    is_valid = models.BooleanField(
        default=False,
        help_text='True when webhook processing completed without a rejection reason',
    )
    error_message = models.TextField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['-created_at', 'is_valid'], name='users_payme_created_3c8a1d_idx'),
        ]

    def __str__(self):
        status = 'valid' if self.is_valid else (self.error_message or 'invalid')
        return f'PayMeWebhookLog#{self.pk} {status}'


class PayMeWebhookIdempotency(models.Model):
    """
    Unique processing claim for a PayMe success notify.

    The same sale/order success payload can arrive many times (retries, lag).
    Only the first claim is allowed to fulfill inventory and credit ledgers.
    """

    STATUS_PROCESSING = 'processing'
    STATUS_COMPLETED = 'completed'
    STATUS_CHOICES = (
        (STATUS_PROCESSING, 'Processing'),
        (STATUS_COMPLETED, 'Completed'),
    )

    idempotency_key = models.CharField(max_length=191, unique=True, db_index=True)
    order = models.ForeignKey(
        Order,
        on_delete=models.PROTECT,
        related_name='payme_idempotency_rows',
    )
    payme_sale_id = models.CharField(max_length=128, blank=True, default='')
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_PROCESSING)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['order', 'status'], name='users_payme_idemp_ord_sts'),
        ]

    def __str__(self):
        return f'PayMeWebhookIdempotency {self.idempotency_key} {self.status}'


class SellerReminder(models.Model):
    """
    Tracks seller email reminders sent for tickets.
    Prevents duplicate reminders within 24 hours.
    """

    seller = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='seller_reminders',
    )
    ticket = models.ForeignKey(
        Ticket,
        on_delete=models.CASCADE,
        related_name='reminders_sent',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('seller', 'ticket')
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['seller', 'created_at'], name='users_selle_seller__0ca1f0_idx'),
            models.Index(fields=['ticket', 'created_at'], name='users_selle_ticket__4f1c2e_idx'),
        ]

    def __str__(self):
        return f'SellerReminder #{self.pk} - {self.seller.email} (ticket #{self.ticket.id})'
