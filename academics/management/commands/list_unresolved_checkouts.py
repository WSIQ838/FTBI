"""List pending online payments that require finance reconciliation."""
import csv
from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from academics.checkout_reporting import CHECKOUT_REPORT_COLUMNS, unresolved_checkout_rows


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
        writer = csv.writer(self.stdout, lineterminator="\n")
        writer.writerow(CHECKOUT_REPORT_COLUMNS)
        writer.writerows(unresolved_checkout_rows(cutoff, limit))
