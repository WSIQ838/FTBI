from datetime import timedelta
from django.core.management.base import BaseCommand,CommandError
from django.utils import timezone
from academics.sms import SMSDelivery,configured,send_delivery,refresh_delivery


class Command(BaseCommand):
    help="Deliver opted-in generic SMS notices and poll known provider message outcomes."
    def add_arguments(self,parser): parser.add_argument("--limit",type=int,default=20)
    def handle(self,*args,**options):
        if not configured(): raise CommandError("Approved SMS service is not configured.")
        if not 1<=options["limit"]<=100: raise CommandError("Limit must be between 1 and 100.")
        SMSDelivery.objects.filter(status="sending",started__lt=timezone.now()-timedelta(minutes=10)).update(status="unknown",error_type="InterruptedSend",updated=timezone.now())
        ids=list(SMSDelivery.objects.filter(status="pending").order_by("pk").values_list("pk",flat=True)[:options["limit"]])
        counts={}
        for pk in ids:
            state=send_delivery(pk);counts[state]=counts.get(state,0)+1
        pending=list(SMSDelivery.objects.filter(status="accepted",next_check__lte=timezone.now()).order_by("next_check").values_list("pk",flat=True)[:options["limit"]])
        for pk in pending:
            state=refresh_delivery(pk);counts[state]=counts.get(state,0)+1
        self.stdout.write("SMS outcomes: "+str(counts))
        if counts.get("unknown") or counts.get("failed") or counts.get("budget_blocked"): raise CommandError("Some SMS outcomes require review; ambiguous sends were not retried.")
