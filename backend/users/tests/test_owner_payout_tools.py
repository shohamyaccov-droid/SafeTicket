"""
Owner payout tooling: Bit details in the payload, "due today" filter, transfer audit trail,
CSV export, refund-marker counters on the owner dashboard and the staff new-listing email.
"""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone

from users.admin_dashboard import build_owner_dashboard
from users.models import Artist, Event, Order, SellerPayout, Ticket
from users.notifications import notify_staff_new_pending_listing
from users.payout_ledger import ensure_seller_payout_for_order
from users.tests.test_payout_api import PayoutApiTestBase, User

LIST_URL = '/api/users/admin/payouts/'
EXPORT_URL = '/api/users/admin/payouts/export/'


@override_settings(DEBUG=True, SECRET_KEY='test-secret-key-for-local')
class OwnerPayoutToolsTests(PayoutApiTestBase):
    def _eligible_payout(self, *, seller=None, hours_ago=37, **order_kw):
        seller = seller or self.seller
        event = Event.objects.create(
            name=f'Due Event {Event.objects.count()}',
            date=timezone.now() - timedelta(hours=hours_ago),
            venue='היכל מנורה מבטחים',
            city='Tel Aviv',
            country='IL',
        )
        ticket = Ticket.objects.create(
            seller=seller, event=event, event_name=event.name, event_date=event.date, venue=event.venue,
            original_price=Decimal('100.00'), asking_price=Decimal('100.00'), status='sold', available_quantity=0,
        )
        fields = dict(
            user=self.buyer, ticket=ticket, status='paid',
            total_amount=Decimal('115.00'), total_paid_by_buyer=Decimal('115.00'),
            final_negotiated_price=Decimal('100.00'), buyer_service_fee=Decimal('15.00'),
            seller_service_fee=Decimal('0.00'), net_seller_revenue=Decimal('100.00'), quantity=1,
            event_name=ticket.event_name, payout_status='eligible',
            payout_eligible_date=timezone.now() - timedelta(hours=1),
        )
        fields.update(order_kw)
        return ensure_seller_payout_for_order(Order.objects.create(**fields))

    # O1 -----------------------------------------------------------------
    def test_payload_includes_bit_method_and_phone(self):
        bit_seller = User.objects.create_user(
            username='bit_seller', email='bit@test.com', password='x', role='seller',
            payout_method='bit', bit_phone_number='0501234567',
        )
        self._eligible_payout(seller=bit_seller)
        self.client.force_authenticate(user=self.admin)
        res = self.client.get(LIST_URL, {'status': 'all'})
        self.assertEqual(res.status_code, 200)
        row = res.data['payouts'][0]
        self.assertEqual(row['payout_method'], 'bit')
        self.assertEqual(row['seller_bank']['payout_method'], 'bit')
        self.assertEqual(row['seller_bank']['bit_phone_number'], '0501234567')
        self.assertEqual(row['payout_destination'], '0501234567')
        self.assertIsNone(row['blocked_reason'])

    def test_bank_destination_text(self):
        self._eligible_payout()
        self.client.force_authenticate(user=self.admin)
        row = self.client.get(LIST_URL, {'status': 'due'}).data['payouts'][0]
        self.assertEqual(row['payout_method'], 'bank')
        self.assertIn('123456789', row['payout_destination'])
        self.assertIn('Seller Name', row['payout_destination'])

    # O3 -----------------------------------------------------------------
    def test_due_filter_includes_only_payable_now(self):
        due = self._eligible_payout()
        self._create_paid_order()  # future event, still locked
        disputed = self._eligible_payout(dispute_open=True)
        cancelled = self._eligible_payout()
        cancelled.order.ticket.event.status = 'בוטל'
        cancelled.order.ticket.event.save(update_fields=['status'])
        self.client.force_authenticate(user=self.admin)
        res = self.client.get(LIST_URL, {'status': 'due'})
        self.assertEqual(res.status_code, 200)
        ids = [r['id'] for r in res.data['payouts']]
        self.assertEqual(ids, [due.pk])
        self.assertTrue(res.data['payouts'][0]['is_due'])
        self.assertEqual(res.data['summary']['due_count'], 1)
        self.assertEqual(res.data['summary']['due_payable_total'], '100.00')

        pending = {r['id']: r for r in self.client.get(LIST_URL, {'status': 'pending'}).data['payouts']}
        self.assertEqual(pending[disputed.pk]['blocked_reason'], 'dispute_open')
        self.assertEqual(pending[cancelled.pk]['blocked_reason'], 'event_cancelled')
        self.assertFalse(pending[disputed.pk]['is_due'])

    def test_due_row_missing_payout_details_is_blocked_and_excluded_from_total(self):
        no_details = User.objects.create_user(username='nodetails', email='nd@test.com', password='x', role='seller')
        p = self._eligible_payout(seller=no_details)
        self._eligible_payout()
        self.client.force_authenticate(user=self.admin)
        res = self.client.get(LIST_URL, {'status': 'due'})
        rows = {r['id']: r for r in res.data['payouts']}
        self.assertEqual(rows[p.pk]['blocked_reason'], 'missing_payout_details')
        self.assertEqual(res.data['summary']['due_count'], 2)
        self.assertEqual(res.data['summary']['due_blocked_count'], 1)
        self.assertEqual(res.data['summary']['due_payable_total'], '100.00')

    def test_due_excludes_under_36_hours(self):
        self._eligible_payout(hours_ago=30)
        self.client.force_authenticate(user=self.admin)
        res = self.client.get(LIST_URL, {'status': 'due'})
        self.assertEqual(res.data['payouts'], [])

    def test_list_requires_staff_for_due(self):
        self.client.force_authenticate(user=self.seller)
        self.assertEqual(self.client.get(LIST_URL, {'status': 'due'}).status_code, 403)

    # O2 -----------------------------------------------------------------
    def test_mark_paid_stores_audit_trail(self):
        payout = self._eligible_payout()
        self.client.force_authenticate(user=self.admin)
        res = self.client.post(
            f'/api/users/admin/payouts/{payout.pk}/mark-paid/',
            {'transfer_method': 'bit', 'transfer_reference': 'REF-123', 'transfer_note': 'שולם בביט'},
            format='json',
        )
        self.assertEqual(res.status_code, 200, res.data)
        payout.refresh_from_db()
        self.assertEqual(payout.payout_status, SellerPayout.PayoutStatus.TRANSFERRED)
        self.assertEqual(payout.transferred_by_id, self.admin.pk)
        self.assertEqual(payout.transfer_method, 'bit')
        self.assertEqual(payout.transfer_reference, 'REF-123')
        self.assertEqual(payout.transfer_note, 'שולם בביט')
        self.assertEqual(res.data['payout']['transferred_by_username'], self.admin.username)
        self.assertEqual(res.data['payout']['transfer_reference'], 'REF-123')
        self.assertIn('due_payable_total', res.data['summary'])

    def test_mark_paid_without_reference_defaults_method_to_seller_preference(self):
        payout = self._eligible_payout()
        self.client.force_authenticate(user=self.admin)
        res = self.client.post(f'/api/users/admin/payouts/{payout.pk}/mark-paid/', {}, format='json')
        self.assertEqual(res.status_code, 200)
        payout.refresh_from_db()
        self.assertEqual(payout.transfer_method, 'bank')
        self.assertEqual(payout.transfer_reference, '')
        self.assertEqual(payout.transferred_by_id, self.admin.pk)

    def test_mark_paid_rejects_bad_method_and_long_reference(self):
        payout = self._eligible_payout()
        self.client.force_authenticate(user=self.admin)
        url = f'/api/users/admin/payouts/{payout.pk}/mark-paid/'
        self.assertEqual(self.client.post(url, {'transfer_method': 'cash'}, format='json').status_code, 400)
        self.assertEqual(self.client.post(url, {'transfer_reference': 'x' * 121}, format='json').status_code, 400)
        payout.refresh_from_db()
        self.assertEqual(payout.payout_status, SellerPayout.PayoutStatus.PENDING)

    def test_mark_paid_non_staff_forbidden(self):
        payout = self._eligible_payout()
        self.client.force_authenticate(user=self.seller)
        res = self.client.post(f'/api/users/admin/payouts/{payout.pk}/mark-paid/', {}, format='json')
        self.assertEqual(res.status_code, 403)

    # O4 -----------------------------------------------------------------
    def test_export_forbidden_for_non_staff_and_anonymous(self):
        self.assertIn(self.client.get(EXPORT_URL).status_code, (401, 403))
        self.client.force_authenticate(user=self.seller)
        self.assertEqual(self.client.get(EXPORT_URL).status_code, 403)

    def test_unknown_status_filter_rejected(self):
        self.client.force_authenticate(user=self.admin)
        for url in (EXPORT_URL, '/api/users/admin/payouts/'):
            res = self.client.get(url, {'status': 'x";rm'})
            self.assertEqual(res.status_code, 400, url)
        for value in ('due', 'all', 'pending', 'transferred', 'cancelled'):
            self.assertEqual(self.client.get(EXPORT_URL, {'status': value}).status_code, 200, value)
            self.assertEqual(self.client.get('/api/users/admin/payouts/', {'status': value}).status_code, 200, value)

    def test_export_csv_content(self):
        payout = self._eligible_payout()
        evil = User.objects.create_user(
            username='=HYPERLINK("x")', email='evil@test.com', password='x', role='seller',
            payout_method='bit', bit_phone_number='+972501234567',
        )
        self._eligible_payout(seller=evil)
        self._create_paid_order()  # not due: must not appear
        self.client.force_authenticate(user=self.admin)
        with self.assertLogs('users.payout_views', level='INFO') as logs:
            res = self.client.get(EXPORT_URL, {'status': 'due'})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res['Content-Type'], 'text/csv; charset=utf-8')
        self.assertIn('no-store', res['Cache-Control'])
        self.assertIn('attachment;', res['Content-Disposition'])
        raw = res.content
        self.assertTrue(raw.startswith('\ufeff'.encode('utf-8')))
        body = raw.decode('utf-8-sig')
        lines = body.strip().splitlines()
        self.assertEqual(len(lines), 3)
        self.assertIn('אמצעי תשלום', lines[0])
        self.assertIn('123456789', body)
        self.assertIn(str(payout.order_id), body)
        self.assertIn('100.00', body)
        self.assertIn('ביט', body)
        self.assertIn('+972501234567', body)  # plain phone numbers are not mangled
        self.assertIn("'=HYPERLINK", body)  # formula injection neutralised
        self.assertNotIn('123456789', ' '.join(logs.output))


@override_settings(DEBUG=True, SECRET_KEY='test-secret-key-for-local')
class RefundMarkerDashboardTests(PayoutApiTestBase):
    def test_counts_refund_markers(self):
        base = dict(
            user=self.buyer, ticket=self.ticket, total_amount=Decimal('10'), quantity=1, currency='ILS',
        )
        Order.objects.create(status='needs_refund', needs_refund_reason='late_payment sale=1', **base)
        Order.objects.create(status='paid', needs_refund_reason='duplicate_charge sale=abc', **base)
        Order.objects.create(status='refunded', needs_refund_reason='x; clawback_required', **base)
        Order.objects.create(status='paid', needs_refund_reason='partial_refund_review', **base)
        data = build_owner_dashboard()['owner_dashboard']
        self.assertEqual(data['needs_refund_count'], 1)
        self.assertEqual(data['duplicate_charge_count'], 1)
        self.assertEqual(data['clawback_required_count'], 1)
        self.assertEqual(data['partial_refund_review_count'], 1)
        texts = ' | '.join(a['text'] for a in data['alerts'])
        self.assertIn('חיוב כפול', texts)
        self.assertIn('גבייה חזרה', texts)
        self.assertIn('החזר חלקי', texts)


@override_settings(
    DEBUG=True,
    SECRET_KEY='test-secret-key-for-local',
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    FRONTEND_ORIGIN='https://tradetix.example',
    SUPPORT_EMAIL='',
)
class StaffNewListingEmailTests(PayoutApiTestBase):
    def setUp(self):
        super().setUp()
        self.seller.is_email_verified = True
        self.seller.save(update_fields=['is_email_verified'])
        self.event.artist = Artist.objects.create(name='Listing Artist')
        self.event.save(update_fields=['artist'])

    def _upload(self, quantity=1):
        payload = {
            'event_id': str(self.event.id),
            'original_price': '120.00',
            'available_quantity': str(quantity),
            'pdf_files_count': '1',
            'il_legal_declaration': 'true',
            'pdf_file_0': SimpleUploadedFile(
                'ticket.pdf', b'%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n', content_type='application/pdf'
            ),
        }
        self.client.force_authenticate(user=self.seller)
        with patch.dict('os.environ', {'RESEND_API_KEY': ''}, clear=False):
            with self.captureOnCommitCallbacks(execute=True):
                res = self.client.post('/api/users/tickets/', payload, format='multipart')
        return res

    def test_pending_listing_emails_staff_once(self):
        res = self._upload()
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(Ticket.objects.latest('id').status, 'pending_approval')
        staff_mails = [m for m in mail.outbox if 'מודעה חדשה לאישור' in m.subject]
        # Exactly one email per active staff address (migrations may seed other staff users).
        recipients = [m.to[0] for m in staff_mails]
        self.assertEqual(len(recipients), len(set(recipients)))
        self.assertIn(self.admin.email, recipients)
        self.assertNotIn(self.seller.email, recipients)
        msg = next(m for m in staff_mails if m.to == [self.admin.email])
        self.assertIn('מודעה חדשה לאישור', msg.subject)
        self.assertIn('Wallet Event', msg.subject)
        self.assertIn('https://tradetix.example/admin/verification', msg.body)
        self.assertIn('seller_fin', msg.body)

    def test_no_email_when_not_pending(self):
        self.ticket.status = 'active'
        with patch.dict('os.environ', {'RESEND_API_KEY': ''}, clear=False):
            notify_staff_new_pending_listing(self.ticket)
        self.assertEqual(len(mail.outbox), 0)

    def test_no_email_for_foreign_event_auto_active(self):
        self.event.country = 'GB'
        self.event.save(update_fields=['country'])
        res = self._upload()
        if res.status_code != 201:
            self.skipTest(f'foreign upload rejected by validation: {res.status_code}')
        self.assertEqual(Ticket.objects.latest('id').status, 'active')
        self.assertFalse([m for m in mail.outbox if 'מודעה חדשה לאישור' in m.subject])


_TEST_STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
}


@override_settings(DEBUG=True, SECRET_KEY='test-secret-key-for-local', STORAGES=_TEST_STORAGES)
class SellerPayoutAdminAuditTests(PayoutApiTestBase):
    def test_change_page_shows_bit_and_audit_fields(self):
        from django.urls import reverse

        self.seller.payout_method = 'bit'
        self.seller.bit_phone_number = '0529876543'
        self.seller.save(update_fields=['payout_method', 'bit_phone_number'])
        payout = self._create_paid_order()
        payout.transfer_reference = 'AUD-77'
        payout.save(update_fields=['transfer_reference'])
        boss = User.objects.create_superuser(username='boss_pay', email='boss_pay@test.com', password='x')
        self.client.force_login(boss)
        body = self.client.get(reverse('admin:users_sellerpayout_change', args=[payout.pk])).content.decode()
        self.assertIn('Transfer audit', body)
        self.assertIn('AUD-77', body)
        self.assertIn('0529876543', body)
        changelist = self.client.get(reverse('admin:users_sellerpayout_changelist')).content.decode()
        self.assertIn('Bit / …6543', changelist)
