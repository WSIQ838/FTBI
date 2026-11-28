import hashlib
import json
import secrets
from decimal import Decimal,ROUND_HALF_UP
from django.conf import settings
from django.core.exceptions import PermissionDenied,ValidationError
from django.db import models,transaction
from django.utils import timezone
from .registrar import StudentProfile
from .models import Enrollment,Program,Term
from .institutional_reporting import Campus,report_scope
from .operations import AuditEvent


class AnalyticsCohort(models.Model):
    owner=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    title=models.CharField(max_length=150)
    admitted_from=models.DateField()
    admitted_to=models.DateField()
    program=models.ForeignKey(Program,on_delete=models.PROTECT,null=True,blank=True)
    campus=models.ForeignKey(Campus,on_delete=models.PROTECT,null=True,blank=True)
    department_scope=models.JSONField(default=list)
    created=models.DateTimeField(auto_now_add=True)
    def save(self,*args,**kwargs):
        if self.pk: raise ValueError("Cohort definitions and membership are immutable.")
        super().save(*args,**kwargs)


class CohortMember(models.Model):
    cohort=models.ForeignKey(AnalyticsCohort,on_delete=models.PROTECT,related_name="members")
    student=models.ForeignKey(StudentProfile,on_delete=models.PROTECT)
    department_id_at_capture=models.PositiveBigIntegerField()
    program_id_at_capture=models.PositiveBigIntegerField()
    campus_id_at_capture=models.PositiveBigIntegerField(null=True)
    admitted_on=models.DateField()
    class Meta:
        constraints=[models.UniqueConstraint(fields=["cohort","student"],name="unique_analytics_cohort_member")]


class CohortSnapshot(models.Model):
    cohort=models.ForeignKey(AnalyticsCohort,on_delete=models.PROTECT,related_name="snapshots")
    term=models.ForeignKey(Term,on_delete=models.PROTECT)
    created_by=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    purpose=models.CharField(max_length=500)
    created=models.DateTimeField(auto_now_add=True)
    payload=models.JSONField()
    sha256=models.CharField(max_length=64)
    class Meta:
        permissions=[("review_cohort_snapshot","Independently review cohort snapshots")]
    def save(self,*args,**kwargs):
        if self.pk: raise ValueError("Cohort snapshots are immutable.")
        super().save(*args,**kwargs)


class CohortSnapshotReview(models.Model):
    snapshot=models.OneToOneField(CohortSnapshot,on_delete=models.PROTECT,related_name="review")
    reviewer=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.PROTECT)
    approved=models.BooleanField()
    reason=models.TextField(max_length=2000)
    created=models.DateTimeField(auto_now_add=True)


def allowed_scope(user):
    students=report_scope(user,"students");enrollments=report_scope(user,"enrollments")
    if students is None: return enrollments
    if enrollments is None: return students
    return sorted(set(students)&set(enrollments))


def cohort_access(user,cohort):
    if not user.has_perm("academics.view_analyticscohort"): raise PermissionDenied()
    scope=allowed_scope(user)
    if scope is not None:
        if not set(cohort.department_scope).issubset(scope): raise PermissionDenied("Cohort scope is no longer authorized.")
        if cohort.members.exclude(student__program__department_id__in=scope).exists():
            raise PermissionDenied("Current student department scope changed; institutional review is required.")
    if cohort.owner_id!=user.pk and not user.has_perm("academics.review_cohort_snapshot"):
        raise PermissionDenied("Cohorts are private to their owner and authorized reviewers.")


@transaction.atomic
def create_cohort(user,title,admitted_from,admitted_to,program=None,campus=None):
    if not user.has_perm("academics.add_analyticscohort"): raise PermissionDenied()
    scope=allowed_scope(user)
    if admitted_to<admitted_from or admitted_to>timezone.localdate(): raise ValidationError("Use an admission date range ending no later than today.")
    rows=StudentProfile.objects.filter(admitted_on__gte=admitted_from,admitted_on__lte=admitted_to).select_related("program").order_by("pk")
    if scope is not None: rows=rows.filter(program__department_id__in=scope)
    if program: rows=rows.filter(program=program)
    if campus: rows=rows.filter(campus=campus)
    members=list(rows[:10001])
    if not members or len(members)>10000: raise ValidationError("Select a nonempty cohort of at most 10,000 students.")
    cohort=AnalyticsCohort.objects.create(owner=user,title=title,admitted_from=admitted_from,admitted_to=admitted_to,program=program,campus=campus,
        department_scope=sorted({student.program.department_id for student in members}))
    CohortMember.objects.bulk_create([CohortMember(cohort=cohort,student=student,department_id_at_capture=student.program.department_id,
        program_id_at_capture=student.program_id,campus_id_at_capture=student.campus_id,admitted_on=student.admitted_on) for student in members])
    AuditEvent.objects.create(actor=user,action="analytics_cohort_created",target=str(cohort.pk))
    return cohort


def payload_digest(payload): return hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(",",":")).encode()).hexdigest()


@transaction.atomic
def capture_cohort(user,cohort,term,purpose):
    if not user.has_perm("academics.add_cohortsnapshot"): raise PermissionDenied()
    cohort=AnalyticsCohort.objects.select_for_update().get(pk=cohort.pk);cohort_access(user,cohort)
    if cohort.owner_id!=user.pk: raise PermissionDenied("Only the cohort owner can capture observations.")
    members=list(cohort.members.select_related("student").order_by("student_id"))
    ids=[item.student_id for item in members]
    profiles=list(StudentProfile.objects.select_for_update().filter(pk__in=ids).order_by("pk"))
    cohort_access(user,cohort)
    users=[profile.user_id for profile in profiles]
    enrolled=set(Enrollment.objects.filter(student_id__in=users,course__term=term,active=True).values_list("student_id",flat=True))
    graduated={profile.user_id for profile in profiles if profile.status=="graduated"}
    counts={status:sum(profile.status==status for profile in profiles) for status in ["active","leave","graduated","withdrawn"]}
    total=len(members)
    def percent(n): return str((Decimal(n)*100/Decimal(total)).quantize(Decimal("0.01"),rounding=ROUND_HALF_UP)) if total else "0.00"
    payload={"format":"ftbi-cohort-snapshot-v1","captured_at":timezone.now().isoformat(),"cohort":cohort.pk,"cohort_title":cohort.title,
        "membership_sha256":hashlib.sha256(json.dumps(ids).encode()).hexdigest(),"cohort_size":total,"term":{"id":term.pk,"name":term.name},
        "counts":counts|{"enrolled_in_term":len(enrolled),"enrolled_or_graduated":len(enrolled|graduated)},
        "rates":{"enrolled_in_term_percent":percent(len(enrolled)),"graduated_status_percent":percent(len(graduated)),"enrolled_or_graduated_percent":percent(len(enrolled|graduated))},
        "definitions":"Fixed members selected by admission dates and program/campus at cohort creation. Current profile status and currently active enrollment in the selected term are observed at capture time. Graduated means recorded student status, not independent credential validation. Denominator is all frozen cohort members; no exclusions. These are operational observations, not retroactive census or accredited retention/completion rates."}
    item=CohortSnapshot.objects.create(cohort=cohort,term=term,created_by=user,purpose=purpose,payload=payload,sha256=payload_digest(payload))
    AuditEvent.objects.create(actor=user,action="cohort_snapshot_created",target=str(item.pk))
    return item


def snapshot_access(user,item):
    if not user.has_perm("academics.view_cohortsnapshot"): raise PermissionDenied()
    cohort_access(user,item.cohort)
    if not secrets.compare_digest(item.sha256,payload_digest(item.payload)): raise ValidationError("Snapshot integrity mismatch.")


@transaction.atomic
def review_cohort_snapshot(user,item,approved,reason):
    item=CohortSnapshot.objects.select_for_update().select_related("cohort").get(pk=item.pk);snapshot_access(user,item)
    if not user.has_perm("academics.review_cohort_snapshot") or item.created_by_id==user.pk: raise PermissionDenied("A separate authorized reviewer is required.")
    if not reason.strip() or len(reason)>2000: raise ValidationError("Enter a review reason of at most 2000 characters.")
    existing=CohortSnapshotReview.objects.filter(snapshot=item).first()
    if existing:
        if existing.approved!=approved: raise ValidationError("This snapshot already has a different review outcome.")
        return existing
    review=CohortSnapshotReview.objects.create(snapshot=item,reviewer=user,approved=approved,reason=reason)
    AuditEvent.objects.create(actor=user,action="cohort_snapshot_approved" if approved else "cohort_snapshot_rejected",target=str(item.pk))
    return review
