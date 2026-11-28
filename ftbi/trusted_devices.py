import hashlib
import re
import secrets
import uuid
from datetime import timedelta
from django import forms
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.core.cache import cache
from django.http import HttpResponse
from django.shortcuts import render,redirect,get_object_or_404
from django.utils import timezone
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST
from django_otp import login as otp_login,DEVICE_ID_SESSION_KEY
from django_otp.models import Device
from academics.trusted_devices import TrustedBrowser
from academics.account_security import AccountSecurity
from academics.operations import AuditEvent
from academics.notification_models import notify

COOKIE="__Host-ftbi-trusted"


def enabled():
    return bool(settings.FTBI_TRUSTED_BROWSERS_ENABLED and settings.FTBI_TRUSTED_BROWSER_APPROVAL_REFERENCE.strip() and 1<=settings.FTBI_TRUSTED_BROWSER_DAYS<=30)


def eligible(user):
    # No remembered-MFA bypass for staff, superusers or accounts with delegated roles/permissions.
    return enabled() and user.is_active and not user.is_staff and not user.is_superuser and not user.groups.exists() and not user.user_permissions.exists()


def fresh_verification(request):
    request.session["ftbi_mfa_verified_at"]=timezone.now().timestamp()
    request.session.pop("ftbi_trusted_browser",None)


def active_row(request,row):
    if not row or row.revoked_at or row.expires<=timezone.now(): return False
    state=AccountSecurity.objects.filter(user=request.user).first()
    return bool(state and not state.locked and row.session_epoch==state.session_epoch
        and secrets.compare_digest(row.auth_hash,request.user.get_session_auth_hash()))


def clear_verification(request):
    request.user.otp_device=None
    request.session.pop(DEVICE_ID_SESSION_KEY,None)
    request.session.pop("ftbi_trusted_browser",None)
    request.session.pop("ftbi_mfa_verified_at",None)


def apply_trust(request):
    remembered=request.session.get("ftbi_trusted_browser")
    allowed=eligible(request.user) and request.is_secure()
    if remembered:
        row=TrustedBrowser.objects.filter(pk=remembered,user=request.user).first()
        device=getattr(request.user,"otp_device",None)
        if not allowed or not active_row(request,row) or not device or not device.confirmed or device.persistent_id!=row.device_id:
            clear_verification(request);request._delete_trusted_cookie=True
    if not allowed or request.user.is_verified(): return
    cookie=request.COOKIES.get(COOKIE,"")
    if not cookie or len(cookie)>100: return
    try:
        identifier,token=cookie.split(":",1);identifier=uuid.UUID(identifier)
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}",token): raise ValueError()
    except ValueError:
        request._delete_trusted_cookie=True;return
    with transaction.atomic():
        row=TrustedBrowser.objects.select_for_update().filter(identifier=identifier,user=request.user).first()
        if not active_row(request,row) or not secrets.compare_digest(row.token_digest,hashlib.sha256(token.encode()).hexdigest()):
            request._delete_trusted_cookie=True;return
        device=Device.from_persistent_id(row.device_id)
        if not device or device.user_id!=request.user.pk or not device.confirmed:
            request._delete_trusted_cookie=True;return
        replacement=secrets.token_urlsafe(32)
        row.token_digest=hashlib.sha256(replacement.encode()).hexdigest();row.last_used=timezone.now()
        row.save(update_fields=["token_digest","last_used"])
        AuditEvent.objects.create(actor=request.user,action="trusted_browser_used",target=str(row.identifier))
    otp_login(request,device);request.session.cycle_key()
    request.session["ftbi_trusted_browser"]=row.pk
    request.session.pop("ftbi_mfa_verified_at",None)
    request._trusted_cookie=(str(row.identifier)+":"+replacement,max(1,int((row.expires-timezone.now()).total_seconds())))


def trust_response(request,response):
    if getattr(request,"_delete_trusted_cookie",False): response.delete_cookie(COOKIE,path="/",samesite="Strict")
    pending=getattr(request,"_trusted_cookie",None)
    if pending: response.set_cookie(COOKIE,pending[0],max_age=pending[1],secure=True,httponly=True,samesite="Strict",path="/")
    return response


class RememberForm(forms.Form):
    label=forms.CharField(max_length=100,label="Browser name")
    password=forms.CharField(widget=forms.PasswordInput,strip=False)
    consent=forms.BooleanField(label="This is my private browser, not a shared computer. I understand that this browser may complete the second-factor step after my next password sign-in.")


@login_required
@sensitive_post_parameters("password")
def manage(request):
    form=RememberForm(request.POST if request.method=="POST" else None)
    allowed=eligible(request.user) and request.is_secure()
    if request.method=="POST" and form.is_valid():
        key=f"remember-browser:{request.user.pk}"
        cache.add(key,0,300)
        try: attempts=cache.incr(key)
        except ValueError: attempts=11
        if attempts>10: return HttpResponse("Try again after five minutes.",status=429)
        proof=request.session.get("ftbi_mfa_verified_at",0)
        try: recent=0<=timezone.now().timestamp()-float(proof)<=300
        except (ValueError,TypeError): recent=False
        device=getattr(request.user,"otp_device",None)
        if not allowed: return HttpResponse("Remembering this browser is unavailable for this account or connection.",status=403)
        if not recent or not device or not device.confirmed or request.session.get("ftbi_trusted_browser"):
            form.add_error(None,"Verify with your authenticator or passkey within the last five minutes, then try again.")
        elif not request.user.check_password(form.cleaned_data["password"]): form.add_error("password","Password confirmation failed.")
        else:
            with transaction.atomic():
                get_user_model().objects.select_for_update().get(pk=request.user.pk)
                device=Device.from_persistent_id(device.persistent_id,for_verify=True)
                if not device or device.user_id!=request.user.pk or not device.confirmed:
                    return HttpResponse("Verify with an active authenticator again.",status=409)
                state,_=AccountSecurity.objects.get_or_create(user=request.user)
                now=timezone.now()
                if TrustedBrowser.objects.filter(user=request.user,revoked_at__isnull=True,expires__gt=now).count()>=5 or TrustedBrowser.objects.filter(user=request.user).count()>=64:
                    return HttpResponse("Revoke an unused browser or contact security support before adding another.",status=409)
                token=secrets.token_urlsafe(32)
                row=TrustedBrowser.objects.create(user=request.user,label=form.cleaned_data["label"],token_digest=hashlib.sha256(token.encode()).hexdigest(),
                    device_id=device.persistent_id,auth_hash=request.user.get_session_auth_hash(),session_epoch=state.session_epoch,
                    policy_reference=settings.FTBI_TRUSTED_BROWSER_APPROVAL_REFERENCE,expires=now+timedelta(days=settings.FTBI_TRUSTED_BROWSER_DAYS))
                AuditEvent.objects.create(actor=request.user,action="trusted_browser_registered",target=str(row.identifier))
                notify(request.user,"security","Browser remembered","A browser was remembered for future sign-ins. Review or revoke it in account security.",f"trusted-browser:{row.identifier}")
            response=redirect("trusted_browsers")
            response.set_cookie(COOKIE,str(row.identifier)+":"+token,max_age=settings.FTBI_TRUSTED_BROWSER_DAYS*86400,secure=True,httponly=True,samesite="Strict",path="/")
            return response
    return render(request,"trusted_browsers.html",{"rows":TrustedBrowser.objects.filter(user=request.user).order_by("-created")[:64],"form":form,"allowed":allowed,"days":settings.FTBI_TRUSTED_BROWSER_DAYS})


@login_required
@require_POST
def revoke(request,identifier):
    with transaction.atomic():
        row=get_object_or_404(TrustedBrowser.objects.select_for_update(),identifier=identifier,user=request.user)
        if not row.revoked_at:
            row.revoked_at=timezone.now();row.token_digest="";row.save(update_fields=["revoked_at","token_digest"])
            AuditEvent.objects.create(actor=request.user,action="trusted_browser_revoked",target=str(identifier))
            notify(request.user,"security","Remembered browser revoked","A remembered browser was revoked. Sessions relying on it must verify their second factor again.",f"trusted-browser-revoked:{row.identifier}")
    response=redirect("trusted_browsers")
    if request.COOKIES.get(COOKIE,"").startswith(str(identifier)+":"):
        request._trusted_cookie=None;request._delete_trusted_cookie=True
        response.delete_cookie(COOKIE,path="/",samesite="Strict")
    return response
