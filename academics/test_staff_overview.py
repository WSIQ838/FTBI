from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .admissions_support import ApplicationReviewer
from .billing import issue_invoice
from .campus_operations import CampusEvent
from .institutional_reporting import Campus
from .models import Course, Department, Program, Term
from .payments import PaymentRequest
from .registrar import Application, StudentProfile
from .services import LedgerEntry


@override_settings(FTBI_REQUIRE_STAFF_MFA=False)
class StaffOverviewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.staff = users.create_user("overview-staff", is_staff=True)
        cls.student = users.create_user("overview-student")
        cls.teacher = users.create_user("overview-teacher")
        cls.other_staff = users.create_user("overview-reviewer", is_staff=True)
        cls.today = timezone.localdate()
        cls.department = Department.objects.create(name="Synthetic dashboard department")
        cls.program = Program.objects.create(department=cls.department, name="Synthetic overview program")
        cls.profile = StudentProfile.objects.create(
            user=cls.student, program=cls.program, student_number="OV-1", admitted_on=cls.today,
        )

    def grant(self, user, *codes):
        permissions = Permission.objects.filter(content_type__app_label="academics", codename__in=codes)
        user.user_permissions.add(*permissions)

    def dashboard(self, user):
        self.client.force_login(user)
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.status_code, 200)
        return response.context["staff_overview"]

    def test_student_keeps_personal_dashboard(self):
        self.grant(self.student, "view_course")
        self.assertIsNone(self.dashboard(self.student))

    def test_staff_flag_alone_does_not_expose_counts_or_other_campuses(self):
        own = Campus.objects.create(code="HOME", name="Synthetic home campus")
        other = Campus.objects.create(code="OTHER", name="Synthetic other campus")
        today = timezone.now()
        term = Term.objects.create(name="Synthetic term", starts=self.today, ends=self.today)
        Course.objects.create(
            code="SCOPE101", title="Synthetic course", department=self.department, campus=own,
            term=term, instructor=self.staff, published=True,
        )
        visible = CampusEvent.objects.create(
            campus=own, title="Open academic event", starts=today, ends=today+timedelta(hours=1), published=True,
        )
        for campus, title, starts, published in [
            (own, "Unpublished event", today, False),
            (own, "Past event", today-timedelta(days=1), True),
            (other, "Other campus event", today, True),
        ]:
            CampusEvent.objects.create(
                campus=campus, title=title, starts=starts, ends=starts+timedelta(hours=1), published=published,
            )

        overview = self.dashboard(self.staff)
        self.assertIsNone(overview["term"])
        self.assertEqual(overview["terms"], [])
        self.assertEqual(overview["metrics"], [])
        self.assertEqual(overview["finance"], [])
        self.assertEqual(overview["shortcuts"], [{"label": "Workspaces", "url": reverse("workspaces")}])
        self.assertEqual(list(overview["events"]), [visible])

    def test_staff_metrics_follow_term_permissions_and_admissions_assignment(self):
        self.grant(self.staff, "view_term", "view_course", "view_studentprofile", "change_application")
        current = Term.objects.create(name="Current cycle", starts=self.today, ends=self.today+timedelta(days=60))
        past = Term.objects.create(
            name="Prior cycle", starts=self.today-timedelta(days=60), ends=self.today-timedelta(days=1),
        )
        for code, term in [("CUR1", current), ("CUR2", current), ("OLD1", past)]:
            Course.objects.create(
                code=code, title=code, department=self.department, term=term, instructor=self.teacher,
            )
        Application.objects.create(applicant=self.student, program=self.program, statement="Synthetic request")
        assigned = Application.objects.create(
            applicant=self.teacher, program=self.program, statement="Synthetic assigned request",
        )
        ApplicationReviewer.objects.create(application=assigned, reviewer=self.other_staff, assigned_by=self.other_staff)
        overview = self.dashboard(self.staff)
        self.assertEqual(overview["term"], current)
        self.assertEqual(
            {metric["label"]: metric["value"] for metric in overview["metrics"]},
            {"Course sections": 2, "Assigned instructors": 1, "Active students": 1, "Applications to review": 1},
        )
        sections = self.client.get(overview["metrics"][0]["url"])
        self.assertContains(sections, "CUR1")
        self.assertNotContains(sections, "OLD1")
        self.assertEqual(self.client.get(overview["metrics"][2]["url"]).status_code, 200)
        changed = self.client.get(reverse("dashboard"), {"term": past.pk})
        selected = changed.context["staff_overview"]
        self.assertContains(changed, f'<option value="{past.pk}" selected>Prior cycle</option>', html=True)
        self.assertEqual(selected["term"], past)
        self.assertEqual(selected["metrics"][0]["value"], 1)
        self.assertEqual(selected["metrics"][2:], overview["metrics"][2:])
        self.assertContains(self.client.get(selected["metrics"][0]["url"]), "OLD1")

        invalid = self.client.get(reverse("dashboard"), {"term": "not-a-term"})
        self.assertEqual(invalid.context["staff_overview"]["term"], current)
        self.assertIsNone(invalid.context["staff_overview"]["selected_term"])

        self.grant(self.other_staff, "view_course")
        self.client.force_login(self.other_staff)
        restricted = self.client.get(reverse("dashboard"), {"term": past.pk})
        self.assertNotContains(restricted, 'id="staff-term"')
        self.assertEqual(restricted.context["staff_overview"]["metrics"][0]["value"], 3)

    def test_finance_cards_use_released_ledger_and_manual_queue(self):
        self.grant(self.staff, "view_invoice", "view_paymentrequest", "view_ledgerentry")
        issue_invoice(self.profile, "Synthetic invoice", Decimal("90.00"), self.today, "overview:invoice")
        PaymentRequest.objects.create(student=self.profile, amount=Decimal("20.00"), reference="manual-test")
        PaymentRequest.objects.create(student=self.profile, amount=Decimal("10.00"), reference="stripe:synthetic-test")
        LedgerEntry.objects.create(
            student=self.profile, description="Synthetic draft", amount=600, posted=self.today, released=False,
        )
        overview = self.dashboard(self.staff)
        self.assertEqual(
            {metric["label"]: metric["value"] for metric in overview["finance"]},
            {"Invoices issued": 1, "Manual payments to review": 1, "Net released ledger balance": Decimal("90.00")},
        )
        self.assertEqual(overview["finance"][2]["currency"], "USD")
        self.assertEqual(self.client.get(overview["finance"][2]["url"]).status_code, 200)

    def test_action_shortcuts_require_the_destination_permissions(self):
        self.grant(self.staff, "view_course", "view_invoice", "change_transcriptrequest")
        self.assertEqual(
            self.dashboard(self.staff)["shortcuts"],
            [{"label": "Workspaces", "url": reverse("workspaces")}],
        )
        self.grant(
            self.staff, "add_campusevent", "add_course", "add_studentprofile", "add_invoice",
            "add_issuedtranscript",
        )
        expected = {
            "Add campus event": reverse("admin:academics_campusevent_add"),
            "Create course": reverse("admin:academics_course_add"),
            "Add student record": reverse("admin:academics_studentprofile_add"),
            "Issue invoice": reverse("new_invoice"),
            "Transcript issuance": reverse("transcript_queue"),
        }
        actions = self.dashboard(self.staff)["shortcuts"]
        self.assertEqual({item["label"]: item["url"] for item in actions}, expected)
        for url in expected.values():
            self.assertEqual(self.client.get(url).status_code, 200)
