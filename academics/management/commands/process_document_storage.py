from django.core.management.base import BaseCommand,CommandError
from django.utils import timezone
from academics.documents import DocumentVersion
from academics.object_storage import configuration,process_document


class Command(BaseCommand):
    help="Process durable private-document uploads and approved remote erasures."
    def add_arguments(self,parser):
        parser.add_argument("--limit",type=int,default=20)
        parser.add_argument("--retry-failed",action="store_true")
    def handle(self,*args,**options):
        try: configuration()
        except Exception: raise CommandError("Approved object storage is not configured.") from None
        if not 1<=options["limit"]<=100: raise CommandError("Limit must be between 1 and 100.")
        states=["pending","delete_pending"]+(["failed"] if options["retry_failed"] else [])
        ids=list(DocumentVersion.objects.filter(storage_state__in=states,storage_next_attempt__lte=timezone.now()).order_by("pk").values_list("pk",flat=True)[:options["limit"]])
        counts={}
        for pk in ids:
            result=process_document(pk,retry_failed=options["retry_failed"]);counts[result]=counts.get(result,0)+1
        self.stdout.write("Storage outcomes: "+str(counts))
        if counts.get("failed"): raise CommandError("Some storage operations failed; records and retry history were retained.")
