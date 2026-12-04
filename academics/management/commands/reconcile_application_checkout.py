"""Recover a known Stripe session without creating or charging a checkout."""
import re
import uuid

import stripe
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction

from academics.application_fee_checkout import finish_session, session_matches
from academics.application_fees import ApplicationFee, ApplicationFeeCheckout
from academics.operations import AuditEvent
from academics.registrar import Application


class Command(BaseCommand):
    help = "Reconcile one application fee checkout against a known Stripe session."

    def add_arguments(self, parser):
        parser.add_argument("checkout", type=uuid.UUID)
        parser.add_argument("session")

    def handle(self, *args, **options):
        if not settings.FTBI_STRIPE_ENABLED or not settings.STRIPE_SECRET_KEY:
            raise CommandError("Stripe is disabled or unconfigured.")
        session_id = options["session"]
        if not re.fullmatch(r"cs_[A-Za-z0-9_]{1,190}", session_id):
            raise CommandError("Provide a valid checkout session identifier.")
        row = ApplicationFeeCheckout.objects.filter(identifier=options["checkout"]).values(
            "pk", "fee_id", "fee__application_id"
        ).first()
        if not row:
            raise CommandError("Checkout record not found.")
        try:
            session = stripe.checkout.Session.retrieve(session_id, api_key=settings.STRIPE_SECRET_KEY)
        except stripe.StripeError:
            raise CommandError("Stripe did not confirm the session. No local state changed.") from None

        try:
            with transaction.atomic():
                Application.objects.select_for_update().get(pk=row["fee__application_id"])
                fee = ApplicationFee.objects.select_for_update().get(pk=row["fee_id"])
                checkout = ApplicationFeeCheckout.objects.select_for_update().get(pk=row["pk"])
                if session.get("id") != session_id or not session_matches(session, checkout, fee):
                    raise CommandError("Session details do not match this checkout.")
                if checkout.session_id and checkout.session_id != session_id:
                    raise CommandError("This checkout already belongs to a different session.")

                provider_state = (session.get("status"), session.get("payment_status"))
                events = {
                    ("complete", "paid"): "checkout.session.completed",
                    ("expired", "unpaid"): "checkout.session.expired",
                }
                event = events.get(provider_state)
                if not event and (provider_state != ("open", "unpaid") or checkout.status != "pending"):
                    raise CommandError("Session state requires manual investigation.")
                if not checkout.session_id:
                    if checkout.status != "pending" or fee.status != "due":
                        raise CommandError("Only an unresolved fee can be linked to a session.")
                    checkout.session_id = session_id
                    checkout.save(update_fields=["session_id"])
                    AuditEvent.objects.create(action="application_checkout_session_recovered", target=str(checkout.identifier))
                if event and finish_session(session, event).status_code != 200:
                    raise CommandError("Session outcome conflicts with local records. No changes were saved.")
                checkout.refresh_from_db(fields=["status"])
                status = checkout.status
        except IntegrityError:
            raise CommandError("Session or receipt already belongs to another record. No changes were saved.") from None
        self.stdout.write("Application checkout status: " + status)
