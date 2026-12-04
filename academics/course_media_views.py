import hashlib
from django import forms
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, render, redirect
from django.utils.http import content_disposition_header
from .models import Course, Lesson
from .course_media import CourseMedia, COURSE_LIMIT, validate_file
from .attachment_views import AttachmentForm
from .learning import module_open
from .operations import AuditEvent
from .views import visible_courses


@login_required
def teaching_files(request, pk):
    course = get_object_or_404(visible_courses(request.user), pk=pk)
    teaching = course.instructor_id == request.user.pk
    class UploadForm(AttachmentForm):
        title = forms.CharField(max_length=200)
        lesson = forms.ModelChoiceField(queryset=Lesson.objects.filter(course=course), required=False)
    form = UploadForm(request.POST if request.method == "POST" else None, request.FILES if request.method == "POST" else None)
    if request.method == "POST":
        if not teaching:
            raise Http404()
        with transaction.atomic():
            course = get_object_or_404(Course.objects.select_for_update(), pk=pk, instructor=request.user)
            if request.POST.get("action") in {"publish", "hide", "delete"}:
                try: media_pk = int(request.POST.get("file_id", ""))
                except ValueError: raise Http404()
                media = get_object_or_404(CourseMedia, pk=media_pk, course=course)
                action = request.POST["action"]
                if action == "delete":
                    media.delete()
                else:
                    if action == "publish":
                        try:
                            media.full_clean()
                            validate_file(media.original_name, bytes(media.data))
                        except ValidationError:
                            return HttpResponse("File cannot be published: validation or scanning failed.", status=409)
                    media.published = action == "publish"
                    media.save(update_fields=["published"])
                AuditEvent.objects.create(actor=request.user, action="teaching_file_" + action, target=str(pk))
                return redirect("teaching_files", pk=pk)
            if form.is_valid():
                total = course.teaching_files.aggregate(total=Sum("size"))["total"] or 0
                if course.teaching_files.count() >= 100 or total + len(form.payload) > COURSE_LIMIT:
                    form.add_error("file", "Course limit: 100 files and 20 MB total.")
                else:
                    media = CourseMedia(course=course, lesson=form.cleaned_data["lesson"], title=form.cleaned_data["title"],
                        original_name=form.cleaned_data["file"].name, data=form.payload, size=len(form.payload),
                        sha256=hashlib.sha256(form.payload).hexdigest())
                    try: media.full_clean()
                    except ValidationError: form.add_error("file", "Invalid file metadata or lesson.")
                    else:
                        media.save()
                        AuditEvent.objects.create(actor=request.user, action="teaching_file_uploaded", target=str(pk))
                        return redirect("teaching_files", pk=pk)
    rows = course.teaching_files.select_related("lesson__module").defer("data").order_by("pk")
    if not teaching:
        rows = [row for row in rows.filter(published=True) if not row.lesson_id or module_open(row.lesson.module, request.user)]
    return render(request, "teaching_files.html", {"course": course, "files": rows, "teaching": teaching, "form": form})


@login_required
def download_teaching_file(request, pk):
    media = get_object_or_404(CourseMedia.objects.select_related("course", "lesson__module"), pk=pk)
    if not visible_courses(request.user).filter(pk=media.course_id).exists(): raise Http404()
    if media.course.instructor_id != request.user.pk and (not media.published or media.lesson_id and not module_open(media.lesson.module, request.user)):
        raise Http404()
    try: media.full_clean()
    except ValidationError: return HttpResponse("File integrity check failed.", status=503)
    response = HttpResponse(bytes(media.data), content_type="application/octet-stream")
    response["Content-Disposition"] = content_disposition_header(True, media.original_name)
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return response
