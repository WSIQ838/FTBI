from decimal import Decimal
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command, CommandError
from django.test import TestCase, override_settings

from .application_fees import ApplicationFeePolicy, ApplicationFeeCheckout, ApplicationFeeResolution, fee_cleared
from .models import Application, Department, Program


@override_settings(FTBI_STRIPE_ENABLED=True, STRIPE_SECRET_KEY="synthetic-test-key")
class ApplicationFeeRecoveryTests(TestCase):
    def setUp(self):
        self.applicant = get_user_model().objects.create_user("applicant")
        department = Department.objects.create(name="Test department")
        program = Program.objects.create(name="Test program", department=department)
        self.policy = ApplicationFeePolicy.objects.create(
            program=program, enabled=True, online_enabled=True, amount=Decimal("20"),
            approval_reference="TEST", instructions="Test instructions",
        )
        self.application = Application.objects.create(applicant=self.applicant, program=program)
        self.checkout = ApplicationFeeCheckout.objects.create(fee=self.application.fee)
        self.session = {
            "id": "cs_test_application", "mode": "payment", "currency": "usd",
            "amount_total": 2000, "status": "complete", "payment_status": "paid",
            "payment_intent": "pi_test_application",
            "metadata": {"ftbi_application_checkout": str(self.checkout.identifier)},
        }

    def reconcile(self):
        with patch("stripe.checkout.Session.retrieve", return_value=self.session):
            call_command("reconcile_application_checkout", str(self.checkout.identifier), self.session["id"], stdout=StringIO())
        self.checkout.refresh_from_db()

    def test_policy_change_does_not_change_the_original_charge_and_recovery_is_repeat_safe(self):
        self.policy.amount = Decimal("45")
        self.policy.save(update_fields=["amount"])
        self.assertFalse(fee_cleared(self.application))
        self.reconcile()
        self.reconcile()
        self.assertEqual(self.checkout.status, "paid")
        self.assertEqual(self.checkout.session_id, self.session["id"])
        self.assertTrue(fee_cleared(self.application))
        self.assertEqual(ApplicationFeeResolution.objects.filter(fee=self.checkout.fee).count(), 1)

    def test_wrong_amount_cannot_link_or_clear_the_checkout(self):
        self.session["amount_total"] = 1999
        with self.assertRaises(CommandError):
            self.reconcile()
        self.checkout.refresh_from_db()
        self.assertIsNone(self.checkout.session_id)
        self.assertFalse(ApplicationFeeResolution.objects.filter(fee=self.checkout.fee).exists())
        self.assertFalse(fee_cleared(self.application))

    def test_expired_unpaid_session_releases_the_pending_checkout(self):
        self.session.update(status="expired", payment_status="unpaid")
        self.reconcile()
        self.assertEqual(self.checkout.status, "expired")
        self.assertFalse(fee_cleared(self.application))
        self.assertIsNotNone(ApplicationFeeCheckout.objects.create(fee=self.checkout.fee).pk)
