import hashlib
import re
import secrets
import uuid
from datetime import timedelta
from django import forms
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import render,redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST
from .sms import SMSContact,SMSChallenge,SMSDelivery,SMSInboundReceipt,PHONE,configured,provider,code_digest,reserve_send
from .operations import AuditEvent


def limit(key,maximum):
    cache.add(key,0,3600)
    try: return cache.incr(key)>maximum
    except ValueError: return True


class PhoneForm(forms.Form):
    phone=forms.RegexField(regex=PHONE,max_length=16,label="Mobile number with country code",help_text="For example, + followed by country code and number; no spaces.")
    consent=forms.BooleanField(label="I consent to generic portal update texts under the displayed institutional messaging policy.")


class CodeForm(forms.Form):
    code=forms.RegexField(regex=r"^[0-9]{6}$",max_length=6,widget=forms.PasswordInput)


@login_required
@sensitive_post_parameters("code","phone")
def preferences(request):
    phone_form=PhoneForm(request.POST if request.method=="POST" and request.POST.get("action")=="request" else None)
    code_form=CodeForm(request.POST if request.method=="POST" and request.POST.get("action")=="verify" else None)
    message=""
    if request.method=="POST":
        if not configured(): return HttpResponse("Approved SMS service is unavailable.",status=503)
        if request.POST.get("action")=="request" and phone_form.is_valid():
            phone=phone_form.cleaned_data["phone"]
            network=hashlib.sha256(request.META.get("REMOTE_ADDR","unknown").encode()).hexdigest()
            phone_key=hashlib.sha256(phone.encode()).hexdigest()
            if limit(f"sms-code-user:{request.user.pk}",3) or limit("sms-code-network:"+network,10) or limit("sms-code-phone:"+phone_key,3):
                return HttpResponse("Too many verification requests. Try again later.",status=429)
            if not reserve_send(): return HttpResponse("The institutional SMS sending limit has been reached. Try later or contact support.",status=429)
            code=str(secrets.randbelow(1000000)).zfill(6);nonce=uuid.uuid4()
            with transaction.atomic():
                get_user_model().objects.select_for_update().get(pk=request.user.pk)
                SMSChallenge.objects.update_or_create(user=request.user,defaults={"nonce":nonce,"phone":phone,"code_digest":code_digest(nonce,code),"expires":timezone.now()+timedelta(minutes=10),"attempts":0,"consumed":False,"policy_reference":settings.FTBI_SMS_APPROVAL_REFERENCE,"requested":timezone.now()})
                AuditEvent.objects.create(actor=request.user,action="sms_verification_requested",target="account")
            try: provider(phone,"Your FTBI phone verification code is "+code+". It expires in 10 minutes. Do not share it. Reply STOP to opt out.")
            except Exception: message="The provider did not confirm delivery. If you receive a code, it remains valid for ten minutes. Avoid repeated requests."
            else: message="A verification message was accepted by the provider. Enter its code below."
        elif request.POST.get("action")=="verify" and code_form.is_valid():
            with transaction.atomic():
                get_user_model().objects.select_for_update().get(pk=request.user.pk)
                challenge=SMSChallenge.objects.select_for_update().filter(user=request.user,consumed=False).first()
                if not challenge or challenge.expires<=timezone.now() or challenge.attempts>=5 or challenge.policy_reference!=settings.FTBI_SMS_APPROVAL_REFERENCE:
                    code_form.add_error(None,"The verification request is unavailable or expired.")
                else:
                    challenge.attempts+=1;challenge.save(update_fields=["attempts"])
                    if not secrets.compare_digest(challenge.code_digest,code_digest(challenge.nonce,code_form.cleaned_data["code"])):
                        code_form.add_error(None,"Invalid code.")
                    else:
                        now=timezone.now()
                        SMSContact.objects.update_or_create(user=request.user,defaults={"phone":challenge.phone,"generation":uuid.uuid4(),"enabled":True,"verified_at":now,"consented_at":now,"policy_reference":challenge.policy_reference,"withdrawn_at":None})
                        challenge.consumed=True;challenge.code_digest="";challenge.save(update_fields=["consumed","code_digest"])
                        AuditEvent.objects.create(actor=request.user,action="sms_consent_verified",target="account")
                        return redirect("sms_preferences")
    contact=SMSContact.objects.filter(user=request.user).first()
    masked=("••••"+contact.phone[-4:]) if contact else ""
    return render(request,"sms_preferences.html",{"phone_form":phone_form,"code_form":code_form,"contact":contact,"masked":masked,"message":message,"available":configured(),"policy":settings.FTBI_SMS_POLICY_TEXT,"deliveries":SMSDelivery.objects.filter(notification__user=request.user).order_by("-pk")[:50]})


@login_required
@require_POST
def withdraw(request):
    with transaction.atomic():
        get_user_model().objects.select_for_update().get(pk=request.user.pk)
        SMSContact.objects.filter(user=request.user).update(enabled=False,withdrawn_at=timezone.now())
        SMSChallenge.objects.filter(user=request.user).update(consumed=True,code_digest="")
        SMSDelivery.objects.filter(notification__user=request.user,status="pending").update(status="cancelled",updated=timezone.now())
        AuditEvent.objects.create(actor=request.user,action="sms_consent_withdrawn",target="account")
    return redirect("sms_preferences")


@csrf_exempt
@require_POST
def inbound(request):
    if not configured(): return HttpResponse(status=503)
    if request.GET or len(request.body)>8192: return HttpResponse(status=400)
    from twilio.request_validator import RequestValidator
    url=settings.FTBI_SMS_CALLBACK_ORIGIN+reverse("sms_inbound")
    if not RequestValidator(settings.FTBI_SMS_AUTH_TOKEN).validate(url,request.POST,request.headers.get("X-Twilio-Signature","")):
        return HttpResponse(status=403)
    phone=request.POST.get("From","");sid=request.POST.get("MessageSid","")
    if request.POST.get("AccountSid")!=settings.FTBI_SMS_ACCOUNT_SID or not re.fullmatch(PHONE,phone) or not re.fullmatch(r"SM[0-9a-fA-F]{32}",sid): return HttpResponse(status=400)
    if request.POST.get("OptOutType","").upper()=="STOP" or request.POST.get("Body","").strip().upper() in {"STOP","STOPALL","UNSUBSCRIBE","CANCEL","END","QUIT"}:
        with transaction.atomic():
            receipt,created=SMSInboundReceipt.objects.get_or_create(provider_sid=sid)
            if created:
                SMSContact.objects.filter(phone=phone).update(enabled=False,withdrawn_at=timezone.now())
                SMSChallenge.objects.filter(phone=phone).update(consumed=True,code_digest="")
                SMSDelivery.objects.filter(phone=phone,status="pending").update(status="cancelled",updated=timezone.now())
                AuditEvent.objects.create(action="sms_provider_opt_out",target=hashlib.sha256(phone.encode()).hexdigest())
    return HttpResponse("<Response></Response>",content_type="application/xml")
