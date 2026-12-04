from django import forms
from django.contrib.auth.decorators import login_required,permission_required
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import render,redirect,get_object_or_404
from django.utils import timezone
from django.views.decorators.http import require_POST
from .prerequisite_exceptions import PrerequisiteException,exception_snapshot
from .registrar import StudentProfile
from .models import Course
from .operations import AuditEvent
from .notification_models import notify


class ExceptionForm(forms.Form):
    scope=forms.ChoiceField(choices=PrerequisiteException._meta.get_field("scope").choices)
    student=forms.ModelChoiceField(queryset=StudentProfile.objects.filter(status="active"))
    course=forms.ModelChoiceField(queryset=Course.objects.filter(published=True))
    starts=forms.DateField(widget=forms.DateInput(attrs={"type":"date"}))
    ends=forms.DateField(widget=forms.DateInput(attrs={"type":"date"}))
    approval_reference=forms.CharField(max_length=200)
    reason=forms.CharField(max_length=2000,widget=forms.Textarea)
    def clean(self):
        data=super().clean();start=data.get("starts");end=data.get("ends");course=data.get("course")
        if start and end and (end<start or end<timezone.localdate() or (end-start).days>366):
            raise forms.ValidationError("Use a valid period of at most 366 days that has not expired.")
        if course and end and end>course.term.ends: raise forms.ValidationError("The exception cannot extend beyond the course term.")
        return data


class DecisionForm(forms.Form):
    decision=forms.ChoiceField(choices=[("approved","Approve"),("rejected","Reject"),("revoked","Revoke")])
    reason=forms.CharField(max_length=2000,widget=forms.Textarea)


@login_required
@permission_required("academics.view_prerequisiteexception",raise_exception=True)
@permission_required("academics.view_studentprofile",raise_exception=True)
def exceptions(request):
    form=ExceptionForm(request.POST if request.method=="POST" else None)
    if request.method=="POST":
        if not request.user.has_perm("academics.add_prerequisiteexception"): return HttpResponse(status=403)
        if form.is_valid():
            with transaction.atomic():
                student=StudentProfile.objects.select_for_update().get(pk=form.cleaned_data["student"].pk)
                course=Course.objects.get(pk=form.cleaned_data["course"].pk)
                if student.user_id==request.user.pk: return HttpResponse("You cannot propose your own exception.",status=403)
                if student.status!="active" or not course.published: return HttpResponse("The student or course is no longer eligible.",status=409)
                rules=exception_snapshot(student,course,form.cleaned_data["scope"])
                if not rules: return HttpResponse("There is no enabled rule of the selected kind to waive.",status=409)
                if PrerequisiteException.objects.filter(student=student,course=course,scope=form.cleaned_data["scope"],status="pending").exists():
                    return HttpResponse("An exception is already awaiting review.",status=409)
                data={key:form.cleaned_data[key] for key in ["scope","starts","ends","approval_reference","reason"]}
                item=PrerequisiteException.objects.create(student=student,course=course,requested_by=request.user,rule_snapshot=rules,**data)
                AuditEvent.objects.create(actor=request.user,action="prerequisite_exception_requested",target=str(item.pk))
            return redirect("prerequisite_exceptions")
    items=PrerequisiteException.objects.select_related("student","course","requested_by").order_by("-pk")[:200]
    return render(request,"prerequisite_exceptions.html",{"form":form,"items":items})


@login_required
@permission_required("academics.change_prerequisiteexception",raise_exception=True)
@permission_required("academics.view_studentprofile",raise_exception=True)
@require_POST
def review(request,pk):
    form=DecisionForm(request.POST)
    if not form.is_valid(): return HttpResponse("A decision and reason are required.",status=400)
    student_id=get_object_or_404(PrerequisiteException,pk=pk).student_id
    with transaction.atomic():
        student=StudentProfile.objects.select_for_update().get(pk=student_id)
        item=PrerequisiteException.objects.select_for_update().get(pk=pk)
        decision=form.cleaned_data["decision"]
        if student.user_id==request.user.pk: return HttpResponse("You cannot review your own exception.",status=403)
        if decision=="revoked":
            if item.status!="approved": return HttpResponse("Only approved exceptions can be revoked.",status=409)
            item.status="revoked";item.revoked_by=request.user;item.revoked_at=timezone.now();item.revocation_reason=form.cleaned_data["reason"]
        else:
            if item.requested_by_id==request.user.pk: return HttpResponse("Independent review is required.",status=403)
            if item.status!="pending": return HttpResponse("This exception was already reviewed.",status=409)
            if decision=="approved" and (student.status!="active" or item.ends<timezone.localdate() or not item.course.published or item.ends>item.course.term.ends or item.rule_snapshot!=exception_snapshot(student,item.course,item.scope)):
                return HttpResponse("The student, course, dates or rules changed. Reject this request and prepare a new one.",status=409)
            item.status=decision;item.reviewed_by=request.user;item.reviewed_at=timezone.now();item.review_reason=form.cleaned_data["reason"]
        item.save()
        AuditEvent.objects.create(actor=request.user,action="prerequisite_exception_"+decision,target=str(item.pk))
        notify(student.user,"records","Registration exception update","A prerequisite exception decision is available in your student record.",f"prerequisite-exception:{item.pk}:{decision}")
    return redirect("prerequisite_exceptions")
