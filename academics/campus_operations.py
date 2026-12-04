from decimal import Decimal
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Sum,Q


class CampusEvent(models.Model):
    campus=models.ForeignKey("academics.Campus",on_delete=models.PROTECT)
    title=models.CharField(max_length=200)
    starts=models.DateTimeField()
    ends=models.DateTimeField()
    location=models.CharField(max_length=200,blank=True)
    published=models.BooleanField(default=False)
    def clean(self):
        if self.starts and self.ends and self.ends<=self.starts: raise ValidationError("The event must end after it starts.")


class CampusTransfer(models.Model):
    student=models.ForeignKey("academics.StudentProfile",on_delete=models.PROTECT)
    source=models.ForeignKey("academics.Campus",on_delete=models.PROTECT,null=True,blank=True,related_name="outbound_transfers")
    destination=models.ForeignKey("academics.Campus",on_delete=models.PROTECT,related_name="inbound_transfers")
    reason=models.TextField(max_length=2000)
    requested_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="campus_transfers_requested")
    created=models.DateTimeField(auto_now_add=True)
    status=models.CharField(max_length=12,default="pending",choices=[("pending","Pending"),("approved","Approved"),("rejected","Rejected")])
    reviewed_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,related_name="campus_transfers_reviewed")
    reviewed_at=models.DateTimeField(null=True)
    review_reason=models.TextField(max_length=2000,blank=True)
    class Meta:
        constraints=[models.UniqueConstraint(fields=["student"],condition=Q(status="pending"),name="one_pending_campus_transfer")]


class CampusBudget(models.Model):
    campus=models.ForeignKey("academics.Campus",on_delete=models.PROTECT)
    name=models.CharField(max_length=150)
    starts=models.DateField()
    ends=models.DateField()
    amount=models.DecimalField(max_digits=12,decimal_places=2,validators=[MinValueValidator(0)])
    approval_reference=models.CharField(max_length=200)
    enabled=models.BooleanField(default=False)
    class Meta:
        constraints=[models.UniqueConstraint(fields=["campus","name"],name="unique_campus_budget_name")]
    def committed(self):
        return self.requests.filter(status__in=["pending","approved"]).aggregate(total=Sum("amount"))["total"] or Decimal("0")
    def clean(self):
        if self.starts and self.ends and self.ends<self.starts: raise ValidationError("Budget dates are invalid.")
        if self.enabled and not self.approval_reference.strip(): raise ValidationError("An enabled budget needs institutional approval.")
        if self.pk and self.amount is not None and self.amount<self.committed(): raise ValidationError("The budget cannot be reduced below pending and approved commitments.")
    def __str__(self): return f"{self.campus} / {self.name}"


class CampusBudgetRequest(models.Model):
    budget=models.ForeignKey(CampusBudget,on_delete=models.PROTECT,related_name="requests")
    reference=models.CharField(max_length=100)
    amount=models.DecimalField(max_digits=12,decimal_places=2,validators=[MinValueValidator(Decimal("0.01"))])
    purpose=models.TextField(max_length=2000)
    requested_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="campus_budget_requests")
    created=models.DateTimeField(auto_now_add=True)
    status=models.CharField(max_length=12,default="pending",choices=[("pending","Pending"),("approved","Approved"),("rejected","Rejected")])
    reviewed_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,related_name="campus_budget_reviews")
    reviewed_at=models.DateTimeField(null=True)
    review_reason=models.TextField(blank=True,max_length=2000)
    class Meta:
        constraints=[models.UniqueConstraint(fields=["budget","reference"],name="unique_campus_budget_request")]


def visible_campus_events(user):
    from .institutional_reporting import Campus
    from .registrar import StudentProfile
    from .views import visible_courses
    campuses=Campus.objects.filter(active=True)
    if not user.has_perm("academics.view_campusevent"):
        own=StudentProfile.objects.filter(user=user,status__in=["active","leave"]).values("campus_id")
        teaching_or_enrolled=visible_courses(user).values("campus_id")
        campuses=campuses.filter(Q(pk__in=own)|Q(pk__in=teaching_or_enrolled))
    return CampusEvent.objects.filter(campus__in=campuses,published=True).select_related("campus")
