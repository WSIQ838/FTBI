from django.contrib import admin
from django.db import transaction
from django.core.exceptions import PermissionDenied
from .models import Department, Program, Term, Course, Enrollment, Lesson, Assignment, Submission
# Only superusers have access by default. Delegate model permissions carefully.
for model in [Department, Program, Term, Course, Enrollment, Lesson, Assignment, Submission]:
    admin.site.register(model)
admin.site.site_header = "FTBI Administration"

from .registrar import StudentProfile, RegistrationWindow, Application
for model in [StudentProfile, RegistrationWindow]:
    admin.site.register(model)

@admin.register(Application)
class ApplicationAdmin(admin.ModelAdmin):
    def get_readonly_fields(self,request,obj=None):
        if obj and obj.status!="pending":
            return tuple(field.name for field in self.model._meta.fields)
        return ("status","decision_snapshot","applicant","program") if obj else ("status","decision_snapshot")
    def has_delete_permission(self,request,obj=None):
        # Deletion would remove the record behind a private decision letter.
        return False
    def save_model(self,request,obj,form,change):
        with transaction.atomic():
            if obj.pk:
                current=Application.objects.select_for_update().get(pk=obj.pk)
                if current.status!="pending": raise PermissionDenied("A decided application cannot be changed here.")
                obj.status=current.status;obj.decision_snapshot=current.decision_snapshot
                obj.applicant_id=current.applicant_id;obj.program_id=current.program_id
            else:
                obj.status="pending";obj.decision_snapshot={}
            super().save_model(request,obj,form,change)

from .services import FinalGrade, Attendance, Announcement, CalendarEvent, LedgerEntry, AdvisingNote, Practicum, LearningOutcome, LibraryResource
for model in [FinalGrade, Attendance, Announcement, CalendarEvent, LedgerEntry, AdvisingNote, Practicum, LearningOutcome, LibraryResource]:
    admin.site.register(model)

from .quizzes import Quiz, Question, Attempt
admin.site.register(Quiz)

class AssessmentRecordAdmin(admin.ModelAdmin):
    """Use the locked, scoped authoring/grading routes for assessment writes."""
    def has_add_permission(self,request): return False
    def has_change_permission(self,request,obj=None): return False
    def has_delete_permission(self,request,obj=None): return False

admin.site.register(Question, AssessmentRecordAdmin)
admin.site.register(Attempt, AssessmentRecordAdmin)

from .degree import DegreeRequirement, GraduationApplication
admin.site.register(DegreeRequirement)
admin.site.register(GraduationApplication)

from .gradebook import GradeCategory, AssignmentWeight
admin.site.register(GradeCategory)
admin.site.register(AssignmentWeight)

from .operations import FinancialAidAward, TransferCredit, TranscriptRequest, Message, AuditEvent
for model in [FinancialAidAward, TransferCredit, TranscriptRequest]:
    admin.site.register(model)
@admin.register(AuditEvent)
class AuditAdmin(admin.ModelAdmin):
    list_display=("created","actor","action","target")
    def has_add_permission(self,request): return False
    def has_change_permission(self,request,obj=None): return False
    def has_delete_permission(self,request,obj=None): return False

from .transcripts import IssuedTranscript
@admin.register(IssuedTranscript)
class IssuedTranscriptAdmin(admin.ModelAdmin):
    list_display=('identifier','issued_at','issued_by')
    def has_add_permission(self,request): return False
    def has_change_permission(self,request,obj=None): return False
    def has_delete_permission(self,request,obj=None): return False

from .payments import PaymentRequest
@admin.register(PaymentRequest)
class PaymentRequestAdmin(admin.ModelAdmin):
    list_display=("student","amount","status","created")
    def has_change_permission(self,request,obj=None):
        return False
    def has_delete_permission(self,request,obj=None): return False
    def has_add_permission(self,request): return False
    def get_readonly_fields(self,request,obj=None):
        return ("student","amount","reference","created")

from .discussions import Discussion, DiscussionReply
admin.site.register(Discussion)
admin.site.register(DiscussionReply)

from .prerequisites import Prerequisite, WaitlistEntry
admin.site.register(Prerequisite)
admin.site.register(WaitlistEntry)

from .evaluations import EvaluationWindow, CourseEvaluation
admin.site.register(EvaluationWindow)
admin.site.register(CourseEvaluation)

from .timing import QuizPolicy
admin.site.register(QuizPolicy, AssessmentRecordAdmin)

from .identity_models import IdentityLink
admin.site.register(IdentityLink)

from .advising import AdvisorAssignment
from .diplomas import IssuedDiploma
admin.site.register(AdvisorAssignment)
@admin.register(IssuedDiploma)
class IssuedDiplomaAdmin(admin.ModelAdmin):
    def has_add_permission(self,request): return False
    def has_change_permission(self,request,obj=None): return False
    def has_delete_permission(self,request,obj=None): return False

from .exam_extensions import ExamAccommodation
admin.site.register(ExamAccommodation)

from .billing import TuitionSchedule,Invoice,PaymentAllocation,PaymentPlan,Installment
admin.site.register(TuitionSchedule)
for model in [Invoice,PaymentAllocation,PaymentPlan,Installment]:
    admin.site.register(model,AssessmentRecordAdmin)

admin.site.unregister(LedgerEntry)
@admin.register(LedgerEntry)
class LedgerAdmin(admin.ModelAdmin):
    def has_change_permission(self,request,obj=None):
        if obj and (hasattr(obj,"invoice") or hasattr(obj,"payment_record") or hasattr(obj,"payment_adjustment") or hasattr(obj,"scholarship_credit") or hasattr(obj,"scholarship_reversal")): return False
        return super().has_change_permission(request,obj)
    def has_delete_permission(self,request,obj=None): return False

from .account_security import AccountSecurity,AccountSession,SecurityIncident,AccountControlEvent
from .notification_models import DurableNotification
for model in [AccountSecurity,AccountSession,AccountControlEvent]:
    admin.site.register(model,AssessmentRecordAdmin)
@admin.register(DurableNotification)
class NotificationAdmin(AssessmentRecordAdmin):
    list_display=("user","category","created","email_status","email_attempts")
    list_filter=("email_status","category")
    actions=["retry_failed"]
    def has_retry_permission(self,request): return request.user.has_perm("academics.change_durablenotification")
    @admin.action(description="Retry failed email delivery",permissions=["retry"])
    def retry_failed(self,request,queryset):
        from django.utils import timezone
        count=queryset.filter(email_status="failed").update(email_status="pending",email_attempts=0,next_attempt=timezone.now())
        AuditEvent.objects.create(actor=request.user,action="notification_retry_requested",target=str(count))
@admin.register(SecurityIncident)
class SecurityIncidentAdmin(admin.ModelAdmin):
    list_display=("title","severity","status","owner","updated")
    list_filter=("severity","status")
    def has_delete_permission(self,request,obj=None): return False

from .ai_governance import AIConfiguration,AIUsage,KnowledgeDocument
admin.site.register(AIConfiguration,AssessmentRecordAdmin)
admin.site.register(AIUsage,AssessmentRecordAdmin)
@admin.register(KnowledgeDocument)
class KnowledgeDocumentAdmin(admin.ModelAdmin):
    list_display=("title","audience","approved","updated")
    list_filter=("audience","approved")
    search_fields=("title","body")

from .student_records import WithdrawalWindow,WithdrawalRequest,WithdrawalAppeal,GradingScale,StandingPolicy,AcademicStanding,EmergencyContact,StudentStatusRecord,EnrollmentVerification
for model in [WithdrawalWindow,GradingScale,StandingPolicy]: admin.site.register(model)
for model in [WithdrawalRequest,WithdrawalAppeal,AcademicStanding,StudentStatusRecord,EnrollmentVerification]: admin.site.register(model,AssessmentRecordAdmin)
admin.site.register(EmergencyContact)
admin.site.unregister(StudentProfile)
@admin.register(StudentProfile)
class StudentProfileAdmin(admin.ModelAdmin):
    list_display=("student_number","user","program","status","registration_hold")
    def get_readonly_fields(self,request,obj=None):
        return ("campus",) if obj else ()
    def save_model(self,request,obj,form,change):
        with transaction.atomic():
            if obj.pk:
                current=StudentProfile.objects.select_for_update().get(pk=obj.pk)
                obj.campus_id=current.campus_id
            obj._status_actor=request.user
            super().save_model(request,obj,form,change)

from .documents import PrivateDocument,StorageQuota
admin.site.register(StorageQuota)
@admin.register(PrivateDocument)
class InstitutionalDocumentAdmin(admin.ModelAdmin):
    list_display=("title","published","owner")
    fields=("title","owner","kind","published")
    readonly_fields=("title","owner","kind")
    def get_queryset(self,request): return super().get_queryset(request).filter(kind="institution")
    def has_add_permission(self,request): return False
    def has_delete_permission(self,request,obj=None): return False
    def has_change_permission(self,request,obj=None): return request.user.has_perms(["academics.change_privatedocument","academics.change_libraryresource"])

from .credentials import CredentialTemplate,CredentialArtifact,CredentialRevocation,CredentialReplacement
admin.site.register(CredentialTemplate)
for model in [CredentialArtifact,CredentialRevocation,CredentialReplacement]:
    admin.site.register(model,AssessmentRecordAdmin)

from .finance_adjustments import PaymentAdjustment,AllocationReduction,PaymentDispute,FinancialHoldPolicy,FinancialHold
admin.site.register(FinancialHoldPolicy)
for model in [PaymentAdjustment,AllocationReduction,PaymentDispute,FinancialHold]: admin.site.register(model,AssessmentRecordAdmin)

from .scholarships import ScholarshipFund,ScholarshipApplication,ScholarshipAward,ScholarshipEvent
admin.site.register(ScholarshipFund)
for model in [ScholarshipApplication,ScholarshipAward,ScholarshipEvent]: admin.site.register(model,AssessmentRecordAdmin)
admin.site.unregister(FinancialAidAward)
@admin.register(FinancialAidAward)
class FinancialAidAdmin(admin.ModelAdmin):
    def has_change_permission(self,request,obj=None):
        if obj and hasattr(obj,"scholarship_award"): return False
        return super().has_change_permission(request,obj)
    def has_delete_permission(self,request,obj=None): return False

from .institutional_reporting import Campus,DeanAssignment,InstitutionalReport,ReportSnapshot,ReportReview
admin.site.register(Campus)
admin.site.register(DeanAssignment)
for model in [InstitutionalReport,ReportSnapshot,ReportReview]: admin.site.register(model,AssessmentRecordAdmin)

from .governance import InstitutionPolicy,PolicyRevision,PolicyReview,PolicyWithdrawal,PolicyAcknowledgment,DemographicCollection
admin.site.register(InstitutionPolicy)
admin.site.register(DemographicCollection)
for model in [PolicyRevision,PolicyReview,PolicyWithdrawal,PolicyAcknowledgment]: admin.site.register(model,AssessmentRecordAdmin)

from .monitoring import OperationAlert
admin.site.register(OperationAlert,AssessmentRecordAdmin)

from .file_retention import FileRetentionPolicy,DocumentPreservationHold,FileRetentionBatch
admin.site.register(FileRetentionPolicy)
for model in [DocumentPreservationHold,FileRetentionBatch]: admin.site.register(model,AssessmentRecordAdmin)

from .passkeys import PasskeyDevice
admin.site.register(PasskeyDevice,AssessmentRecordAdmin)

from .application_fees import ApplicationFeePolicy,ApplicationFee,ApplicationFeeClaim,ApplicationFeeResolution
admin.site.register(ApplicationFeePolicy)
for model in [ApplicationFee,ApplicationFeeClaim,ApplicationFeeResolution]: admin.site.register(model,AssessmentRecordAdmin)

from .campus_operations import CampusEvent,CampusTransfer,CampusBudget,CampusBudgetRequest
admin.site.register(CampusEvent)
for model in [CampusTransfer,CampusBudgetRequest]: admin.site.register(model,AssessmentRecordAdmin)
@admin.register(CampusBudget)
class CampusBudgetAdmin(admin.ModelAdmin):
    def has_delete_permission(self,request,obj=None): return False
    def get_readonly_fields(self,request,obj=None):
        return ("campus","name","starts","ends") if obj and obj.requests.exists() else ()
    def save_model(self,request,obj,form,change):
        with transaction.atomic():
            if obj.pk:
                current=CampusBudget.objects.select_for_update().get(pk=obj.pk)
                if obj.amount<current.committed(): raise PermissionDenied("Budget commitments changed. Reload and review the budget.")
                if current.requests.exists():
                    for field in ["campus_id","name","starts","ends"]: setattr(obj,field,getattr(current,field))
            super().save_model(request,obj,form,change)

from .prerequisite_exceptions import PrerequisiteException
admin.site.register(PrerequisiteException,AssessmentRecordAdmin)

from .transcript_delivery import TranscriptDelivery
admin.site.register(TranscriptDelivery,AssessmentRecordAdmin)

from .application_fees import ApplicationFeeCheckout
admin.site.register(ApplicationFeeCheckout,AssessmentRecordAdmin)

from .repeat_rules import CourseRepeatPolicy
admin.site.register(CourseRepeatPolicy)

from .cohort_analytics import AnalyticsCohort,CohortMember,CohortSnapshot,CohortSnapshotReview
for model in [AnalyticsCohort,CohortMember,CohortSnapshot,CohortSnapshotReview]: admin.site.register(model,AssessmentRecordAdmin)

from .trusted_devices import TrustedBrowser
admin.site.register(TrustedBrowser,AssessmentRecordAdmin)

from .external_audit import AuditExport
admin.site.register(AuditExport,AssessmentRecordAdmin)

from .sms import SMSDelivery
admin.site.register(SMSDelivery,AssessmentRecordAdmin)

from .lti import LTITool,LTIResource,LTILoginRequest
admin.site.register(LTITool)
for model in [LTIResource,LTILoginRequest]: admin.site.register(model,AssessmentRecordAdmin)
