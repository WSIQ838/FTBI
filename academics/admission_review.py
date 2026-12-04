import secrets
from django import forms
from django.core.exceptions import ValidationError
from django.contrib.auth.decorators import login_required,permission_required
from django.db import transaction
from django.contrib.auth import get_user_model
from django.shortcuts import render,redirect,get_object_or_404
from django.http import HttpResponseForbidden,HttpResponse
from django.utils import timezone
from django.views.decorators.http import require_POST
from .registrar import Application,StudentProfile
from .operations import AuditEvent
from .notification_models import notify
from .admissions_support import reviewable

class DecisionForm(forms.Form):
    decision=forms.ChoiceField(choices=[("accepted","Accept"),("rejected","Reject")])

@login_required
@permission_required("academics.change_application",raise_exception=True)
def review_queue(request):
    return render(request,"admission_review.html",{"applications":reviewable(request.user).select_related("applicant","program").order_by("-submitted_at")[:200],"form":DecisionForm()})

@login_required
@permission_required("academics.change_application",raise_exception=True)
@require_POST
def decide(request,pk):
    form=DecisionForm(request.POST)
    if not form.is_valid():
        return HttpResponseForbidden("Invalid decision.")
    with transaction.atomic():
        item=get_object_or_404(Application.objects.select_for_update(),pk=pk)
        if not reviewable(request.user).filter(pk=pk).exists(): return HttpResponseForbidden()
        if item.status!="pending":
            return HttpResponseForbidden("Decision already recorded.")
        from .application_fees import fee_cleared,ApplicationFeeCheckout
        if ApplicationFeeCheckout.objects.filter(fee__application=item,status="pending").exists():
            return HttpResponse("Resolve the online application payment before recording an admissions decision.",status=409)
        if form.cleaned_data["decision"]=="accepted" and not fee_cleared(item):
            return HttpResponse("The application fee requires confirmed payment or an approved waiver.",status=409)
        from .admission_letters import capture_letter
        status=form.cleaned_data["decision"]
        try: snapshot=capture_letter(item,status)
        except ValidationError: return HttpResponse("The admissions letter template is invalid. Correct it before recording the decision.",status=400)
        item.status=status;item.decision_snapshot=snapshot
        item.save(update_fields=["status","decision_snapshot"])
        AuditEvent.objects.create(actor=request.user,action="admission_"+item.status,target=str(item.pk))
        notify(item.applicant,"admissions","Admissions decision available","Your application decision is available in your private admissions portal.",f"admission-decision:{item.pk}:{item.status}")
    return redirect("admission_review")

@login_required
@permission_required("academics.change_application",raise_exception=True)
@permission_required("academics.add_studentprofile",raise_exception=True)
@require_POST
def activate_student(request,pk):
    with transaction.atomic():
        item=get_object_or_404(Application.objects.select_for_update(),pk=pk,status="accepted")
        if not reviewable(request.user).filter(pk=pk).exists(): return HttpResponseForbidden()
        from .application_fees import fee_cleared
        if not fee_cleared(item): return HttpResponse("The application fee is unresolved.",status=409)
        user=get_user_model().objects.select_for_update().get(pk=item.applicant_id)
        if not user.is_active or user.is_staff or user.is_superuser:
            return HttpResponseForbidden("Applicant account requires review.")
        if StudentProfile.objects.filter(user=user).exists():
            return HttpResponseForbidden("Student profile already exists.")
        profile=StudentProfile.objects.create(user=user,program=item.program,campus=item.campus,student_number="S"+secrets.token_hex(10).upper(),admitted_on=timezone.localdate())
        AuditEvent.objects.create(actor=request.user,action="student_activated",target=str(profile.pk))
    return redirect("admission_review")

@login_required
def decision_letter(request,pk):
    item=get_object_or_404(Application,pk=pk,applicant=request.user,status__in=["accepted","rejected"])
    return render(request,"decision_letter.html",{"item":item,"letter":item.decision_snapshot})
