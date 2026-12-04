"""Durable pseudonymous audit copies with provider-enforced compliance retention."""
import base64
import hashlib
import hmac
import json
import re
import secrets
import uuid
from datetime import timedelta
from urllib.parse import urlsplit
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models,transaction
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.utils import timezone
from .operations import AuditEvent


class AuditExport(models.Model):
    identifier=models.UUIDField(default=uuid.uuid4,unique=True,editable=False)
    event=models.OneToOneField(AuditEvent,on_delete=models.PROTECT,related_name="external_export")
    payload=models.JSONField()
    signature=models.CharField(max_length=64)
    sha256=models.CharField(max_length=64)
    storage_location=models.CharField(max_length=64)
    retain_until=models.DateTimeField()
    queued_at=models.DateTimeField(auto_now_add=True)
    exported_at=models.DateTimeField(null=True)
    storage_version=models.CharField(max_length=1024,blank=True)
    attempts=models.PositiveIntegerField(default=0)
    next_attempt=models.DateTimeField(default=timezone.now)
    last_error=models.CharField(max_length=80,blank=True)


def canonical(value): return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode()


def config():
    if not settings.FTBI_AUDIT_EXPORT_ENABLED: raise ValidationError("External audit export is disabled.")
    try: origin=urlsplit(settings.FTBI_AUDIT_ENDPOINT)
    except ValueError: raise ValidationError("Invalid audit endpoint.") from None
    if settings.FTBI_AUDIT_ENDPOINT and (origin.scheme!="https" or not origin.hostname or origin.username or origin.password or origin.path or origin.query or origin.fragment):
        raise ValidationError("Audit storage requires an HTTPS origin.")
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]",settings.FTBI_AUDIT_BUCKET): raise ValidationError("Invalid audit bucket.")
    if not 1<=settings.FTBI_AUDIT_RETENTION_DAYS<=36500 or not settings.FTBI_AUDIT_APPROVAL_REFERENCE.strip(): raise ValidationError("An approved audit retention period is required.")
    if len(settings.FTBI_AUDIT_SIGNING_KEY)<32: raise ValidationError("A separate audit signing key is required.")
    return {"endpoint":settings.FTBI_AUDIT_ENDPOINT,"bucket":settings.FTBI_AUDIT_BUCKET,"prefix":"ftbi-audit","region":settings.FTBI_AUDIT_REGION}


def location(config): return hashlib.sha256(canonical(config)).hexdigest()


def mac(value): return hmac.new(settings.FTBI_AUDIT_SIGNING_KEY.encode(),value,hashlib.sha256).hexdigest()


@transaction.atomic
def queue_event(event):
    configuration=config()
    existing=AuditExport.objects.filter(event=event).first()
    if existing: return existing
    item=AuditExport(event=event,retain_until=(timezone.now()+timedelta(days=settings.FTBI_AUDIT_RETENTION_DAYS)).replace(microsecond=0),storage_location=location(configuration))
    payload={"format":"ftbi-audit-export-v1","identifier":str(item.identifier),"event_id":event.pk,"event_created":event.created.isoformat(),
        "action":event.action if re.fullmatch(r"[a-z0-9_]{1,100}",event.action) else "unclassified_event",
        "actor_reference":mac(("actor:"+str(event.actor_id)).encode()) if event.actor_id else None,
        "target_reference":mac(("target:"+event.target).encode()),"storage_location":item.storage_location,
        "retain_until":item.retain_until.isoformat(),"policy_reference":settings.FTBI_AUDIT_APPROVAL_REFERENCE}
    item.payload=payload;item.signature=mac(canonical(payload));item.sha256=hashlib.sha256(canonical({"payload":payload,"hmac_sha256":item.signature})).hexdigest()
    item.save();return item


@receiver(post_save,sender=AuditEvent,dispatch_uid="ftbi_external_audit_queue")
def queue_new_audit(sender,instance,created,raw=False,**kwargs):
    if created and not raw and settings.FTBI_AUDIT_EXPORT_ENABLED: queue_event(instance)


@transaction.atomic
def export_one(pk):
    from .object_storage import client
    row=AuditExport.objects.select_for_update().get(pk=pk)
    if row.exported_at or row.next_attempt>timezone.now(): return "skipped"
    row.attempts+=1
    try:
        configuration=config()
        if row.storage_location!=location(configuration): raise ValidationError("Audit storage location changed.")
        if not secrets.compare_digest(row.signature,mac(canonical(row.payload))): raise ValidationError("Audit signature mismatch.")
        if row.payload.get("identifier")!=str(row.identifier) or row.payload.get("event_id")!=row.event_id or row.payload.get("retain_until")!=row.retain_until.isoformat() or row.payload.get("storage_location")!=row.storage_location:
            raise ValidationError("Audit metadata mismatch.")
        body=canonical({"payload":row.payload,"hmac_sha256":row.signature})
        if len(body)>65536 or hashlib.sha256(body).hexdigest()!=row.sha256: raise ValidationError("Audit content mismatch.")
        if row.retain_until<=timezone.now(): raise ValidationError("Audit retention deadline already passed; review the backlog.")
        connection=client(configuration);bucket=configuration["bucket"];key=configuration["prefix"]+"/"+row.identifier.hex+".json"
        locked=connection.get_object_lock_configuration(Bucket=bucket).get("ObjectLockConfiguration",{}).get("ObjectLockEnabled")=="Enabled"
        versioned=connection.get_bucket_versioning(Bucket=bucket).get("Status")=="Enabled"
        if not locked or not versioned: raise ValidationError("Versioned object-lock storage is required.")
        version=""
        try:
            result=connection.put_object(Bucket=bucket,Key=key,Body=body,ContentType="application/json",ServerSideEncryption="AES256",IfNoneMatch="*",
                ChecksumAlgorithm="SHA256",ChecksumSHA256=base64.b64encode(hashlib.sha256(body).digest()).decode(),
                ObjectLockMode="COMPLIANCE",ObjectLockRetainUntilDate=row.retain_until)
            version=result.get("VersionId","")
        except Exception as error:
            if getattr(error,"response",{}).get("Error",{}).get("Code") not in {"PreconditionFailed","412"}: raise
        args={"Bucket":bucket,"Key":key}
        if version: args["VersionId"]=version
        result=connection.get_object(**args);stream=result["Body"]
        try: received=stream.read(65537)
        finally: stream.close()
        version=result.get("VersionId","")
        if not version or version=="null" or received!=body: raise ValidationError("The protected audit object failed verification.")
        retention=connection.get_object_retention(Bucket=bucket,Key=key,VersionId=version).get("Retention",{})
        if retention.get("Mode")!="COMPLIANCE" or retention.get("RetainUntilDate",timezone.now())<row.retain_until:
            raise ValidationError("Required compliance retention was not confirmed.")
    except Exception as error:
        row.last_error=type(error).__name__[:80];row.next_attempt=timezone.now()+timedelta(minutes=min(2**min(row.attempts,10),1440))
        row.save(update_fields=["attempts","last_error","next_attempt"]);return "failed"
    row.exported_at=timezone.now();row.storage_version=version;row.last_error=""
    row.save(update_fields=["exported_at","storage_version","attempts","last_error"])
    return "exported"
