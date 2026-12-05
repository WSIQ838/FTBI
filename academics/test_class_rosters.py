from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .class_rosters import ClassRoster
from .models import Course, Department, Enrollment, Program, Term
from .registrar import StudentProfile


@override_settings(FTBI_REQUIRE_STAFF_MFA=False)
class ClassRosterTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        today = timezone.localdate()
        accounts = get_user_model().objects
        cls.owner = accounts.create_superuser("roster-owner")
        cls.viewer = accounts.create_user("roster-viewer")
        cls.viewer.user_permissions.add(Permission.objects.get(codename="view_classroster"))
        cls.student = accounts.create_user("roster-student")
        department = Department.objects.create(name="Synthetic department")
        cls.program = Program.objects.create(department=department, name="Synthetic degree")
        cls.profile = StudentProfile.objects.create(
            user=cls.student, program=cls.program, student_number="ROSTER-01", admitted_on=today,
        )
        cls.term = Term.objects.create(name="Synthetic current period", starts=today, ends=today + timedelta(days=40))
        other = Term.objects.create(name="Synthetic next period", starts=today + timedelta(days=41), ends=today + timedelta(days=80))
        cls.first = Course.objects.create(code="ROST101", title="Synthetic foundations", term=cls.term, department=department, instructor=cls.owner)
        cls.second = Course.objects.create(code="ROST102", title="Synthetic seminar", term=cls.term, department=department, instructor=cls.owner)
        cls.outside = Course.objects.create(code="ROST201", title="Synthetic next term", term=other, department=department, instructor=cls.owner)

    def form_data(self, courses, name="Synthetic class"):
        return {
            "name": name, "courses": courses, "programs": [self.program.pk],
            "students": [self.profile.pk], "attendance": "session", "school_tags": "Evening, Evening, Seminar",
        }

    def test_multi_course_create_edit_and_archive(self):
        self.client.force_login(self.owner)
        create = reverse("class_roster_create", args=[self.term.pk, "multi"])
        response = self.client.post(create, self.form_data([self.first.pk, self.second.pk]))
        roster = ClassRoster.objects.get()
        detail = reverse("class_roster_detail", args=[roster.pk])
        self.assertRedirects(response, detail)
        self.assertEqual(set(roster.courses.all()), {self.first, self.second})
        self.assertEqual(list(roster.students.all()), [self.profile])
        self.assertEqual(list(roster.tags.values_list("name", flat=True)), ["Evening", "Seminar"])
        self.assertEqual(roster.attendance, "session")
        self.assertFalse(Enrollment.objects.exists())
        matches = self.client.get(reverse("class_roster_list"), {"q": "ROST101", "term": self.term.pk})
        self.assertContains(matches, "Synthetic class")
        edit = reverse("class_roster_edit", args=[roster.pk])
        self.assertRedirects(self.client.post(edit, self.form_data([self.first.pk, self.second.pk], "Renamed class")), detail)
        archive = reverse("class_roster_archive", args=[roster.pk])
        self.assertEqual(self.client.get(archive).status_code, 405)
        self.assertRedirects(self.client.post(archive), detail)
        self.assertNotContains(self.client.get(reverse("class_roster_list")), "Renamed class")
        self.assertContains(self.client.get(reverse("class_roster_list"), {"archived": "on"}), "Renamed class")

    def test_single_course_auto_name_and_cross_term_rejection(self):
        self.client.force_login(self.owner)
        create = reverse("class_roster_create", args=[self.term.pk, "single"])
        self.assertEqual(self.client.post(create, self.form_data(self.first.pk, name="")).status_code, 302)
        self.assertEqual(ClassRoster.objects.get().name, "ROST101 – Synthetic foundations")
        multi = reverse("class_roster_create", args=[self.term.pk, "multi"])
        self.assertContains(self.client.post(multi, self.form_data([self.first.pk])), "Select at least two courses.")
        invalid = self.client.post(multi, self.form_data([self.first.pk, self.outside.pk]))
        self.assertTrue(invalid.context["form"].has_error("courses"))
        self.assertEqual(ClassRoster.objects.count(), 1)

    def test_viewer_can_list_without_access_to_student_identities_or_mutations(self):
        roster = ClassRoster.objects.create(name="Protected names", term=self.term, kind="single")
        roster.courses.add(self.first)
        roster.students.add(self.profile)
        self.client.force_login(self.viewer)
        self.assertContains(self.client.get(reverse("class_roster_list")), "Protected names")
        detail = self.client.get(reverse("class_roster_detail", args=[roster.pk]))
        self.assertNotContains(detail, "ROSTER-01")
        self.assertNotContains(detail, "ROST101")
        self.assertEqual(self.client.post(reverse("class_roster_archive", args=[roster.pk])).status_code, 403)
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(reverse("class_roster_list")).status_code, 403)
