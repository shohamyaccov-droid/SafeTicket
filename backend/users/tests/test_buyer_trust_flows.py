"""Buyer trust flows: refund orders on dashboard, event-cancel emails, receipt details, event-day reminders."""
from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from io import StringIO
from unittest.mock import patch

from django.contrib.admin.sites import AdminSite
from django.contrib.auth import get_user_model
from django.contrib.messages.storage.fallback import FallbackStorage
from django.core import mail
from django.core.management import call_command
from django.test import RequestFactory, TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from users.admin import EventAdmin, _notify_event_cancelled_safely
from users.buyer_event_reminders import send_due_buyer_event_reminders
from users.models import Event, Order, SellerBonusCampaign, Ticket
from users.payout_ledger import ensure_seller_payout_for_order
from users.utils.emails import build_branded_email, _receipt_email_context

User = get_user_model()

EMAIL_SETTINGS = dict(
    EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    RESEND_API_KEY='',
    EMAIL_HOST='',
    EMAIL_HOST_USER='',
    API_PUBLIC_ORIGIN='https://api.example.test',
    FRONTEND_ORIGIN='https://app.example.test',
)


@override_settings(**EMAIL_SETTINGS)
class _Base(TestCase):
    def setUp(self):
        campaign = SellerBonusCampaign.load()
        campaign.is_active = False
        campaign.save(update_fields=['is_active', 'updated_at'])
        self.seller = User.objects.create_user(
            username='bt_seller', email='bt_seller@example.test', password='x', role='seller', first_name='Dana'
        )
        self.buyer = User.objects.create_user(username='bt_buyer', email='bt_buyer@example.test', password='x')
        self.admin = User.objects.create_user(
            username='bt_admin', email='bt_admin@example.test', password='x', is_staff=True, is_superuser=True
        )

    def _event(self, *, hours_ahead=24 * 30, name='מופע בדיקה', status='פעיל'):
        return Event.objects.create(
            name=name,
            date=timezone.now() + timedelta(hours=hours_ahead),
            venue='היכל מנורה מבטחים',
            city='תל אביב',
            country='IL',
            status=status,
        )

    def _order(self, event, *, status='paid', user=None, guest_email=None):
        ticket = Ticket.objects.create(
            seller=self.seller, event=event, event_name=event.name, event_date=event.date, venue=event.venue,
            original_price=Decimal('100.00'), asking_price=Decimal('100.00'), status='sold', available_quantity=0,
        )
        return Order.objects.create(
            user=user if user is not None else (None if guest_email else self.buyer),
            guest_email=guest_email,
            ticket=ticket, ticket_ids=[ticket.pk], status=status,
            total_amount=Decimal('107.00'), total_paid_by_buyer=Decimal('107.00'),
            final_negotiated_price=Decimal('100.00'), buyer_service_fee=Decimal('7.00'),
            seller_service_fee=Decimal('0.00'), net_seller_revenue=Decimal('100.00'), quantity=1,
            event_name=event.name, payout_status='locked',
            payme_transaction_id=f'BT-SALE-{ticket.pk}',
            payout_eligible_date=timezone.now() + timedelta(days=40),
        )


class DashboardRefundOrdersTests(_Base):
    def _dashboard(self, user):
        client = APIClient()
        client.force_authenticate(user)
        resp = client.get('/api/users/dashboard/')
        self.assertEqual(resp.status_code, 200)
        return resp.data

    def test_refund_orders_listed_separately_without_pdf_links(self):
        event = self._event()
        paid = self._order(event)
        cancelled = self._order(event, status='needs_refund')
        cancelled.needs_refund_reason = 'event_cancelled'
        cancelled.save(update_fields=['needs_refund_reason'])
        refunded = self._order(event, status='refunded')
        self._order(event, status='pending_payment')

        data = self._dashboard(self.buyer)
        self.assertEqual([p['id'] for p in data['purchases']], [paid.pk])
        refund_rows = {row['id']: row for row in data['purchases_refund']}
        self.assertEqual(set(refund_rows), {cancelled.pk, refunded.pk})
        self.assertEqual(refund_rows[cancelled.pk]['status'], 'needs_refund')
        self.assertEqual(refund_rows[cancelled.pk]['refund_reason'], 'event_cancelled')
        self.assertEqual(refund_rows[refunded.pk]['status'], 'refunded')
        self.assertEqual(refund_rows[cancelled.pk]['event_name'], 'מופע בדיקה')
        self.assertIn('היכל מנורה מבטחים', refund_rows[cancelled.pk]['venue'])
        for row in data['purchases_refund']:
            self.assertNotIn('pdf_download_url', row)
            self.assertNotIn('tickets', row)
            self.assertNotIn('ticket_ids', row)
            self.assertNotIn('receipt_url', row)

    def test_refund_reason_other_for_late_payment_refund(self):
        event = self._event()
        order = self._order(event, status='needs_refund')
        order.needs_refund_reason = 'late payment sale=X'
        order.save(update_fields=['needs_refund_reason'])
        row = self._dashboard(self.buyer)['purchases_refund'][0]
        self.assertEqual(row['refund_reason'], 'other')

    def test_other_users_refund_orders_not_visible(self):
        event = self._event()
        self._order(event, status='needs_refund')
        stranger = User.objects.create_user(username='bt_x', email='bt_x@example.test', password='x')
        self.assertEqual(self._dashboard(stranger)['purchases_refund'], [])

    def test_unverified_email_does_not_claim_guest_refund_orders(self):
        event = self._event()
        self._order(event, status='needs_refund', guest_email='bt_buyer@example.test')
        self.assertFalse(getattr(self.buyer, 'is_email_verified', False))
        self.assertEqual(self._dashboard(self.buyer)['purchases_refund'], [])

    def test_refund_order_pdf_still_forbidden(self):
        event = self._event()
        order = self._order(event, status='needs_refund')
        client = APIClient()
        client.force_authenticate(self.buyer)
        resp = client.get(f'/api/users/tickets/{order.ticket_id}/download_pdf/')
        self.assertIn(resp.status_code, (403, 404))


def _cancel_callbacks(callbacks):
    return [cb for cb in callbacks if getattr(cb, 'func', None) is _notify_event_cancelled_safely]


class EventCancelledEmailTests(_Base):
    def _run(self, qs):
        request = RequestFactory().post('/admin/users/event/')
        request.user = self.admin
        setattr(request, 'session', {})
        setattr(request, '_messages', FallbackStorage(request))
        EventAdmin(Event, AdminSite()).cancel_event_and_freeze_payouts(request, qs)

    def test_buyer_and_seller_emailed_after_commit(self):
        event = self._event()
        order = self._order(event)
        ensure_seller_payout_for_order(order)
        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            self._run(Event.objects.filter(pk=event.pk))
        self.assertEqual(len(mail.outbox), 0, 'no email before commit')
        ours = _cancel_callbacks(callbacks)
        self.assertEqual(len(ours), 1)
        ours[0]()
        by_to = {m.to[0]: m for m in mail.outbox}
        self.assertEqual(set(by_to), {'bt_buyer@example.test', 'bt_seller@example.test'})
        buyer_mail = by_to['bt_buyer@example.test']
        self.assertIn('בוטל', buyer_mail.subject)
        self.assertIn('תקבלו החזר כספי מלא, ונעדכן אתכם במייל', buyer_mail.body)
        self.assertIn(f'#{order.pk}', buyer_mail.body)
        seller_mail = by_to['bt_seller@example.test']
        self.assertIn('התשלום עבור הכרטיסים לא ישוחרר, והקונים יקבלו החזר', seller_mail.body)
        html = seller_mail.alternatives[0][0]
        self.assertIn('התשלום עבור הכרטיסים לא ישוחרר', html)

    def test_one_email_per_recipient_and_rerun_sends_nothing(self):
        event = self._event()
        self._order(event)
        self._order(event)
        with self.captureOnCommitCallbacks(execute=True):
            self._run(Event.objects.filter(pk=event.pk))
        self.assertEqual(sorted(m.to[0] for m in mail.outbox), ['bt_buyer@example.test', 'bt_seller@example.test'])
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            self._run(Event.objects.filter(pk=event.pk))
        self.assertEqual(_cancel_callbacks(callbacks), [])
        self.assertEqual(mail.outbox, [])

    def test_email_failure_never_breaks_admin_action(self):
        event = self._event()
        order = self._order(event)
        with patch('users.notifications.send_branded_email', side_effect=RuntimeError('smtp down')):
            with self.assertLogs('users.notifications', level='ERROR'):
                with self.captureOnCommitCallbacks(execute=True):
                    self._run(Event.objects.filter(pk=event.pk))
        order.refresh_from_db()
        self.assertEqual(order.status, 'needs_refund')

    def test_notify_crash_is_logged_not_raised(self):
        event = self._event()
        self._order(event)
        with patch('users.notifications.notify_event_cancelled', side_effect=RuntimeError('boom')):
            with self.assertLogs('users.admin', level='ERROR'):
                with self.captureOnCommitCallbacks(execute=True):
                    self._run(Event.objects.filter(pk=event.pk))

    def test_no_orders_no_callback(self):
        event = self._event()
        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            self._run(Event.objects.filter(pk=event.pk))
        self.assertEqual(_cancel_callbacks(callbacks), [])


class ReceiptEmailDetailsTests(_Base):
    def test_receipt_includes_date_time_venue_tips_and_support(self):
        event = self._event()
        event.date = timezone.make_aware(datetime(2027, 1, 15, 19, 30))  # Asia/Jerusalem
        event.save(update_fields=['date'])
        order = self._order(event)
        subject, ctx = _receipt_email_context(order, recipient_is_guest=False)
        self.assertEqual(ctx['event_time_display'], '19:30')
        self.assertIn('15.01.2027', ctx['event_date_display'])
        self.assertIn('יום שישי', ctx['event_date_display'])
        text, html = build_branded_email('purchase_receipt', ctx)
        for body in (text, html):
            self.assertIn('15.01.2027', body)
            self.assertIn('19:30', body)
            self.assertIn('היכל מנורה מבטחים', body)
            self.assertIn('ביום האירוע', body)
            self.assertIn('בהירות המסך', body)
            self.assertIn('הכסף מוחזק אצלנו עד אחרי האירוע', body)
            self.assertIn('תקבלו החזר כספי מלא', body)
            self.assertIn('055-7214170', body)
        self.assertIn('https://wa.me/972557214170', html)

    def test_receipt_renders_without_event_row(self):
        event = self._event()
        order = self._order(event)
        order.ticket = None
        order.save(update_fields=['ticket'])
        _subject, ctx = _receipt_email_context(order, recipient_is_guest=True)
        self.assertEqual(ctx['event_date_display'], '')
        self.assertEqual(ctx['venue_display'], '')
        text, _html = build_branded_email('purchase_receipt', ctx)
        self.assertNotIn('מועד:', text)
        self.assertIn('ביום האירוע', text)

    @override_settings(SUPPORT_WHATSAPP_DISPLAY='050-0000000', SUPPORT_WHATSAPP_URL='https://wa.me/972500000000')
    def test_support_whatsapp_overridable_by_settings(self):
        order = self._order(self._event())
        _subject, ctx = _receipt_email_context(order, recipient_is_guest=False)
        text, _html = build_branded_email('purchase_receipt', ctx)
        self.assertIn('050-0000000', text)


class BuyerEventReminderTests(_Base):
    def test_sends_once_per_order_within_window(self):
        soon = self._event(hours_ahead=10)
        order = self._order(soon)
        later = self._order(self._event(hours_ahead=60))
        past = self._order(self._event(hours_ahead=-2))
        summary = send_due_buyer_event_reminders()
        self.assertEqual(summary['sent'], 1)
        self.assertEqual(len(mail.outbox), 1)
        msg = mail.outbox[0]
        self.assertEqual(msg.to, ['bt_buyer@example.test'])
        self.assertIn('מופע בדיקה', msg.subject)
        self.assertIn('היכל מנורה מבטחים', msg.body)
        self.assertIn('https://api.example.test/api/users/tickets/', msg.body)
        self.assertIn('?dl=', msg.body)
        self.assertIn('בהירות המסך', msg.body)
        self.assertIn('055-7214170', msg.body)
        order.refresh_from_db()
        self.assertIsNotNone(order.buyer_reminder_sent_at)
        for other in (later, past):
            other.refresh_from_db()
            self.assertIsNone(other.buyer_reminder_sent_at)
        # Idempotent: a second run sends nothing.
        mail.outbox.clear()
        self.assertEqual(send_due_buyer_event_reminders()['sent'], 0)
        self.assertEqual(mail.outbox, [])

    def test_skips_cancelled_events_and_unpaid_orders(self):
        self._order(self._event(hours_ahead=5, status='בוטל'))
        self._order(self._event(hours_ahead=5), status='needs_refund')
        self._order(self._event(hours_ahead=5), status='pending_payment')
        self.assertEqual(send_due_buyer_event_reminders()['sent'], 0)
        self.assertEqual(mail.outbox, [])

    def test_window_is_configurable(self):
        self._order(self._event(hours_ahead=40))
        self.assertEqual(send_due_buyer_event_reminders(window_hours=24)['sent'], 0)
        self.assertEqual(send_due_buyer_event_reminders(window_hours=48)['sent'], 1)

    def test_guest_order_gets_reminder(self):
        self._order(self._event(hours_ahead=3), guest_email='guest@example.test')
        send_due_buyer_event_reminders()
        self.assertEqual([m.to[0] for m in mail.outbox], ['guest@example.test'])

    def test_failed_send_releases_claim_for_retry(self):
        order = self._order(self._event(hours_ahead=3))
        with patch('users.buyer_event_reminders.send_buyer_event_reminder_email', return_value=False):
            summary = send_due_buyer_event_reminders()
        self.assertEqual(summary['failed'], 1)
        order.refresh_from_db()
        self.assertIsNone(order.buyer_reminder_sent_at)
        self.assertEqual(send_due_buyer_event_reminders()['sent'], 1)

    def test_command_dry_run_writes_nothing(self):
        order = self._order(self._event(hours_ahead=3))
        out = StringIO()
        call_command('send_buyer_event_reminders', '--dry-run', stdout=out)
        self.assertIn('Would send 1', out.getvalue())
        self.assertNotIn('bt_buyer@example.test', out.getvalue())
        self.assertEqual(mail.outbox, [])
        order.refresh_from_db()
        self.assertIsNone(order.buyer_reminder_sent_at)

    def test_command_sends_with_window_flag(self):
        self._order(self._event(hours_ahead=30))
        out = StringIO()
        call_command('send_buyer_event_reminders', '--window-hours', '36', stdout=out)
        self.assertIn('Sent 1', out.getvalue())
        self.assertEqual(len(mail.outbox), 1)
