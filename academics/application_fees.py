import uuid
from decimal import Decimal
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models, transaction


class ApplicationFeePolicy(models.Model):
    program=models.OneToOneField("academics.Program",on_delete=models.PROTECT)
    enabled=models.BooleanField(default=False)
    online_enabled=models.BooleanField(default=False)
    amount=models.DecimalField(max_digits=8,decimal_places=2,default=0,validators=[MinValueValidator(0)])
    approval_reference=models.CharField(max_length=200,blank=True)
    instructions=models.TextField(blank=True,max_length=2000)
    def clean(self):
        if self.enabled and (self.amount<Decimal("1") or not self.approval_reference.strip() or not self.instructions.strip()):
            raise ValidationError("Enabled USD fees require an amount of at least 1.00, an approval reference and payment instructions.")


class ApplicationFee(models.Model):
    application=models.OneToOneField("academics.Application",on_delete=models.PROTECT,related_name="fee")
    amount=models.DecimalField(max_digits=8,decimal_places=2)
    currency=models.CharField(max_length=3,default="USD")
    online_enabled=models.BooleanField(default=False)
    approval_reference=models.CharField(max_length=200,blank=True)
    instructions=models.TextField(blank=True)
    status=models.CharField(max_length=16,default="due",choices=[("due","Payment due"),("paid","Payment confirmed"),("waived","Fee waived"),("not_required","No fee required")])
    created=models.DateTimeField(auto_now_add=True)


class ApplicationFeeClaim(models.Model):
    fee=models.ForeignKey(ApplicationFee,on_delete=models.PROTECT,related_name="claims")
    reference=models.CharField(max_length=200)
    created=models.DateTimeField(auto_now_add=True)
    status=models.CharField(max_length=16,default="pending",choices=[("pending","Pending review"),("confirmed","Confirmed"),("rejected","Rejected")])
    reviewed_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True)
    review_reason=models.TextField(blank=True,max_length=2000)
    reviewed_at=models.DateTimeField(null=True,blank=True)
    class Meta:
        constraints=[models.UniqueConstraint(fields=["fee"],condition=models.Q(status="pending"),name="one_pending_application_fee_claim")]


class ApplicationFeeResolution(models.Model):
    fee=models.OneToOneField(ApplicationFee,on_delete=models.PROTECT,related_name="resolution")
    claim=models.OneToOneField(ApplicationFeeClaim,on_delete=models.PROTECT,null=True,blank=True)
    kind=models.CharField(max_length=12,choices=[("payment","Payment"),("waiver","Waiver")])
    receipt_reference=models.CharField(max_length=200,unique=True,null=True,blank=True)
    reason=models.TextField(max_length=2000)
    actor=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,blank=True)
    created=models.DateTimeField(auto_now_add=True)


def capture_fee(application):
    policy=ApplicationFeePolicy.objects.select_for_update().filter(program_id=application.program_id).first()
    if policy and policy.enabled:
        policy.full_clean()
        return ApplicationFee.objects.create(application=application,amount=policy.amount,
            approval_reference=policy.approval_reference,instructions=policy.instructions,online_enabled=policy.online_enabled)
    return ApplicationFee.objects.create(application=application,amount=0,status="not_required")


def fee_cleared(application):
    # Pre-migration applications are grandfathered; current policies never back-charge them.
    return not ApplicationFee.objects.filter(application=application,status="due").exists()


class ApplicationFeeCheckout(models.Model):
    identifier=models.UUIDField(default=uuid.uuid4,unique=True,editable=False)
    fee=models.ForeignKey(ApplicationFee,on_delete=models.PROTECT,related_name="checkouts")
    created=models.DateTimeField(auto_now_add=True)
    session_id=models.CharField(max_length=255,unique=True,null=True,blank=True)
    payment_intent=models.CharField(max_length=255,blank=True)
    status=models.CharField(max_length=12,default="pending",choices=[("pending","Pending"),("paid","Paid"),("expired","Expired")])
    completed_at=models.DateTimeField(null=True,blank=True)
    class Meta:
        constraints=[models.UniqueConstraint(fields=["fee"],condition=models.Q(status="pending"),name="one_pending_application_checkout")]
