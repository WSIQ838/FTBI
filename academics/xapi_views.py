from django import forms
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render, redirect
from .learning import CourseCertificate
from .operations import AuditEvent
from .xapi import XAPIStatement, configuration, queue_completion


class ConsentForm(forms.Form):
    consent = forms.BooleanField(label="I consent to sharing this completion record with the named learning-record service under the policy shown above.")


@login_required
def completion_sharing(request):
    try: config = configuration()
    except ValidationError: config = None
    form = ConsentForm(request.POST if request.method == "POST" else None)
    if request.method == "POST":
        try: certificate_pk = int(request.POST.get("certificate", ""))
        except ValueError: return HttpResponse("Invalid certificate.", status=400)
        certificate = get_object_or_404(CourseCertificate, pk=certificate_pk, student=request.user)
        if request.POST.get("action") == "cancel":
            with transaction.atomic():
                row = get_object_or_404(XAPIStatement.objects.select_for_update(), certificate=certificate)
                # Any prior attempt may already have stored a remote copy despite no acknowledgement.
                if row.status != "queued" or row.attempts:
                    return HttpResponse("This record may already be stored remotely. Contact records support for an LRS correction or privacy request.", status=409)
                row.status = "cancelled"
                row.save(update_fields=["status"])
                AuditEvent.objects.create(actor=request.user, action="xapi_completion_cancelled", target=str(row.identifier))
            return redirect("completion_sharing")
        if not config: return HttpResponse("Completion sharing is unavailable.", status=503)
        if form.is_valid():
            queue_completion(certificate, request.user)
            return redirect("completion_sharing")
    certificates = CourseCertificate.objects.filter(student=request.user).select_related("course", "xapistatement").order_by("-issued")[:200]
    return render(request, "completion_sharing.html", {"certificates": certificates, "config": config, "policy": settings.FTBI_XAPI_POLICY_TEXT if config else "", "form": form})
