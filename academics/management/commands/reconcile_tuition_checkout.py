"""Resolve a known Stripe tuition session without creating a new charge."""
import re

import stripe
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from academics.checkout import finish_tuition_session
from academics.payments import PaymentRequest
from academics.registrar import StudentProfile


class Command(BaseCommand):
    help = "Match one tuition payment request to an existing Stripe Checkout session."

    def add_arguments(self, parser):
        parser.add_argument("payment", type=int)
        parser.add_argument("session")

    def handle(self, *args, **options):
        if not settings.FTBI_STRIPE_ENABLED or not settings.STRIPE_SECRET_KEY:
            raise CommandError("Stripe is disabled or unconfigured.")
        session_id = options["session"]
        max_length = PaymentRequest._meta.get_field("reference").max_length - len("stripe:")
        if not re.fullmatch(r"cs_[A-Za-z0-9_]+", session_id) or len(session_id) > max_length:
            raise CommandError("Invalid checkout session identifier.")
        payment_id = options["payment"]
        student_id = PaymentRequest.objects.filter(pk=payment_id, reference__startswith="stripe:").values_list("student_id", flat=True).first()
        if student_id is None:
            raise CommandError("Online tuition payment not found.")
        try:
            session = stripe.checkout.Session.retrieve(session_id, api_key=settings.STRIPE_SECRET_KEY)
        except stripe.StripeError:
            raise CommandError("Stripe did not confirm the session. No changes were saved.") from None
        events = {
            ("complete", "paid"): "checkout.session.completed",
            ("expired", "unpaid"): "checkout.session.expired",
        }
        event = events.get((session.get("status"), session.get("payment_status")))
        if not event:
            raise CommandError("Stripe has not confirmed payment or unpaid expiration.")
        with transaction.atomic():
            StudentProfile.objects.select_for_update().get(pk=student_id)
            payment = PaymentRequest.objects.select_for_update().get(pk=payment_id)
            reference = "stripe:" + session_id
            if (session.get("id") != session_id or session.get("mode") != "payment"
                    or (session.get("metadata") or {}).get("ftbi_payment_id") != str(payment_id)
                    or session.get("currency") != "usd" or session.get("amount_total") != int(payment.amount * 100)
                    or payment.reference not in {"stripe:initializing", reference}):
                raise CommandError("Session does not match the tuition payment.")
            if payment.reference != reference:
                if payment.status != "pending" or payment.ledger_id:
                    raise CommandError("Only a pending, unposted payment can be recovered.")
                payment.reference = reference
                payment.save(update_fields=["reference"])
            if finish_tuition_session(session, event).status_code != 200:
                raise CommandError("Provider outcome conflicts with the local payment. No changes were saved.")
            payment.refresh_from_db(fields=["status"])
        self.stdout.write("Tuition payment status: " + payment.status)
