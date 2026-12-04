"""List pending online payments that require finance reconciliation."""
import csv
from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from academics.application_fees import ApplicationFeeCheckout
from academics.payments import PaymentRequest


class Command(BaseCommand):
    help = "List old unresolved Stripe checkouts without contacting the provider."

    def add_arguments(self, parser):
        parser.add_argument("--hours", type=int, default=24)
        parser.add_argument("--limit", type=int, default=100, help="Maximum rows per payment type.")

    def handle(self, *args, **options):
        if not 1 <= options["hours"] <= 87600 or not 1 <= options["limit"] <= 1000:
            raise CommandError("Use 1–87600 hours and a row limit of 1–1000.")
        cutoff = timezone.now() - timedelta(hours=options["hours"])
        limit = options["limit"]
        tuition = PaymentRequest.objects.filter(
            created__lte=cutoff, status="pending", reference__startswith="stripe:",
        ).order_by("created", "pk").values_list("pk", "created", "amount", "reference")
        applications = ApplicationFeeCheckout.objects.filter(
            created__lte=cutoff, status="pending",
        ).order_by("created", "pk").values_list("identifier", "created", "fee__amount", "session_id")
        writer = csv.writer(self.stdout, lineterminator="\n")
        writer.writerow(["payment_type", "local_id", "created_at", "amount_usd", "session_recorded"])
        for pk, created, amount, reference in tuition[:limit]:
            writer.writerow(["tuition", pk, created.isoformat(), amount, reference.startswith("stripe:cs_")])
        for identifier, created, amount, session in applications[:limit]:
            writer.writerow(["application", identifier, created.isoformat(), amount, bool(session)])
