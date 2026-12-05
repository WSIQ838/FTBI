from datetime import datetime, timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .campus_operations import CampusEvent
from .institutional_reporting import Campus
from .models import Course, Department, Term
from .services import CalendarEvent


class CampusCalendarViewTests(TestCase):
    def test_date_ranges_keep_calendar_visibility(self):
        users = get_user_model().objects
        student = users.create_user("calendar-student")
        owner = users.create_superuser("calendar-owner")
        campus = Campus.objects.create(code="CAL", name="Synthetic campus")
        starts = timezone.make_aware(datetime(2026, 12, 4, 12))
        day = starts.date()
        department = Department.objects.create(name="Synthetic department")
        term = Term.objects.create(name="Synthetic term", starts=day, ends=day + timedelta(days=7))
        course = Course.objects.create(code="CAL101", title="Synthetic course", department=department, term=term, instructor=owner)
        CampusEvent.objects.create(campus=campus, title="Public campus event", starts=starts, ends=starts + timedelta(hours=1), published=True)
        CampusEvent.objects.create(campus=campus, title="Unpublished event", starts=starts, ends=starts + timedelta(hours=1))
        CalendarEvent.objects.create(title="Accessible event", starts=starts, ends=starts + timedelta(hours=2), published=True)
        CalendarEvent.objects.create(title="Private course event", course=course, starts=starts, ends=starts + timedelta(hours=1), published=True)
        url = reverse("campus_calendar")
        self.client.force_login(student)
        for mode, size in [("day", 1), ("week", 7), ("month", 31)]:
            response = self.client.get(url, {"view": mode, "date": day.isoformat()})
            self.assertEqual(len(response.context["days"]), size)
            self.assertContains(response, "Accessible event")
            self.assertNotContains(response, "Private course event")
            self.assertNotContains(response, "Public campus event")
        self.client.force_login(owner)
        response = self.client.get(url, {"view": "day", "date": day.isoformat()})
        self.assertContains(response, "Public campus event")
        self.assertNotContains(response, "Unpublished event")
        other_day = self.client.get(url, {"view": "day", "date": "2026-12-05"})
        self.assertNotContains(other_day, "Public campus event")
        invalid = self.client.get(url, {"view": "invalid", "date": "9999-12-31"})
        self.assertEqual(invalid.context["mode"], "week")
        self.assertEqual(invalid.context["anchor"], timezone.localdate())

    def test_owner_schedule_links_preserve_the_selected_term(self):
        owner = get_user_model().objects.create_superuser("schedule-owner")
        today = timezone.localdate()
        term = Term.objects.create(name="Schedule term", starts=today, ends=today + timedelta(days=4))
        campus = Campus.objects.create(code="SCH", name="Synthetic schedule campus")
        begins = timezone.now() + timedelta(days=1)
        CampusEvent.objects.create(campus=campus, title="Tomorrow event", starts=begins, ends=begins + timedelta(minutes=15), published=True)
        self.client.force_login(owner)
        response = self.client.get(reverse("dashboard"), {"agenda": "next", "term": term.pk})
        data = response.context["staff_overview"]
        self.assertEqual(data["agenda_day"], today + timedelta(days=1))
        self.assertEqual([event.title for event in data["day_events"]], ["Tomorrow event"])
        self.assertEqual(data["selected_term"], term)
        self.assertContains(response, f"?agenda=past&amp;term={term.pk}")
