from django.core.management.base import BaseCommand,CommandError
from django.utils import timezone
from academics.transcript_delivery import TranscriptDelivery,delivery_enabled,deliver_one


class Command(BaseCommand):
    help="Send approved single-use transcript invitations through the approved SMTP service."
    def add_arguments(self,parser): parser.add_argument("--limit",type=int,default=20)
    def handle(self,*args,**options):
        if not delivery_enabled(): raise CommandError("Approved transcript delivery is not configured.")
        if not 1<=options["limit"]<=100: raise CommandError("Limit must be between 1 and 100.")
        ids=list(TranscriptDelivery.objects.filter(status="approved",next_attempt__lte=timezone.now()).order_by("pk").values_list("pk",flat=True)[:options["limit"]])
        sent=sum(deliver_one(pk) for pk in ids)
        self.stdout.write(f"Transcript invitations sent: {sent}")
