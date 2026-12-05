"""Permission-scoped aggregates and actions for the staff dashboard."""

from datetime import timedelta

from django.db.models import Count, Sum
from django.urls import reverse
from django.utils import timezone

from .admissions_support import reviewable
from .billing import Invoice
from .campus_operations import visible_campus_events
from .class_rosters import ClassRoster
from .models import Course, Term
from .payments import PaymentRequest
from .registrar import StudentProfile
from .services import LedgerEntry


def staff_overview(user, period="", agenda="now"):
    if not user.is_staff:
        return None

    today = timezone.localdate()
    agenda = agenda if agenda in {"past", "next"} else "now"
    agenda_day = today + timedelta(days={"past": -1, "now": 0, "next": 1}[agenda])
    term_url = None
    term = None
    terms = []
    selected_term = None
    if user.has_perm("academics.view_term"):
        terms = list(Term.objects.order_by("-starts", "pk"))
        selected_term = next((item for item in terms if str(item.pk) == period), None)
        term = selected_term or next((item for item in terms if item.starts <= today <= item.ends), None)
        term_url = reverse("admin:academics_term_changelist")

    metrics = []
    if user.is_superuser and user.has_perm("academics.view_classroster"):
        rosters = ClassRoster.objects.filter(archived=False)
        term_query = {"term": term.pk} if term else None
        if term:
            rosters = rosters.filter(term=term)
        metrics.append({
            "label": "Classes", "value": rosters.count(), "url": reverse("class_roster_list", query=term_query),
        })
    if user.has_perm("academics.view_course"):
        courses = Course.objects.filter(term=term) if term else Course.objects.all()
        counts = courses.aggregate(sections=Count("pk"), instructors=Count("instructor", distinct=True))
        course_list = reverse(
            "admin:academics_course_changelist",
            query={"term__id__exact": term.pk} if term else None,
        )
        metrics.extend([
            {"label": "Course sections", "value": counts["sections"], "url": course_list},
            {"label": "Assigned instructors", "value": counts["instructors"], "url": course_list},
        ])
    if user.has_perm("academics.view_studentprofile"):
        metrics.append({
            "label": "Active students",
            "value": StudentProfile.objects.filter(status="active").count(),
            "url": reverse("admin:academics_studentprofile_changelist", query={"status__exact": "active"}),
        })
    if user.has_perm("academics.change_application"):
        metrics.append({
            "key": "admissions",
            "label": "Applications to review",
            "value": reviewable(user).filter(status="pending").count(),
            "url": reverse("admission_review"),
        })

    finance = []
    if user.has_perm("academics.view_invoice"):
        finance.append({"label": "Invoices issued", "value": Invoice.objects.count(), "url": reverse("finance")})
    if user.has_perms(("academics.view_invoice", "academics.view_paymentrequest")):
        pending = PaymentRequest.objects.filter(status="pending").exclude(reference__startswith="stripe:")
        finance.append({
            "label": "Manual payments to review",
            "value": pending.count(),
            "url": reverse("finance"),
        })
    if user.has_perm("academics.view_ledgerentry"):
        finance.append({
            "label": "Net released ledger balance",
            "value": LedgerEntry.objects.filter(released=True).aggregate(balance=Sum("amount", default=0))["balance"],
            "url": reverse("admin:academics_ledgerentry_changelist", query={"released__exact": 1}),
            "currency": "USD",
        })

    shortcut_routes = (
        ("Add campus event", "admin:academics_campusevent_add", ("academics.add_campusevent",)),
        ("Create course", "admin:academics_course_add", ("academics.add_course",)),
        ("Add student record", "admin:academics_studentprofile_add", ("academics.add_studentprofile",)),
        ("Issue invoice", "new_invoice", ("academics.add_invoice",)),
        (
            "Transcript issuance", "transcript_queue",
            ("academics.change_transcriptrequest", "academics.add_issuedtranscript"),
        ),
    )
    shortcuts = [
        {"label": label, "url": reverse(route)}
        for label, route, permissions in shortcut_routes if user.has_perms(permissions)
    ]
    events = visible_campus_events(user)
    return {
        "term": term,
        "terms": terms,
        "selected_term": selected_term,
        "term_url": term_url,
        "metrics": metrics,
        "events": events.filter(ends__gte=timezone.now()).order_by("starts", "pk")[:5],
        "agenda_mode": agenda,
        "agenda_day": agenda_day,
        "day_events": events.filter(starts__date__lte=agenda_day, ends__date__gte=agenda_day).order_by("starts", "pk")[:8] if user.is_superuser else [],
        "agenda_url": reverse("campus_calendar"),
        "finance": finance,
        "shortcuts": shortcuts or [{"label": "Workspaces", "url": reverse("workspaces")}],
    }
