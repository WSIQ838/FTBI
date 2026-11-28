import base64
import hashlib
import hmac
import json
import re
import uuid
from datetime import timedelta
from urllib.parse import urlencode,urlsplit
from urllib.request import Request,build_opener,ProxyHandler,HTTPRedirectHandler
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models,transaction
from django.utils import timezone

PHONE=r"^\+[1-9][0-9]{7,14}$"


class SMSContact(models.Model):
    user=models.OneToOneField(settings.AUTH_USER_MODEL,on_delete=models.CASCADE)
    phone=models.CharField(max_length=16,db_index=True)
    generation=models.UUIDField(default=uuid.uuid4)
    enabled=models.BooleanField(default=False)
    verified_at=models.DateTimeField()
    consented_at=models.DateTimeField()
    policy_reference=models.CharField(max_length=200)
    withdrawn_at=models.DateTimeField(null=True)


class SMSChallenge(models.Model):
    user=models.OneToOneField(settings.AUTH_USER_MODEL,on_delete=models.CASCADE)
    nonce=models.UUIDField(default=uuid.uuid4)
    phone=models.CharField(max_length=16)
    code_digest=models.CharField(max_length=64)
    expires=models.DateTimeField()
    attempts=models.PositiveSmallIntegerField(default=0)
    consumed=models.BooleanField(default=False)
    policy_reference=models.CharField(max_length=200)
    requested=models.DateTimeField(default=timezone.now)


class SMSDelivery(models.Model):
    notification=models.OneToOneField("academics.DurableNotification",on_delete=models.PROTECT,related_name="sms_delivery")
    phone=models.CharField(max_length=16)
    contact_generation=models.UUIDField()
    status=models.CharField(max_length=16,default="pending",choices=[("pending","Queued"),("sending","Sending"),("accepted","Provider accepted"),("delivered","Provider reports delivery"),("failed","Failed"),("cancelled","Cancelled"),("unknown","Outcome requires review")])
    provider_sid=models.CharField(max_length=34,blank=True)
    started=models.DateTimeField(null=True)
    updated=models.DateTimeField(default=timezone.now)
    next_check=models.DateTimeField(default=timezone.now)
    error_type=models.CharField(max_length=80,blank=True)


class SMSDailyUsage(models.Model):
    day=models.DateField(unique=True)
    attempts=models.PositiveIntegerField(default=0)


class SMSInboundReceipt(models.Model):
    provider_sid=models.CharField(max_length=34,unique=True)
    received=models.DateTimeField(auto_now_add=True)


def configured():
    try: origin=urlsplit(settings.FTBI_SMS_CALLBACK_ORIGIN)
    except ValueError: return False
    return bool(settings.FTBI_SMS_ENABLED and re.fullmatch(r"AC[0-9a-fA-F]{32}",settings.FTBI_SMS_ACCOUNT_SID)
        and re.fullmatch(r"MG[0-9a-fA-F]{32}",settings.FTBI_SMS_SERVICE_SID) and len(settings.FTBI_SMS_AUTH_TOKEN)>=20
        and 1<=settings.FTBI_SMS_DAILY_LIMIT<=10000 and settings.FTBI_SMS_APPROVAL_REFERENCE.strip() and 20<=len(settings.FTBI_SMS_POLICY_TEXT)<=4000
        and origin.scheme=="https" and origin.hostname and not (origin.path or origin.query or origin.fragment or origin.username or origin.password))


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): raise ValueError("SMS provider redirects are forbidden.")


def provider(phone,body=None,sid=None):
    if not configured() or not re.fullmatch(PHONE,phone): raise ValidationError("Approved SMS service is unavailable.")
    if sid and not re.fullmatch(r"SM[0-9a-fA-F]{32}",sid): raise ValidationError("Invalid message identifier.")
    path=f"/2010-04-01/Accounts/{settings.FTBI_SMS_ACCOUNT_SID}/Messages"+("/"+sid if sid else "")+".json"
    credentials=base64.b64encode((settings.FTBI_SMS_ACCOUNT_SID+":"+settings.FTBI_SMS_AUTH_TOKEN).encode()).decode()
    data=urlencode({"To":phone,"MessagingServiceSid":settings.FTBI_SMS_SERVICE_SID,"Body":body}).encode() if body is not None else None
    request=Request("https://api.twilio.com"+path,data=data,headers={"Authorization":"Basic "+credentials,"Content-Type":"application/x-www-form-urlencoded","Accept":"application/json"},method="POST" if body is not None else "GET")
    opener=build_opener(ProxyHandler({}),NoRedirects())
    # Fixed HTTPS provider origin and validated account/message identifiers; no redirects or proxies.
    with opener.open(request,timeout=15) as response:  # nosec B310
        raw=response.read(65537)
    if len(raw)>65536: raise ValidationError("Oversized provider response.")
    result=json.loads(raw)
    if not isinstance(result,dict) or result.get("account_sid")!=settings.FTBI_SMS_ACCOUNT_SID or result.get("to")!=phone or not re.fullmatch(r"SM[0-9a-fA-F]{32}",result.get("sid","")):
        raise ValidationError("Provider message identity mismatch.")
    if sid and result["sid"]!=sid: raise ValidationError("Provider message mismatch.")
    return {"sid":result["sid"],"status":result.get("status","")}


def code_digest(nonce,code): return hmac.new(settings.SECRET_KEY.encode(),("sms:"+str(nonce)+":"+code).encode(),hashlib.sha256).hexdigest()


def queue_notification(notice):
    if not settings.FTBI_SMS_ENABLED: return
    contact=SMSContact.objects.filter(user=notice.user,enabled=True).first()
    if contact: SMSDelivery.objects.get_or_create(notification=notice,defaults={"phone":contact.phone,"contact_generation":contact.generation})


@transaction.atomic
def reserve_send():
    row,_=SMSDailyUsage.objects.get_or_create(day=timezone.now().date())
    row=SMSDailyUsage.objects.select_for_update().get(pk=row.pk)
    if row.attempts>=settings.FTBI_SMS_DAILY_LIMIT: return False
    row.attempts+=1;row.save(update_fields=["attempts"]);return True


def send_delivery(pk):
    if not configured(): raise ValidationError("Approved SMS service is unavailable.")
    with transaction.atomic():
        item=SMSDelivery.objects.select_for_update().select_related("notification__user").get(pk=pk)
        if item.status!="pending": return "skipped"
        contact=SMSContact.objects.filter(user=item.notification.user,enabled=True,generation=item.contact_generation,phone=item.phone,policy_reference=settings.FTBI_SMS_APPROVAL_REFERENCE).first()
        if not contact or not item.notification.user.is_active:
            item.status="cancelled";item.updated=timezone.now();item.save(update_fields=["status","updated"]);return "cancelled"
        if not reserve_send(): return "budget_blocked"
        item.status="sending";item.started=timezone.now();item.updated=timezone.now();item.save(update_fields=["status","started","updated"])
    # Commit before the provider call: ambiguous outcomes must never trigger blind duplicate sends.
    try:
        result=provider(item.phone,"A new update is available in your FTBI portal. Sign in using your institution's usual address. Reply STOP to opt out.")
        state="delivered" if result["status"]=="delivered" else "failed" if result["status"] in {"failed","undelivered","canceled"} else "accepted"
        error=""
    except Exception as problem:
        result={"sid":""};state="unknown";error=type(problem).__name__[:80]
    with transaction.atomic():
        item=SMSDelivery.objects.select_for_update().get(pk=pk)
        item.status=state;item.provider_sid=result["sid"];item.error_type=error;item.updated=timezone.now();item.next_check=timezone.now()+timedelta(minutes=1)
        item.save(update_fields=["status","provider_sid","error_type","updated","next_check"])
    return state


def refresh_delivery(pk):
    if not configured(): raise ValidationError("Approved SMS service is unavailable.")
    item=SMSDelivery.objects.select_related("notification").get(pk=pk)
    if item.status!="accepted" or item.next_check>timezone.now(): return "skipped"
    try: result=provider(item.phone,sid=item.provider_sid)
    except Exception as error:
        SMSDelivery.objects.filter(pk=pk,status="accepted").update(error_type=type(error).__name__[:80],next_check=timezone.now()+timedelta(minutes=5))
        return "unknown"
    state="delivered" if result["status"]=="delivered" else "failed" if result["status"] in {"failed","undelivered","canceled"} else "accepted"
    if state=="accepted" and item.started and item.started<timezone.now()-timedelta(days=1): state="unknown"
    SMSDelivery.objects.filter(pk=pk,status="accepted").update(status=state,error_type="",updated=timezone.now(),next_check=timezone.now()+timedelta(minutes=5))
    return state
