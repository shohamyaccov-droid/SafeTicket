"""The admin 'Approve & Activate' action must never put a sold/reserved ticket back on sale."""
from decimal import Decimal

from django.contrib.admin.sites import AdminSite
from django.contrib.auth import get_user_model
from django.contrib.messages.storage.fallback import FallbackStorage
from django.test import RequestFactory, TestCase
from django.utils import timezone

from users.admin import TicketAdmin
from users.models import Artist, Event, Ticket

User = get_user_model()


class AdminApproveActionTests(TestCase):
    def setUp(self):
        self.admin_user = User.objects.create_user(
            username='approve-admin', email='approve-admin@example.com', password='pass',
            is_staff=True, is_superuser=True,
        )
        seller = User.objects.create_user(
            username='approve-seller', email='approve-seller@example.com', password='pass', role='seller',
        )
        artist = Artist.objects.create(name='Approve Artist')
        event = Event.objects.create(
            artist=artist, name='Approve Show', date=timezone.now(), venue='Arena', city='Tel Aviv', country='IL',
        )

        def make(status, qty=1):
            return Ticket.objects.create(
                seller=seller, event=event, original_price=Decimal('100'), asking_price=Decimal('100'),
                status=status, verification_status='ממתין לאישור', available_quantity=qty,
            )

        self.pending = make('pending_approval')
        self.rejected = make('rejected')
        self.sold = make('sold', qty=0)
        self.reserved = make('reserved')
        self.paid_out = make('paid_out', qty=0)
        self.model_admin = TicketAdmin(Ticket, AdminSite())

    def _run(self):
        request = RequestFactory().post('/admin/users/ticket/')
        request.user = self.admin_user
        request.session = {}
        request._messages = FallbackStorage(request)
        self.model_admin.approve_and_activate_selected(request, Ticket.objects.all())
        return [str(m) for m in request._messages]

    def test_only_pending_listings_are_activated(self):
        msgs = self._run()
        for t in (self.pending,):
            t.refresh_from_db()
            self.assertEqual(t.status, 'active')
            self.assertEqual(t.verification_status, 'מאומת')
        for t, expected in ((self.rejected, 'rejected'), (self.sold, 'sold'), (self.reserved, 'reserved'), (self.paid_out, 'paid_out')):
            t.refresh_from_db()
            self.assertEqual(t.status, expected)
        self.assertTrue(any('4' in m and 'Skipped' in m for m in msgs), msgs)
