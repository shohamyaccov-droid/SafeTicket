from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.test import TestCase


class ReleaseDuePayoutsCommandTests(TestCase):
    def test_runs_on_empty_db(self):
        out = StringIO()
        call_command('release_due_payouts', stdout=out)
        self.assertIn('promoted=0 released=0', out.getvalue())

    def test_calls_same_functions_as_views(self):
        with mock.patch('users.management.commands.release_due_payouts._promote_orders_past_escrow_threshold', return_value=2) as p, \
             mock.patch('users.management.commands.release_due_payouts.release_eligible_wallet_payouts', return_value=1) as r:
            out = StringIO()
            call_command('release_due_payouts', stdout=out)
        p.assert_called_once_with()
        r.assert_called_once_with()
        self.assertIn('promoted=2 released=1', out.getvalue())
