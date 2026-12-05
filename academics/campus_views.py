from decimal import Decimal
from datetime import date, datetime, time, timedelta
from django import forms
from django.contrib.auth.decorators import login_required,permission_required
from django.db import transaction,IntegrityError
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404,render,redirect
from django.utils import timezone
from django.views.decorators.http import require_POST
from .campus_operations import CampusTransfer,CampusBudget,CampusBudgetRequest,visible_campus_events
from .institutional_reporting import Campus
from .registrar import StudentProfile
from .operations import AuditEvent
from .services import CalendarEvent
from .notification_models import notify
from .views import visible_courses


class TransferForm(forms.Form):
    student=forms.ModelChoiceField(queryset=StudentProfile.objects.filter(status__in=["active","leave"]))
    destination=forms.ModelChoiceField(queryset=Campus.objects.filter(active=True))
    reason=forms.CharField(max_length=2000,widget=forms.Textarea)


class ReviewForm(forms.Form):
    decision=forms.ChoiceField(choices=[("approved","Approve"),("rejected","Reject")])
    reason=forms.CharField(max_length=2000,widget=forms.Textarea)


@login_required
def calendar(request):
    today = timezone.localdate()
    try:
        anchor = date.fromisoformat(request.GET.get("date", ""))
    except ValueError:
        anchor = today
    if not 1900 <= anchor.year <= 9998:
        anchor = today
    mode = request.GET.get("view", "week")
    if mode == "day":
        start = anchor
        end = start + timedelta(days=1)
    elif mode == "month":
        start = anchor.replace(day=1)
        end = (start + timedelta(days=32)).replace(day=1)
    else:
        mode = "week"
        start = anchor - timedelta(days=anchor.weekday())
        end = start + timedelta(days=7)

    lower = timezone.make_aware(datetime.combine(start, time.min))
    upper = timezone.make_aware(datetime.combine(end, time.min))
    period = Q(starts__lt=upper, ends__gt=lower)
    campus_events = visible_campus_events(request.user).filter(period).order_by("starts", "pk")[:1000]
    course_events = CalendarEvent.objects.filter(
        period, Q(course__isnull=True) | Q(course__in=visible_courses(request.user)), published=True,
    ).select_related("course").order_by("starts", "pk")[:1000]
    events = sorted([*campus_events, *course_events], key=lambda event: event.starts)
    days = []
    for offset in range((end - start).days):
        day = start + timedelta(days=offset)
        day_start = timezone.make_aware(datetime.combine(day, time.min))
        day_end = timezone.make_aware(datetime.combine(day + timedelta(days=1), time.min))
        days.append({"date": day, "events": [event for event in events if event.starts < day_end and event.ends > day_start]})
    return render(request, "campus_calendar.html", {
        "days": days, "anchor": anchor, "today": today, "mode": mode, "start": start,
        "last_day": end - timedelta(days=1), "previous": start - timedelta(days=1), "next": end,
        "offset_days": range(start.weekday()) if mode == "month" else (),
    })


@login_required
@permission_required("academics.view_campustransfer",raise_exception=True)
@permission_required("academics.view_studentprofile",raise_exception=True)
def transfers(request):
    form=TransferForm(request.POST if request.method=="POST" else None)
    if request.method=="POST":
        if not request.user.has_perm("academics.add_campustransfer"): return HttpResponse(status=403)
        if form.is_valid():
            with transaction.atomic():
                student=StudentProfile.objects.select_for_update().get(pk=form.cleaned_data["student"].pk)
                destination=Campus.objects.select_for_update().get(pk=form.cleaned_data["destination"].pk)
                if student.status not in {"active","leave"} or not destination.active or student.campus_id==destination.pk:
                    return HttpResponse("The student or destination is no longer eligible.",status=409)
                if student.user_id==request.user.pk: return HttpResponse("You cannot propose your own campus transfer.",status=403)
                if CampusTransfer.objects.filter(student=student,status="pending").exists():
                    return HttpResponse("A transfer is already awaiting review.",status=409)
                item=CampusTransfer.objects.create(student=student,source_id=student.campus_id,destination=destination,reason=form.cleaned_data["reason"],requested_by=request.user)
                AuditEvent.objects.create(actor=request.user,action="campus_transfer_requested",target=str(item.pk))
            return redirect("campus_transfers")
    return render(request,"campus_transfers.html",{"form":form,"items":CampusTransfer.objects.select_related("student","source","destination","requested_by").order_by("-pk")[:200],"review_form":ReviewForm()})


@login_required
@permission_required("academics.change_campustransfer",raise_exception=True)
@permission_required("academics.view_studentprofile",raise_exception=True)
@require_POST
def review_transfer(request,pk):
    form=ReviewForm(request.POST)
    if not form.is_valid(): return HttpResponse("A decision and reason are required.",status=400)
    student_id=get_object_or_404(CampusTransfer,pk=pk).student_id
    with transaction.atomic():
        student=StudentProfile.objects.select_for_update().get(pk=student_id)
        item=CampusTransfer.objects.select_for_update().get(pk=pk)
        if request.user.pk in {item.requested_by_id,student.user_id}: return HttpResponse("Independent review is required.",status=403)
        if item.status!="pending": return HttpResponse("The transfer has already been reviewed.",status=409)
        decision=form.cleaned_data["decision"]
        if decision=="approved":
            destination=Campus.objects.select_for_update().get(pk=item.destination_id)
            if not destination.active or student.status not in {"active","leave"} or student.campus_id!=item.source_id:
                return HttpResponse("The student or campus changed. Reject this request and prepare a new one.",status=409)
            student.campus=destination;student.save(update_fields=["campus"])
        item.status=decision;item.reviewed_by=request.user;item.reviewed_at=timezone.now();item.review_reason=form.cleaned_data["reason"]
        item.save(update_fields=["status","reviewed_by","reviewed_at","review_reason"])
        AuditEvent.objects.create(actor=request.user,action="campus_transfer_"+decision,target=str(item.pk))
        notify(student.user,"records","Campus transfer update","A campus transfer decision is available in your student records.",f"campus-transfer:{item.pk}")
    return redirect("campus_transfers")


class BudgetRequestForm(forms.Form):
    reference=forms.CharField(max_length=100)
    amount=forms.DecimalField(max_digits=12,decimal_places=2,min_value=Decimal("0.01"))
    purpose=forms.CharField(max_length=2000,widget=forms.Textarea)


@login_required
@permission_required("academics.view_campusbudget",raise_exception=True)
def budgets(request):
    return render(request,"campus_budgets.html",{"budgets":CampusBudget.objects.select_related("campus").order_by("-starts","pk")[:200]})


@login_required
@permission_required("academics.view_campusbudget",raise_exception=True)
@permission_required("academics.view_campusbudgetrequest",raise_exception=True)
def budget(request,pk):
    item=get_object_or_404(CampusBudget.objects.select_related("campus"),pk=pk)
    form=BudgetRequestForm(request.POST if request.method=="POST" else None)
    if request.method=="POST":
        if not request.user.has_perm("academics.add_campusbudgetrequest"): return HttpResponse(status=403)
        if form.is_valid():
            try:
                with transaction.atomic():
                    item=CampusBudget.objects.select_for_update().get(pk=pk)
                    if not item.enabled or not item.starts<=timezone.localdate()<=item.ends:
                        return HttpResponse("This budget is not open for commitments.",status=409)
                    if item.committed()+form.cleaned_data["amount"]>item.amount:
                        return HttpResponse("The request exceeds the uncommitted budget.",status=409)
                    claim=CampusBudgetRequest.objects.create(budget=item,requested_by=request.user,**form.cleaned_data)
                    AuditEvent.objects.create(actor=request.user,action="campus_budget_requested",target=str(claim.pk))
            except IntegrityError: return HttpResponse("This budget reference is already recorded.",status=409)
            return redirect("campus_budget",pk=pk)
    return render(request,"campus_budget.html",{"budget":item,"committed":item.committed(),"requests":item.requests.select_related("requested_by","reviewed_by").order_by("-pk")[:200],"form":form,"review_form":ReviewForm()})


@login_required
@permission_required("academics.view_campusbudget",raise_exception=True)
@permission_required("academics.change_campusbudgetrequest",raise_exception=True)
@require_POST
def review_budget_request(request,pk):
    form=ReviewForm(request.POST)
    if not form.is_valid(): return HttpResponse("A decision and reason are required.",status=400)
    budget_id=get_object_or_404(CampusBudgetRequest,pk=pk).budget_id
    with transaction.atomic():
        budget=CampusBudget.objects.select_for_update().get(pk=budget_id)
        item=CampusBudgetRequest.objects.select_for_update().get(pk=pk)
        if item.requested_by_id==request.user.pk: return HttpResponse("Independent review is required.",status=403)
        if item.status!="pending": return HttpResponse("This request was already reviewed.",status=409)
        if form.cleaned_data["decision"]=="approved" and (not budget.enabled or budget.committed()>budget.amount):
            return HttpResponse("The budget requires correction before approval.",status=409)
        item.status=form.cleaned_data["decision"];item.reviewed_by=request.user;item.reviewed_at=timezone.now();item.review_reason=form.cleaned_data["reason"]
        item.save(update_fields=["status","reviewed_by","reviewed_at","review_reason"])
        AuditEvent.objects.create(actor=request.user,action="campus_budget_"+item.status,target=str(item.pk))
    return redirect("campus_budget",pk=budget_id)
