import hashlib
import secrets
from datetime import timedelta
from io import BytesIO
from django import forms
from django.contrib.auth.decorators import login_required,permission_required
from django.core.cache import cache
from django.db import transaction
from django.http import Http404,HttpResponse,FileResponse
from django.shortcuts import render,redirect,get_object_or_404
from django.utils import timezone
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST
from django.views.decorators.cache import never_cache
from .transcript_delivery import TranscriptDelivery,delivery_enabled,valid_artifact
from .credentials import CredentialArtifact
from .operations import AuditEvent
from .notification_models import notify


class DeliveryForm(forms.Form):
    recipient_name=forms.CharField(max_length=150)
    organization=forms.CharField(max_length=200)
    recipient_email=forms.EmailField()
    purpose=forms.CharField(max_length=500,widget=forms.Textarea)
    consent=forms.BooleanField(label="I authorize this exact transcript to be released to the recipient above and understand that a downloaded copy cannot be recalled.")


def rate_limit(key,maximum,seconds):
    cache.add(key,0,seconds)
    try: return cache.incr(key)>maximum
    except ValueError: return True


@login_required
def request_delivery(request,identifier):
    if not delivery_enabled(): raise Http404()
    artifact=get_object_or_404(CredentialArtifact,identifier=identifier,student__user=request.user,kind="transcript")
    form=DeliveryForm(request.POST if request.method=="POST" else None)
    if request.method=="POST" and form.is_valid():
        if rate_limit(f"transcript-delivery-request:{request.user.pk}",10,86400): return HttpResponse("Please contact the registrar for further delivery requests.",status=429)
        with transaction.atomic():
            artifact=CredentialArtifact.objects.select_for_update().get(pk=artifact.pk)
            if not valid_artifact(artifact): return HttpResponse("Only an active finalized signed transcript can be shared.",status=409)
            if TranscriptDelivery.objects.filter(credential=artifact,status__in=["requested","approved","emailed"]).count()>=5:
                return HttpResponse("Cancel or complete an existing delivery before requesting another.",status=409)
            from django.conf import settings
            data={key:form.cleaned_data[key] for key in ["recipient_name","organization","recipient_email","purpose"]}
            item=TranscriptDelivery.objects.create(credential=artifact,requested_by=request.user,artifact_digest=artifact.sha256,policy_reference=settings.FTBI_TRANSCRIPT_DELIVERY_APPROVAL_REFERENCE,**data)
            AuditEvent.objects.create(actor=request.user,action="transcript_delivery_requested",target=str(item.identifier))
        return redirect("transcript_deliveries")
    return render(request,"form.html",{"form":form,"heading":"Authorize transcript delivery","notice":"Check the recipient carefully. A registrar must approve the request before a single-use access code is emailed. The transcript itself is not attached to the email."})


@login_required
def deliveries(request):
    items=TranscriptDelivery.objects.filter(requested_by=request.user).select_related("credential").defer("credential__pdf").order_by("-pk")[:200]
    return render(request,"transcript_deliveries.html",{"items":items})


@login_required
@permission_required("academics.view_transcriptdelivery",raise_exception=True)
@permission_required("academics.view_studentprofile",raise_exception=True)
def review_queue(request):
    items=TranscriptDelivery.objects.select_related("requested_by","credential").defer("credential__pdf").order_by("-pk")[:200]
    return render(request,"transcript_delivery_review.html",{"items":items})


class ReviewForm(forms.Form):
    decision=forms.ChoiceField(choices=[("approved","Approve"),("rejected","Reject")])
    reason=forms.CharField(max_length=2000)


@login_required
@permission_required("academics.change_transcriptdelivery",raise_exception=True)
@permission_required("academics.view_studentprofile",raise_exception=True)
@require_POST
def review(request,identifier):
    if not delivery_enabled(): raise Http404()
    form=ReviewForm(request.POST)
    if not form.is_valid(): return HttpResponse("A decision and reason are required.",status=400)
    artifact_id=get_object_or_404(TranscriptDelivery,identifier=identifier).credential_id
    with transaction.atomic():
        artifact=CredentialArtifact.objects.select_for_update().get(pk=artifact_id)
        item=TranscriptDelivery.objects.select_for_update().get(identifier=identifier)
        if item.requested_by_id==request.user.pk or artifact.student.user_id==request.user.pk: return HttpResponse("Independent registrar review is required.",status=403)
        if item.status!="requested": return HttpResponse("This delivery has already been reviewed.",status=409)
        if form.cleaned_data["decision"]=="approved" and not valid_artifact(artifact,item.artifact_digest):
            return HttpResponse("The credential is not eligible for delivery.",status=409)
        item.status=form.cleaned_data["decision"];item.reviewed_by=request.user;item.reviewed_at=timezone.now();item.review_reason=form.cleaned_data["reason"]
        if item.status=="approved": item.expires_at=timezone.now()+timedelta(days=7)
        item.save()
        AuditEvent.objects.create(actor=request.user,action="transcript_delivery_"+item.status,target=str(item.identifier))
        notify(item.requested_by,"records","Transcript delivery update","Review the transcript delivery status in your private account.",f"transcript-delivery-review:{item.identifier}")
    return redirect("transcript_delivery_review")


@login_required
@require_POST
def cancel(request,identifier):
    row=get_object_or_404(TranscriptDelivery,identifier=identifier)
    manager=request.user.has_perms(["academics.change_transcriptdelivery","academics.view_studentprofile"])
    if row.requested_by_id!=request.user.pk and not manager: raise Http404()
    with transaction.atomic():
        CredentialArtifact.objects.select_for_update().get(pk=row.credential_id)
        item=TranscriptDelivery.objects.select_for_update().get(pk=row.pk)
        if item.status in {"redeemed","rejected","cancelled","expired"}: return HttpResponse("This delivery is already closed.",status=409)
        item.status="cancelled";item.cancelled_at=timezone.now();item.token_digest="";item.save(update_fields=["status","cancelled_at","token_digest"])
        AuditEvent.objects.create(actor=request.user,action="transcript_delivery_cancelled",target=str(identifier))
    return redirect("transcript_delivery_review" if manager else "transcript_deliveries")


class AccessForm(forms.Form):
    code=forms.RegexField(regex=r"^[A-Za-z0-9_-]{43}$",max_length=43,widget=forms.PasswordInput,label="Access code from the delivery email")
    acknowledge=forms.BooleanField(label="I am the intended recipient and will handle this academic record confidentially.")


@never_cache
@sensitive_post_parameters("code")
def receive(request,identifier):
    if not delivery_enabled(): raise Http404()
    form=AccessForm(request.POST if request.method=="POST" else None)
    if request.method=="POST":
        key="transcript-receive:"+hashlib.sha256(request.META.get("REMOTE_ADDR","unknown").encode()).hexdigest()
        if rate_limit(key,30,300): return HttpResponse("Please try again later.",status=429)
        if form.is_valid():
            row=TranscriptDelivery.objects.filter(identifier=identifier).values("pk","credential_id").first()
            if row:
                with transaction.atomic():
                    artifact=CredentialArtifact.objects.select_for_update().get(pk=row["credential_id"])
                    item=TranscriptDelivery.objects.select_for_update().get(pk=row["pk"])
                    digest=hashlib.sha256(form.cleaned_data["code"].encode()).hexdigest()
                    if item.status=="emailed" and item.expires_at and item.expires_at>timezone.now() and secrets.compare_digest(item.token_digest,digest) and valid_artifact(artifact,item.artifact_digest):
                        item.status="redeemed";item.redeemed_at=timezone.now();item.token_digest="";item.save(update_fields=["status","redeemed_at","token_digest"])
                        AuditEvent.objects.create(action="transcript_delivery_download_released",target=str(identifier))
                        response=FileResponse(BytesIO(bytes(artifact.pdf)),as_attachment=True,filename="transcript.pdf",content_type="application/pdf")
                        response["Cache-Control"]="private, no-store";response["Referrer-Policy"]="no-referrer"
                        return response
            form.add_error(None,"The access code is invalid, expired or unavailable. Contact the institution for a new delivery.")
    response=render(request,"form.html",{"form":form,"heading":"Receive a private academic record","notice":"Enter the code from your delivery email. Download access is single-use; submitting this form releases that access even if the network download is interrupted."},status=400 if request.method=="POST" else 200)
    response["Referrer-Policy"]="no-referrer"
    return response
