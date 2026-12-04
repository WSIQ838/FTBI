from django.db import models
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator,MaxValueValidator


class CourseRepeatPolicy(models.Model):
    program=models.ForeignKey("academics.Program",on_delete=models.PROTECT)
    course_code=models.CharField(max_length=30)
    enabled=models.BooleanField(default=False)
    maximum_attempts=models.PositiveSmallIntegerField(default=3,validators=[MinValueValidator(1),MaxValueValidator(20)])
    block_after_credit=models.BooleanField(default=True)
    approval_reference=models.CharField(max_length=200)
    class Meta:
        constraints=[models.UniqueConstraint(fields=["program","course_code"],name="unique_program_repeat_policy")]
    def clean(self):
        if self.enabled and not self.approval_reference.strip(): raise ValidationError("Enabled repeat rules need institutional approval.")


def policy_for(profile,course):
    return CourseRepeatPolicy.objects.filter(program=profile.program,course_code=course.code,enabled=True).first()


def policy_snapshot(policy):
    if not policy: return []
    return [{"kind":"repeat_policy","id":policy.pk,"program":policy.program_id,"course_code":policy.course_code,
        "maximum_attempts":policy.maximum_attempts,"block_after_credit":policy.block_after_credit,"approval_reference":policy.approval_reference}]


def repeat_allowed(profile,course):
    from .models import Enrollment,Submission
    from .quizzes import Attempt
    from .services import FinalGrade
    from .operations import TransferCredit
    from .prerequisite_exceptions import approved_snapshot
    policy=policy_for(profile,course)
    if not policy: return True
    try: policy.full_clean()
    except ValidationError: return False
    if approved_snapshot(profile,course,policy_snapshot(policy),"repeat"): return True
    previous=FinalGrade.objects.filter(student=profile,course__code=course.code).exclude(course=course)
    # Count each distinct section once: current enrollment, recorded final grade or actual submitted work.
    course_ids=set(previous.values_list("course_id",flat=True))
    course_ids.update(Enrollment.objects.filter(student=profile.user,course__code=course.code,active=True).exclude(course=course).values_list("course_id",flat=True))
    course_ids.update(Submission.objects.filter(student=profile.user,assignment__course__code=course.code).exclude(assignment__course=course).values_list("assignment__course_id",flat=True))
    course_ids.update(Attempt.objects.filter(student=profile.user,quiz__course__code=course.code).exclude(quiz__course=course).values_list("quiz__course_id",flat=True))
    if len(course_ids)>=policy.maximum_attempts: return False
    if policy.block_after_credit:
        if previous.filter(released=True,credits_earned__gt=0).exists(): return False
        if TransferCredit.objects.filter(student=profile,approved=True,equivalent_code=course.code,credits__gt=0).exists(): return False
    return True
