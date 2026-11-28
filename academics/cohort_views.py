import csv
from decimal import Decimal,ROUND_HALF_UP
from django import forms
from django.contrib.auth.decorators import login_required,permission_required
from django.core.exceptions import ValidationError,PermissionDenied
from django.http import HttpResponse
from django.shortcuts import render,redirect,get_object_or_404
from django.views.decorators.http import require_POST
from .models import Program,Term
from .institutional_reporting import Campus
from .cohort_analytics import AnalyticsCohort,CohortSnapshot,CohortSnapshotReview,allowed_scope,cohort_access,create_cohort,capture_cohort,snapshot_access,review_cohort_snapshot
from .operations import AuditEvent


class CohortForm(forms.Form):
    title=forms.CharField(max_length=150)
    admitted_from=forms.DateField(widget=forms.DateInput(attrs={"type":"date"}))
    admitted_to=forms.DateField(widget=forms.DateInput(attrs={"type":"date"}))
    program=forms.ModelChoiceField(queryset=Program.objects.none(),required=False)
    campus=forms.ModelChoiceField(queryset=Campus.objects.all(),required=False)
    def __init__(self,user,*args,**kwargs):
        super().__init__(*args,**kwargs);scope=allowed_scope(user)
        self.fields["program"].queryset=Program.objects.filter(department_id__in=scope) if scope is not None else Program.objects.all()


@login_required
@permission_required("academics.view_analyticscohort",raise_exception=True)
def cohorts(request):
    form=CohortForm(request.user,request.POST if request.method=="POST" else None)
    if request.method=="POST" and form.is_valid():
        try: item=create_cohort(request.user,**form.cleaned_data)
        except ValidationError as error: form.add_error(None,error)
        else: return redirect("analytics_cohort",pk=item.pk)
    rows=AnalyticsCohort.objects.order_by("-pk")
    if not request.user.has_perm("academics.review_cohort_snapshot"): rows=rows.filter(owner=request.user)
    permitted=[]
    for item in rows[:200]:
        try: cohort_access(request.user,item)
        except PermissionDenied: continue
        permitted.append(item)
    return render(request,"analytics_cohorts.html",{"form":form,"cohorts":permitted})


class CaptureForm(forms.Form):
    term=forms.ModelChoiceField(queryset=Term.objects.all())
    purpose=forms.CharField(max_length=500)


class ScenarioForm(forms.Form):
    continuing_percent=forms.DecimalField(max_digits=5,decimal_places=2,min_value=0,max_value=100,label="Assumed continuing share (%)")
    new_entrants=forms.IntegerField(min_value=0,max_value=100000,label="Assumed new entrants")


@login_required
def cohort(request,pk):
    item=get_object_or_404(AnalyticsCohort,pk=pk);cohort_access(request.user,item)
    form=CaptureForm(request.POST if request.method=="POST" and request.POST.get("action")=="capture" else None)
    scenario=ScenarioForm(request.POST if request.method=="POST" and request.POST.get("action")=="scenario" else None)
    projected=None
    if request.method=="POST" and request.POST.get("action")=="capture" and form.is_valid():
        try: snapshot=capture_cohort(request.user,item,**form.cleaned_data)
        except ValidationError as error: form.add_error(None,error)
        else: return redirect("cohort_snapshot",pk=snapshot.pk)
    if request.method=="POST" and request.POST.get("action")=="scenario" and scenario.is_valid():
        projected=int((Decimal(item.members.count())*scenario.cleaned_data["continuing_percent"]/100).quantize(Decimal("1"),rounding=ROUND_HALF_UP))+scenario.cleaned_data["new_entrants"]
    return render(request,"analytics_cohort.html",{"cohort":item,"member_count":item.members.count(),"form":form,"scenario":scenario,"projected":projected,"snapshots":item.snapshots.select_related("term","review").order_by("-pk")[:100]})


@login_required
def snapshot(request,pk):
    item=get_object_or_404(CohortSnapshot.objects.select_related("cohort"),pk=pk)
    try: snapshot_access(request.user,item)
    except ValidationError: return HttpResponse("Snapshot integrity check failed.",status=409)
    review=CohortSnapshotReview.objects.filter(snapshot=item).first()
    if request.GET.get("format")=="csv":
        if not review or not review.approved: raise PermissionDenied("Independent approval is required before export.")
        response=HttpResponse(content_type="text/csv; charset=utf-8");response["Content-Disposition"]='attachment; filename="cohort-snapshot.csv"'
        writer=csv.writer(response);writer.writerow(["Metric","Value"])
        writer.writerow(["Cohort size",item.payload["cohort_size"]])
        for key,value in item.payload["counts"].items(): writer.writerow([key,value])
        for key,value in item.payload["rates"].items(): writer.writerow([key,value])
        writer.writerow(["Captured at",item.payload["captured_at"]]);writer.writerow(["Definitions",item.payload["definitions"]])
        AuditEvent.objects.create(actor=request.user,action="cohort_snapshot_exported",target=str(item.pk))
        return response
    labels={"active":"Active student status","leave":"On leave","graduated":"Recorded as graduated","withdrawn":"Withdrawn","enrolled_in_term":"Enrolled in selected term","enrolled_or_graduated":"Enrolled or recorded as graduated"}
    counts=[(labels[key],value) for key,value in item.payload["counts"].items()]
    rates=[(labels[key.removesuffix("_percent").replace("graduated_status","graduated")],value) for key,value in item.payload["rates"].items()]
    return render(request,"cohort_snapshot.html",{"snapshot":item,"review":review,"counts":counts,"rates":rates})


@login_required
@permission_required("academics.review_cohort_snapshot",raise_exception=True)
@require_POST
def review(request,pk):
    class ReviewForm(forms.Form):
        decision=forms.ChoiceField(choices=[("approve","Approve"),("reject","Reject")])
        reason=forms.CharField(max_length=2000)
    form=ReviewForm(request.POST)
    if not form.is_valid(): return HttpResponse("Enter a decision and reason.",status=400)
    item=get_object_or_404(CohortSnapshot,pk=pk)
    try: review_cohort_snapshot(request.user,item,form.cleaned_data["decision"]=="approve",form.cleaned_data["reason"])
    except ValidationError: return HttpResponse("The snapshot could not be reviewed. Check its integrity and prior decision.",status=409)
    return redirect("cohort_snapshot",pk=pk)
