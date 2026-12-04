"""Report local integration configuration without contacting providers."""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from academics import external_audit, object_storage, sms, transcript_delivery, xapi
from ftbi import lti_platform, trusted_devices


class Command(BaseCommand):
    help = "Check enabled integrations locally. Results do not establish live provider readiness."

    def handle(self, *args, **options):
        integrations = (
            ("Document storage", settings.FTBI_S3_ENABLED, object_storage.configuration),
            ("External audit storage", settings.FTBI_AUDIT_EXPORT_ENABLED, external_audit.config),
            ("SMS", settings.FTBI_SMS_ENABLED, sms.configured),
            ("Transcript delivery", settings.FTBI_TRANSCRIPT_DELIVERY_ENABLED, transcript_delivery.delivery_enabled),
            ("xAPI", settings.FTBI_XAPI_ENABLED, xapi.configuration),
            ("LTI", settings.FTBI_LTI_ENABLED, lti_platform.configured),
            ("Remembered browsers", settings.FTBI_TRUSTED_BROWSERS_ENABLED, trusted_devices.enabled),
        )
        incomplete = []
        for name, enabled, validate in integrations:
            if not enabled:
                self.stdout.write(f"{name}: disabled")
                continue
            try:
                valid = bool(validate())
            except (ValidationError, ValueError):
                valid = False
            if valid:
                self.stdout.write(f"{name}: local configuration present")
            else:
                incomplete.append(name)
                self.stdout.write(f"{name}: configuration incomplete or invalid")
        if incomplete:
            raise CommandError("Review configuration for: " + ", ".join(incomplete))
