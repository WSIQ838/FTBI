import hashlib
import secrets
import uuid
from datetime import timedelta
from smtplib import SMTPException
from urllib.parse import urlsplit
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.db import models,transaction
from django.urls import reverse
from django.utils import timezone
from .credentials import CredentialArtifact,CredentialRevocation
from .operations import AuditEvent


class TranscriptDelivery(models.Model):
    identifier=models.UUIDField(default=uuid.uuid4,unique=True,editable=False)
    credential=models.ForeignKey(CredentialArtifact,on_delete=models.PROTECT)
    requested_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="transcript_deliveries_requested")
    recipient_name=models.CharField(max_length=150)
    organization=models.CharField(max_length=200)
    recipient_email=models.EmailField()
    purpose=models.CharField(max_length=500)
    consented_at=models.DateTimeField(auto_now_add=True)
    policy_reference=models.CharField(max_length=200)
    artifact_digest=models.CharField(max_length=64)
    status=models.CharField(max_length=16,default="requested",choices=[("requested","Awaiting review"),("approved","Queued for email"),("emailed","Access email sent"),("redeemed","Download released"),("rejected","Rejected"),("cancelled","Cancelled"),("failed","Email failed"),("expired","Expired")])
    reviewed_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,related_name="transcript_deliveries_reviewed")
    reviewed_at=models.DateTimeField(null=True)
    review_reason=models.TextField(max_length=2000,blank=True)
    expires_at=models.DateTimeField(null=True)
    token_digest=models.CharField(max_length=64,blank=True)
    email_attempts=models.PositiveSmallIntegerField(default=0)
    next_attempt=models.DateTimeField(default=timezone.now)
    emailed_at=models.DateTimeField(null=True)
    redeemed_at=models.DateTimeField(null=True)
    cancelled_at=models.DateTimeField(null=True)


def delivery_enabled():
    if not settings.FTBI_TRANSCRIPT_DELIVERY_ENABLED: return False
    try:
        origin=urlsplit(settings.FTBI_TRANSCRIPT_DELIVERY_ORIGIN)
    except ValueError:
        return False
    return bool(settings.SMTP_CONFIGURED and settings.FTBI_TRANSCRIPT_DELIVERY_APPROVAL_REFERENCE.strip()
        and origin.scheme=="https" and origin.hostname and not (origin.username or origin.password or origin.path or origin.query or origin.fragment))


def valid_artifact(artifact,digest=None):
    return (artifact.kind=="transcript" and artifact.signed and bool(artifact.pdf)
            and not CredentialRevocation.objects.filter(credential=artifact).exists()
            and hashlib.sha256(bytes(artifact.pdf)).hexdigest()==artifact.sha256
            and (digest is None or digest==artifact.sha256))


@transaction.atomic
def deliver_one(pk):
    if not delivery_enabled(): raise ValidationError("Approved transcript delivery is not configured.")
    artifact_id=TranscriptDelivery.objects.values_list("credential_id",flat=True).get(pk=pk)
    artifact=CredentialArtifact.objects.select_for_update().get(pk=artifact_id)
    item=TranscriptDelivery.objects.select_for_update().get(pk=pk)
    if item.status!="approved" or item.next_attempt>timezone.now(): return False
    if not item.expires_at or item.expires_at<=timezone.now():
        item.status="expired";item.token_digest="";item.save(update_fields=["status","token_digest"]);return False
    if not valid_artifact(artifact,item.artifact_digest):
        item.status="cancelled";item.cancelled_at=timezone.now();item.token_digest="";item.save(update_fields=["status","cancelled_at","token_digest"])
        AuditEvent.objects.create(action="transcript_delivery_invalidated",target=str(item.identifier));return False
    code=secrets.token_urlsafe(32)
    item.email_attempts+=1
    item.token_digest=hashlib.sha256(code.encode()).hexdigest()
    url=settings.FTBI_TRANSCRIPT_DELIVERY_ORIGIN+reverse("receive_transcript",args=[item.identifier])
    try:
        sent=send_mail("Private academic record delivery",f"An academic record has been shared with this email address. Open {url} and enter this access code: {code} . The code expires in seven days or sooner and can release the download once. Do not forward the code. Contact the institution through its usual channels if this was unexpected.",settings.DEFAULT_FROM_EMAIL,[item.recipient_email],fail_silently=False)
        if sent!=1: raise OSError("No message accepted")
    except (SMTPException,OSError,ValueError):
        item.status="failed" if item.email_attempts>=5 else "approved"
        item.token_digest="";item.next_attempt=timezone.now()+timedelta(minutes=2**item.email_attempts)
    else:
        item.status="emailed";item.emailed_at=timezone.now()
        AuditEvent.objects.create(action="transcript_delivery_email_sent",target=str(item.identifier))
    item.save()
    return item.status=="emailed"
