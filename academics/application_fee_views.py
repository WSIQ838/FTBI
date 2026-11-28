from django import forms
from django.conf import settings
from django.contrib.auth.decorators import login_required, permission_required
from django.db import transaction, IntegrityError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render, redirect
from django.utils import timezone
from .registrar import Application
from .application_fees import ApplicationFee, ApplicationFeeClaim, ApplicationFeeResolution
from .operations import AuditEvent
from .notification_models import notify


class ClaimForm(forms.Form):
    reference=forms.CharField(max_length=200,label="Payment reference",help_text="Report an existing payment using admissions' approved instructions. Do not enter card or bank account details.")


class ReviewForm(forms.Form):
    action=forms.ChoiceField(choices=[("confirm","Confirm received payment"),("reject","Reject payment claim"),("waive","Approve fee waiver")])
    claim=forms.IntegerField(required=False,min_value=1,widget=forms.HiddenInput)
    receipt_reference=forms.CharField(required=False,max_length=200,label="Unique receipt reference")
    reason=forms.CharField(max_length=2000,widget=forms.Textarea,label="Verification or waiver approval reason")
    def clean(self):
        data=super().clean()
        if data.get("action")=="confirm" and not data.get("receipt_reference"):
            self.add_error("receipt_reference","A verified receipt reference is required.")
        if data.get("action") in {"confirm","reject"} and not data.get("claim"):
            self.add_error("claim","Select a pending payment claim.")
        return data


@login_required
def detail(request,pk):
    application=get_object_or_404(Application,pk=pk,applicant=request.user)
    fee=get_object_or_404(ApplicationFee,application=application)
    form=ClaimForm(request.POST if request.method=="POST" else None)
    if request.method=="POST" and form.is_valid():
        with transaction.atomic():
            application=Application.objects.select_for_update().get(pk=pk)
            fee=ApplicationFee.objects.select_for_update().get(application=application)
            if application.status!="pending" or fee.status!="due":
                return HttpResponse("This application cannot receive a new payment claim.",status=409)
            if fee.checkouts.filter(status="pending").exists(): return HttpResponse("Resolve or cancel the pending online checkout first.",status=409)
            pending=fee.claims.filter(status="pending").first()
            if pending:
                if pending.reference!=form.cleaned_data["reference"]:
                    return HttpResponse("A payment claim is already awaiting review.",status=409)
            else:
                if fee.claims.count()>=20: return HttpResponse("Contact admissions to review the payment history.",status=409)
                claim=ApplicationFeeClaim.objects.create(fee=fee,reference=form.cleaned_data["reference"])
                AuditEvent.objects.create(actor=request.user,action="application_fee_claimed",target=str(claim.pk))
        return redirect("application_fee",pk=pk)
    return render(request,"application_fee.html",{"application":application,"fee":fee,"claims":fee.claims.order_by("-created"),"form":form,"online_enabled":settings.FTBI_STRIPE_ENABLED and fee.online_enabled,"online_pending":fee.checkouts.filter(status="pending").exists()})


@login_required
@permission_required("academics.view_applicationfee",raise_exception=True)
def queue(request):
    fees=ApplicationFee.objects.filter(status="due").select_related("application__applicant","application__program").order_by("pk")[:200]
    return render(request,"application_fee_queue.html",{"fees":fees})


@login_required
@permission_required("academics.view_applicationfee",raise_exception=True)
@permission_required("academics.change_applicationfeeresolution",raise_exception=True)
def review(request,pk):
    fee=get_object_or_404(ApplicationFee.objects.select_related("application__applicant","application__program"),pk=pk)
    form=ReviewForm(request.POST if request.method=="POST" else None)
    if request.method=="POST" and form.is_valid():
        try:
            with transaction.atomic():
                application=Application.objects.select_for_update().get(pk=fee.application_id)
                fee=ApplicationFee.objects.select_for_update().get(pk=pk)
                if application.applicant_id==request.user.pk:
                    return HttpResponse("You cannot review your own application fee.",status=403)
                if fee.status!="due": return HttpResponse("The fee is already resolved.",status=409)
                action=form.cleaned_data["action"]
                if action!="reject" and fee.checkouts.filter(status="pending").exists():
                    return HttpResponse("Resolve the online checkout before confirming or waiving this fee.",status=409)
                if action!="reject" and application.status!="pending":
                    return HttpResponse("The application is no longer pending.",status=409)
                claim=None
                if action in {"confirm","reject"}:
                    claim=get_object_or_404(ApplicationFeeClaim,pk=form.cleaned_data["claim"],fee=fee,status="pending")
                    claim.status="confirmed" if action=="confirm" else "rejected"
                    claim.reviewed_by=request.user;claim.review_reason=form.cleaned_data["reason"];claim.reviewed_at=timezone.now()
                    claim.save(update_fields=["status","reviewed_by","review_reason","reviewed_at"])
                if action!="reject":
                    ApplicationFeeResolution.objects.create(fee=fee,claim=claim,kind="payment" if action=="confirm" else "waiver",
                        receipt_reference=form.cleaned_data["receipt_reference"] if action=="confirm" else None,
                        reason=form.cleaned_data["reason"],actor=request.user)
                    fee.status="paid" if action=="confirm" else "waived";fee.save(update_fields=["status"])
                    if action=="waive": fee.claims.filter(status="pending").update(status="rejected",reviewed_by=request.user,review_reason="Closed by approved fee waiver.",reviewed_at=timezone.now())
                event=AuditEvent.objects.create(actor=request.user,action="application_fee_"+action,target=str(fee.pk))
                notify(application.applicant,"admissions","Application fee update","Your application fee status has changed. Review it in your private admissions portal.",f"application-fee:{event.pk}")
        except IntegrityError:
            return HttpResponse("This receipt is already recorded. Review the existing payment before continuing.",status=409)
        return redirect("review_application_fee",pk=pk)
    pending=fee.claims.filter(status="pending").first()
    if request.method!="POST" and pending: form.initial["claim"]=pending.pk
    return render(request,"application_fee_review.html",{"fee":fee,"form":form,"claims":fee.claims.order_by("-created")})
