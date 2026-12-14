"""Regression tests for issues found in the pre-launch review (seller delete, admin XSS)."""
from decimal import Decimal

from django.contrib.admin.sites import AdminSite
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from users.admin import SellerPayoutAdmin
from users.models import Artist, Event, Order, SellerPayout, Ticket, User


def _event():
    return Event.objects.create(
        name='Night Event', artist=Artist.objects.create(name='Night Artist'),
        date=timezone.now() + timezone.timedelta(days=30), venue='Arena', city='Tel Aviv', country='IL',
    )


class SellerDeleteListingTests(TestCase):
    def setUp(self):
        self.seller = User.objects.create_user('del_seller', 'del_seller@example.test', 'pass-12345', role='seller')
        self.event = _event()
        self.client = APIClient()
        self.client.force_authenticate(self.seller)

    def _ticket(self, status, qty=1):
        return Ticket.objects.create(
            seller=self.seller, event=self.event, original_price=Decimal('100'), asking_price=Decimal('100'),
            status=status, available_quantity=qty, pdf_file='tickets/del.pdf',
        )

    def test_can_delete_active_listing(self):
        t = self._ticket('active')
        res = self.client.delete(f'/api/users/tickets/{t.pk}/')
        self.assertEqual(res.status_code, 204)
        self.assertFalse(Ticket.objects.filter(pk=t.pk).exists())

    def test_cannot_delete_sold_listing(self):
        t = self._ticket('sold', qty=0)
        Order.objects.create(guest_email='b@example.test', ticket=t, ticket_ids=[t.pk], total_amount=Decimal('107'),
                             quantity=1, status='paid')
        res = self.client.delete(f'/api/users/tickets/{t.pk}/')
        self.assertEqual(res.status_code, 409)
        self.assertTrue(Ticket.objects.filter(pk=t.pk).exists())

    def test_cannot_delete_active_listing_with_pending_order(self):
        t = self._ticket('active', qty=3)
        Order.objects.create(guest_email='b@example.test', ticket=t, held_ticket=t, held_quantity=1,
                             ticket_ids=[t.pk], total_amount=Decimal('107'), quantity=1, status='pending_payment')
        res = self.client.delete(f'/api/users/tickets/{t.pk}/')
        self.assertEqual(res.status_code, 409)


class PayoutAdminBankPanelEscapingTests(TestCase):
    def test_seller_bank_fields_are_escaped(self):
        seller = User.objects.create_user('xss_seller', 'xss@example.test', 'pass-12345', role='seller')
        seller.account_holder_name = '<img src=x onerror=alert(1)>'
        seller.bank_name = '<script>x</script>'
        seller.save()
        payout = SellerPayout(seller=seller)
        html = str(SellerPayoutAdmin(SellerPayout, AdminSite()).seller_bank_details_panel(payout))
        self.assertNotIn('<img', html)
        self.assertNotIn('<script>', html)
        self.assertIn('&lt;img', html)
