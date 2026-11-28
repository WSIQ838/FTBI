from django.core.management.base import BaseCommand,CommandError
from django.db import transaction
from django.utils import timezone
from academics.operations import AuditEvent
from academics.external_audit import AuditExport,config,queue_event,export_one


class Command(BaseCommand):
    help="Copy queued pseudonymous audit records to approved compliance-retained private storage."
    def add_arguments(self,parser):
        parser.add_argument("--limit",type=int,default=20)
        parser.add_argument("--backfill",action="store_true",help="Queue missing historical events as observed now; does not establish historical integrity.")
    def handle(self,*args,**options):
        try: config()
        except Exception: raise CommandError("Approved external audit export is not configured.") from None
        if not 1<=options["limit"]<=100: raise CommandError("Limit must be between 1 and 100.")
        if options["backfill"]:
            ids=list(AuditEvent.objects.filter(external_export__isnull=True).order_by("pk").values_list("pk",flat=True)[:options["limit"]])
            for pk in ids:
                with transaction.atomic(): queue_event(AuditEvent.objects.select_for_update().get(pk=pk))
        ids=list(AuditExport.objects.filter(exported_at__isnull=True,next_attempt__lte=timezone.now()).order_by("pk").values_list("pk",flat=True)[:options["limit"]])
        counts={}
        for pk in ids:
            result=export_one(pk);counts[result]=counts.get(result,0)+1
        self.stdout.write("Audit export outcomes: "+str(counts))
        if counts.get("failed"): raise CommandError("Some audit copies failed verification; queued records were retained.")
