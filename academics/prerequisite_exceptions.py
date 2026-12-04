from django.conf import settings
from django.db import models
from django.utils import timezone


class PrerequisiteException(models.Model):
    scope=models.CharField(max_length=16,default="prerequisite",choices=[("prerequisite","Prerequisite/corequisite rules"),("repeat","Repeat-course policy")])
    student=models.ForeignKey("academics.StudentProfile",on_delete=models.PROTECT)
    course=models.ForeignKey("academics.Course",on_delete=models.PROTECT)
    starts=models.DateField()
    ends=models.DateField()
    approval_reference=models.CharField(max_length=200)
    reason=models.TextField(max_length=2000)
    rule_snapshot=models.JSONField(default=list)
    requested_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,related_name="prerequisite_exceptions_requested")
    created=models.DateTimeField(auto_now_add=True)
    status=models.CharField(max_length=12,default="pending",choices=[("pending","Pending"),("approved","Approved"),("rejected","Rejected"),("revoked","Revoked")])
    reviewed_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,related_name="prerequisite_exceptions_reviewed")
    reviewed_at=models.DateTimeField(null=True)
    review_reason=models.TextField(blank=True,max_length=2000)
    revoked_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT,null=True,related_name="prerequisite_exceptions_revoked")
    revoked_at=models.DateTimeField(null=True)
    revocation_reason=models.TextField(blank=True,max_length=2000)
    class Meta:
        constraints=[models.UniqueConstraint(fields=["student","course","scope"],condition=models.Q(status="pending"),name="one_pending_prerequisite_exception")]


def snapshot_rules(rules):
    return [{"id":rule.pk,"code":rule.required_code,"kind":rule.kind,"group":rule.group,
             "minimum_points":str(rule.minimum_points) if rule.minimum_points is not None else None} for rule in sorted(rules,key=lambda item:item.pk)]


def approved_snapshot(profile,course,snapshot,scope):
    today=timezone.localdate()
    if not snapshot: return None
    for item in PrerequisiteException.objects.filter(student=profile,course=course,scope=scope,status="approved",starts__lte=today,ends__gte=today).order_by("-pk"):
        if item.rule_snapshot==snapshot: return item
    return None


def approved_exception(profile,course,rules):
    return approved_snapshot(profile,course,snapshot_rules(rules),"prerequisite")


def exception_snapshot(profile,course,scope):
    if scope=="repeat":
        from .repeat_rules import policy_for,policy_snapshot
        return policy_snapshot(policy_for(profile,course))
    return snapshot_rules(list(course.prerequisites.all()))
