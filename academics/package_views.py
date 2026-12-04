import json
from django import forms
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.http import JsonResponse,HttpResponse
from django.shortcuts import get_object_or_404,render,redirect
from .models import Course
from .course_package import export_course,import_course
from .media_package import export_media_package,read_media_package,import_media_package,PACKAGE_LIMIT,UnavailableLearningTool


@login_required
def export_media(request,pk):
    course=get_object_or_404(Course,pk=pk,instructor=request.user)
    try: payload=export_media_package(course)
    except ValidationError: return HttpResponse("Course files failed export validation.",status=409)
    response=HttpResponse(payload,content_type="application/zip")
    response["Content-Disposition"]=f'attachment; filename="course-{pk}.zip"'
    response["Cache-Control"]="private, no-store"
    response["X-Content-Type-Options"]="nosniff"
    return response


@login_required
def export_package(request,pk):
    course=get_object_or_404(Course,pk=pk,instructor=request.user)
    response=JsonResponse(export_course(course))
    response["Content-Disposition"]=f'attachment; filename="course-{pk}.json"'
    response["Cache-Control"]="private, no-store"
    return response


class PackageForm(forms.Form):
    shift_days=forms.IntegerField(min_value=-365,max_value=365,initial=0,required=False,help_text="Shift assignment/quiz deadlines and calendar dates by this many days.")
    file=forms.FileField(help_text="FTBI course JSON (2 MB) or teaching-file ZIP (23 MB). Student records are never imported.")
    def clean_file(self):
        file=self.cleaned_data["file"]
        if file.size>PACKAGE_LIMIT: raise forms.ValidationError("Package exceeds 23 MB.")
        payload=file.read(PACKAGE_LIMIT+1)
        self.media_package=None
        if payload.startswith(b"PK"):
            self.media_package=read_media_package(payload)
        else:
            if len(payload)>2*1024*1024: raise forms.ValidationError("JSON package exceeds 2 MB.")
            try: self.package=json.loads(payload)
            except (ValueError,UnicodeError,RecursionError): raise forms.ValidationError("Upload valid UTF-8 JSON or an FTBI ZIP archive.")
        return file


@login_required
def import_package(request,pk):
    course=get_object_or_404(Course,pk=pk,instructor=request.user)
    form=PackageForm(request.POST if request.method=="POST" else None,request.FILES if request.method=="POST" else None)
    if request.method=="POST" and form.is_valid():
        try:
            if form.media_package is not None:
                import_media_package(course,form.media_package,request.user,shift_days=form.cleaned_data["shift_days"] or 0)
            else:
                import_course(course,form.package,request.user,shift_days=form.cleaned_data["shift_days"] or 0)
            return redirect("faculty",pk=pk)
        except UnavailableLearningTool as error:
            form.add_error("file",error)
        except (ValidationError,ValueError,TypeError,KeyError,IntegrityError,RecursionError):
            form.add_error("file","Invalid package or nonempty target. Nothing was imported. Check fields, references, rubric points and prerequisite cycles.")
    return render(request,"package_import.html",{"form":form,"course":course})
