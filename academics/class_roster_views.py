from django import forms
from django.contrib.auth.decorators import login_required, permission_required
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .class_rosters import ClassRoster, ClassRosterTag
from .models import Course, Program, Term
from .registrar import StudentProfile


class RosterFilters(forms.Form):
    q = forms.CharField(required=False, max_length=150, label="Search")
    term = forms.ModelChoiceField(queryset=Term.objects.order_by("-starts", "pk"), required=False, label="College period")
    program = forms.ModelChoiceField(queryset=Program.objects.order_by("name", "pk"), required=False, label="Academic degrees")
    tag = forms.ModelChoiceField(queryset=ClassRosterTag.objects.all(), required=False, label="Tags")
    archived = forms.BooleanField(required=False, label="Include archived")


class RosterForm(forms.ModelForm):
    school_tags = forms.CharField(required=False, max_length=350, help_text="Separate tags with commas.")

    class Meta:
        model = ClassRoster
        fields = ["name", "courses", "programs", "students", "attendance"]
        labels = {"courses": "Available courses", "programs": "Program / levels"}
        widgets = {"attendance": forms.RadioSelect}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["courses"].queryset = Course.objects.filter(term=self.instance.term).order_by("code", "section")
        self.fields["students"].queryset = StudentProfile.objects.select_related("user").order_by("user__last_name", "student_number")
        self.fields["programs"].queryset = Program.objects.order_by("name", "pk")
        if self.instance.kind == ClassRoster.Kind.SINGLE:
            self.fields["name"].required = False
            self.fields["courses"] = forms.ModelChoiceField(
                queryset=self.fields["courses"].queryset, label="Course",
            )
            if self.instance.pk:
                self.initial["courses"] = self.instance.courses.values_list("pk", flat=True).first()
        if self.instance.pk:
            self.initial["school_tags"] = ", ".join(self.instance.tags.values_list("name", flat=True))

    def clean(self):
        data = super().clean()
        courses = data.get("courses")
        if courses is not None:
            if self.instance.kind == ClassRoster.Kind.SINGLE:
                data["courses"] = [courses]
                if not data.get("name"):
                    data["name"] = f"{courses.code} – {courses.title}"[:150]
            elif len(courses) < 2:
                self.add_error("courses", "Select at least two courses.")
        name = data.get("name")
        if name and ClassRoster.objects.filter(term=self.instance.term, name=name).exclude(pk=self.instance.pk).exists():
            self.add_error("name", "A roster with this name already exists in this period.")
        tags = sorted({tag.strip() for tag in data.get("school_tags", "").split(",") if tag.strip()})
        if any(len(tag) > 60 for tag in tags):
            self.add_error("school_tags", "Use at most 60 characters per tag.")
        data["tags"] = tags
        return data


@login_required
@permission_required("academics.view_classroster", raise_exception=True)
def roster_list(request):
    today = timezone.localdate()
    current_term = Term.objects.filter(starts__lte=today, ends__gte=today).order_by("-starts", "pk").first()
    query = request.GET.copy()
    if "term" not in query and current_term:
        query["term"] = current_term.pk
    filters = RosterFilters(query)
    rosters = ClassRoster.objects.select_related("term").prefetch_related("programs", "tags").annotate(
        student_count=Count("students", distinct=True), course_count=Count("courses", distinct=True),
    )
    if filters.is_valid():
        values = filters.cleaned_data
        if values["q"]:
            search = Q(name__icontains=values["q"])
            if request.user.has_perm("academics.view_course"):
                search |= Q(courses__title__icontains=values["q"]) | Q(courses__code__icontains=values["q"])
            rosters = rosters.filter(search).distinct()
        if values["program"]:
            rosters = rosters.filter(programs=values["program"])
        if values["tag"]:
            rosters = rosters.filter(tags=values["tag"])
        if not values["archived"]:
            rosters = rosters.filter(archived=False)
        term = values["term"]
    else:
        rosters = rosters.filter(archived=False)
        term = None
    if term:
        rosters = rosters.filter(term=term)

    creation_term = term or current_term
    query.pop("page", None)
    return render(request, "class_roster_list.html", {
        "filters": filters, "page": Paginator(rosters.order_by("name", "pk"), 25).get_page(request.GET.get("page")),
        "creation_term": creation_term, "page_query": query.urlencode(),
    })


@login_required
@permission_required("academics.view_classroster", raise_exception=True)
def roster_detail(request, pk):
    roster = get_object_or_404(ClassRoster.objects.select_related("term").prefetch_related("programs", "tags"), pk=pk)
    courses = roster.courses.order_by("code", "section") if request.user.has_perm("academics.view_course") else None
    students = roster.students.select_related("user", "program").order_by("user__last_name", "student_number") if request.user.has_perm("academics.view_studentprofile") else None
    return render(request, "class_roster_detail.html", {"roster": roster, "courses": courses, "students": students})


@login_required
@permission_required(("academics.view_classroster", "academics.add_classroster", "academics.view_course", "academics.view_program", "academics.view_studentprofile"), raise_exception=True)
def roster_create(request, term_pk, kind):
    if kind not in ClassRoster.Kind.values:
        raise Http404()
    term = get_object_or_404(Term, pk=term_pk)
    return edit_form(request, ClassRoster(term=term, kind=kind))


@login_required
@permission_required(("academics.view_classroster", "academics.change_classroster", "academics.view_course", "academics.view_program", "academics.view_studentprofile"), raise_exception=True)
def roster_edit(request, pk):
    return edit_form(request, get_object_or_404(ClassRoster.objects.select_related("term"), pk=pk, archived=False))


def edit_form(request, roster):
    creating = roster.pk is None
    form = RosterForm(request.POST if request.method == "POST" else None, instance=roster)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                if roster.pk:
                    get_object_or_404(ClassRoster.objects.select_for_update(), pk=roster.pk, archived=False)
                form.save()
                roster.tags.set(ClassRosterTag.objects.get_or_create(name=name)[0] for name in form.cleaned_data["tags"])
        except IntegrityError:
            form.add_error("name", "The roster could not be saved. Check the name and try again.")
        else:
            return redirect("class_roster_detail", pk=roster.pk)
    return render(request, "class_roster_form.html", {"roster": roster, "form": form, "creating": creating})


@login_required
@permission_required(("academics.view_classroster", "academics.change_classroster"), raise_exception=True)
@require_POST
def roster_archive(request, pk):
    with transaction.atomic():
        roster = get_object_or_404(ClassRoster.objects.select_for_update(), pk=pk)
        if not roster.archived:
            roster.archived = True
            roster.save(update_fields=["archived"])
    return redirect("class_roster_detail", pk=pk)
