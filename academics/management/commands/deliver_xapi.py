from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from academics.xapi import XAPIStatement, configuration, deliver_one


class Command(BaseCommand):
    help = "Deliver bounded, consented xAPI completion statements to the approved LRS."

    def add_arguments(self, parser): parser.add_argument("--limit", type=int, default=20)

    def handle(self, *args, **options):
        if not 1 <= options["limit"] <= 100: raise CommandError("Limit must be 1–100.")
        try: configuration()
        except ValidationError: raise CommandError("xAPI delivery is disabled or incompletely configured.") from None
        ids = list(XAPIStatement.objects.filter(status="queued", next_attempt__lte=timezone.now()).order_by("pk").values_list("pk", flat=True)[:options["limit"]])
        counts = {}
        for pk in ids:
            outcome = deliver_one(pk)
            counts[outcome] = counts.get(outcome, 0) + 1
        self.stdout.write("xAPI delivery outcomes: " + str(counts))
        if counts.get("failed") or counts.get("retry"): raise CommandError("Some records remain unresolved; no response bodies or credentials were logged.")
