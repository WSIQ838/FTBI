"""Optional xAPI 1.0.3 completion statements; never an inbound grading API."""
import base64
import hashlib
import hmac
import json
import uuid
from datetime import timedelta
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.utils import timezone
from .learning import CourseCertificate
from .operations import AuditEvent


class XAPIStatement(models.Model):
    identifier = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    certificate = models.OneToOneField(CourseCertificate, on_delete=models.PROTECT)
    payload = models.JSONField()
    payload_digest = models.CharField(max_length=64)
    destination_digest = models.CharField(max_length=64)
    policy_reference = models.CharField(max_length=200)
    consented_at = models.DateTimeField(default=timezone.now)
    status = models.CharField(max_length=16, default="queued", choices=[("queued", "Queued"), ("delivered", "Accepted by LRS"), ("failed", "Review required"), ("cancelled", "Cancelled before sending")])
    attempts = models.PositiveIntegerField(default=0)
    next_attempt = models.DateTimeField(default=timezone.now)
    delivered_at = models.DateTimeField(null=True)
    last_error = models.CharField(max_length=80, blank=True)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def configuration():
    endpoint = settings.FTBI_XAPI_ENDPOINT
    origin = settings.FTBI_XAPI_ORIGIN
    try:
        for value in [endpoint, origin]:
            parsed = urlsplit(value)
            if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment or any(ord(c) < 33 or ord(c) == 127 for c in value):
                raise ValueError()
        if urlsplit(origin).path or not endpoint.endswith("/statements"): raise ValueError()
    except ValueError: raise ValidationError("Approved HTTPS xAPI addresses are required.") from None
    if not settings.FTBI_XAPI_ENABLED or not settings.FTBI_XAPI_USERNAME or ":" in settings.FTBI_XAPI_USERNAME or not settings.FTBI_XAPI_PASSWORD or len(settings.FTBI_XAPI_SUBJECT_KEY) < 32 or not 1 <= len(settings.FTBI_XAPI_APPROVAL_REFERENCE.strip()) <= 200 or not 20 <= len(settings.FTBI_XAPI_POLICY_TEXT) <= 4000:
        raise ValidationError("Approved xAPI credentials, policy and subject key are required.")
    return {"endpoint": endpoint, "origin": origin, "account": settings.FTBI_XAPI_USERNAME,
        "policy": settings.FTBI_XAPI_APPROVAL_REFERENCE, "policy_text": settings.FTBI_XAPI_POLICY_TEXT,
        "key_digest": hashlib.sha256(settings.FTBI_XAPI_SUBJECT_KEY.encode()).hexdigest()}


def fingerprint(config): return hashlib.sha256(canonical(config)).hexdigest()


@transaction.atomic
def queue_completion(certificate, actor):
    certificate = CourseCertificate.objects.select_for_update().get(pk=certificate.pk, student=actor)
    existing = XAPIStatement.objects.filter(certificate=certificate).first()
    if existing: return existing
    config = configuration()
    row = XAPIStatement(certificate=certificate, destination_digest=fingerprint(config), policy_reference=config["policy"])
    subject = hmac.new(settings.FTBI_XAPI_SUBJECT_KEY.encode(), (config["endpoint"] + ":" + str(actor.pk)).encode(), hashlib.sha256).hexdigest()
    activity = hmac.new(settings.FTBI_XAPI_SUBJECT_KEY.encode(), ("course:" + str(certificate.course_id)).encode(), hashlib.sha256).hexdigest()
    row.payload = {"id": str(row.identifier), "actor": {"objectType": "Agent", "account": {"homePage": config["origin"], "name": subject}},
        "verb": {"id": "http://adlnet.gov/expapi/verbs/completed", "display": {"en-US": "completed"}},
        "object": {"objectType": "Activity", "id": config["origin"] + "/xapi/activities/" + activity},
        "result": {"completion": True}, "timestamp": certificate.issued.isoformat()}
    row.payload_digest = hashlib.sha256(canonical(row.payload)).hexdigest()
    row.save()
    AuditEvent.objects.create(actor=actor, action="xapi_completion_consented", target=str(row.identifier))
    return row


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl): return None


def transmit(row, config):
    credentials = base64.b64encode((settings.FTBI_XAPI_USERNAME + ":" + settings.FTBI_XAPI_PASSWORD).encode()).decode()
    request = Request(config["endpoint"] + "?" + urlencode({"statementId": str(row.identifier)}),
        data=canonical(row.payload), method="PUT", headers={"Authorization": "Basic " + credentials,
            "Content-Type": "application/json", "X-Experience-API-Version": "1.0.3", "Accept": "application/json"})
    with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=15) as response:
        if response.status != 204 or response.headers.get("X-Experience-API-Version") != "1.0.3":
            raise ValueError("Unexpected LRS acknowledgement")


@transaction.atomic
def deliver_one(pk):
    row = XAPIStatement.objects.select_for_update(of=("self",)).select_related("certificate__student").get(pk=pk)
    if row.status != "queued" or row.next_attempt > timezone.now(): return "skipped"
    config = configuration()
    if row.destination_digest != fingerprint(config) or row.payload_digest != hashlib.sha256(canonical(row.payload)).hexdigest() or row.payload.get("id") != str(row.identifier) or not row.certificate.student.is_active:
        row.status = "failed"
        row.last_error = "configuration_identity_or_integrity_changed"
        row.save(update_fields=["status", "last_error"])
        return "failed"
    row.attempts += 1
    try:
        transmit(row, config)
    except (HTTPError, URLError, TimeoutError, OSError, ValueError) as error:
        # A timeout can follow successful remote storage. Retry the SAME statement UUID and bytes.
        row.last_error = "http_" + str(error.code) if isinstance(error, HTTPError) else type(error).__name__
        if row.attempts >= 5 or isinstance(error, HTTPError) and 400 <= error.code < 500 and error.code not in {408, 429}:
            row.status = "failed"
        row.next_attempt = timezone.now() + timedelta(minutes=2 ** min(row.attempts, 10))
        row.save(update_fields=["attempts", "status", "last_error", "next_attempt"])
        return "failed" if row.status == "failed" else "retry"
    row.status = "delivered"
    row.delivered_at = timezone.now()
    row.last_error = ""
    row.save(update_fields=["attempts", "status", "delivered_at", "last_error"])
    AuditEvent.objects.create(action="xapi_completion_accepted", target=str(row.identifier))
    return "delivered"
