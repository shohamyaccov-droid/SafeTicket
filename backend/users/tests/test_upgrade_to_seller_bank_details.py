import json

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

User = get_user_model()

UPGRADE_URL = '/api/users/me/upgrade-to-seller/'


def _valid_payload(**overrides):
    base = {
        'phone_number': '0501234567',
        'account_holder_name': 'ישראל ישראלי',
        'id_number': '123456782',
        'bank_name_or_code': '10',
        'branch_number': '123',
        'account_number': '987654',
        'accepted_escrow_terms': True,
        'current_password': 'pass',
    }
    base.update(overrides)
    return base


class UpgradeToSellerBankDetailsTests(TestCase):
    def setUp(self):
        cache.clear()  # per-user throttle / lockout counters live in cache
        self.client = APIClient()
        self.buyer = User.objects.create_user(
            username='buyer-bank',
            email='buyer-bank@example.com',
            password='pass',
            role='buyer',
        )

    def test_upgrade_stores_json_in_payout_details(self):
        self.client.force_authenticate(self.buyer)
        res = self.client.post(UPGRADE_URL, _valid_payload(), format='json')
        self.assertEqual(res.status_code, 200, res.content)
        self.buyer.refresh_from_db()
        self.assertEqual(self.buyer.role, 'seller')
        data = json.loads(self.buyer.payout_details)
        self.assertEqual(data['account_holder_name'], 'ישראל ישראלי')
        self.assertNotIn('id_number', data)
        self.assertEqual(data['bank_name_or_code'], '10')
        self.assertEqual(data['branch_number'], '123')
        self.assertEqual(data['account_number'], '987654')
        self.assertEqual(self.buyer.account_holder_name, 'ישראל ישראלי')
        self.assertEqual(self.buyer.bank_name, '10')
        self.assertEqual(self.buyer.branch_number, '123')
        self.assertEqual(self.buyer.account_number, '987654')

    def test_upgrade_allows_omitted_id_number(self):
        self.client.force_authenticate(self.buyer)
        payload = _valid_payload()
        payload.pop('id_number')
        res = self.client.post(UPGRADE_URL, payload, format='json')
        self.assertEqual(res.status_code, 200, res.content)
        self.buyer.refresh_from_db()
        self.assertNotIn('id_number', json.loads(self.buyer.payout_details))

    def test_rejects_invalid_id_number(self):
        self.client.force_authenticate(self.buyer)
        res = self.client.post(
            UPGRADE_URL,
            _valid_payload(id_number='12ab'),
            format='json',
        )
        self.assertEqual(res.status_code, 400)

    def test_rejects_non_digit_branch(self):
        self.client.force_authenticate(self.buyer)
        res = self.client.post(
            UPGRADE_URL,
            _valid_payload(branch_number='12a'),
            format='json',
        )
        self.assertEqual(res.status_code, 400)

    def test_already_seller_can_update_payout_details(self):
        self.buyer.role = 'seller'
        self.buyer.save(update_fields=['role'])
        self.client.force_authenticate(self.buyer)
        res = self.client.post(UPGRADE_URL, _valid_payload(), format='json')
        self.assertEqual(res.status_code, 200, res.content)
        self.buyer.refresh_from_db()
        self.assertEqual(self.buyer.account_holder_name, 'ישראל ישראלי')
        self.assertTrue(self.buyer.has_payout_details)

    def test_upgrade_with_bit_payout_method(self):
        self.client.force_authenticate(self.buyer)
        res = self.client.post(
            UPGRADE_URL,
            _valid_payload(
                payout_method='bit',
                bit_phone_number='0501234567',
                bank_name_or_code='',
                branch_number='',
                account_number='',
            ),
            format='json',
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.buyer.refresh_from_db()
        self.assertEqual(self.buyer.payout_method, 'bit')
        self.assertEqual(self.buyer.bit_phone_number, '0501234567')
        self.assertEqual(self.buyer.bank_name, '')
        self.assertEqual(self.buyer.branch_number, '')
        self.assertEqual(self.buyer.account_number, '')

    def test_bit_requires_valid_phone(self):
        self.client.force_authenticate(self.buyer)
        res = self.client.post(
            UPGRADE_URL,
            _valid_payload(
                payout_method='bit',
                bit_phone_number='123',
                bank_name_or_code='',
                branch_number='',
                account_number='',
            ),
            format='json',
        )
        self.assertEqual(res.status_code, 400)

    def test_upgrade_rejects_omitted_phone(self):
        self.client.force_authenticate(self.buyer)
        payload = _valid_payload()
        payload.pop('phone_number')
        res = self.client.post(UPGRADE_URL, payload, format='json')
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn('phone_number', res.json())

    def test_upgrade_rejects_blank_phone(self):
        self.client.force_authenticate(self.buyer)
        res = self.client.post(UPGRADE_URL, _valid_payload(phone_number=''), format='json')
        self.assertEqual(res.status_code, 400, res.content)


class UpgradeToSellerPasswordGateTests(TestCase):
    def setUp(self):
        cache.clear()  # per-user throttle / lockout counters live in cache
        from django.core import mail

        self.mail = mail
        self.client = APIClient()
        self.user = User.objects.create_user(
            username='pw-gate',
            email='pw-gate@example.com',
            password='pass',
            role='seller',
        )
        self.client.force_authenticate(self.user)

    def test_missing_password_is_400_and_nothing_saved(self):
        payload = _valid_payload()
        payload.pop('current_password')
        res = self.client.post(UPGRADE_URL, payload, format='json')
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn('current_password', res.json())
        self.user.refresh_from_db()
        self.assertEqual(self.user.account_number, '')

    def test_wrong_password_is_400_and_nothing_saved(self):
        res = self.client.post(UPGRADE_URL, _valid_payload(current_password='nope'), format='json')
        self.assertEqual(res.status_code, 400, res.content)
        self.user.refresh_from_db()
        self.assertEqual(self.user.account_number, '')
        self.assertEqual(len(self.mail.outbox), 0)

    def test_change_sends_notification_with_last4_only(self):
        res = self.client.post(UPGRADE_URL, _valid_payload(), format='json')
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(len(self.mail.outbox), 1)
        msg = self.mail.outbox[0]
        self.assertEqual(msg.to, ['pw-gate@example.com'])
        body = msg.body + ''.join(c for c, _ in getattr(msg, 'alternatives', []))
        self.assertIn('7654', body)
        self.assertNotIn('987654', body)
