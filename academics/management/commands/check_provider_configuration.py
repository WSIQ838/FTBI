"""Report local integration configuration without contacting providers."""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from cryptography.exceptions import UnsupportedAlgorithm

from academics import external_audit, object_storage, sms, transcript_delivery, xapi
from ftbi import lti_platform, trusted_devices
from ftbi.passkey_checks import passkey_configuration_check


def lti_ready():
    if not lti_platform.configured():
        return False
    try:
        lti_platform.signing_key()
    except (OSError, ValueError, TypeError, UnsupportedAlgorithm):
        return False
    return True


class Command(BaseCommand):
    help = "Check enabled integrations locally. Results do not establish live provider readiness."

    def handle(self, *args, **options):
        integrations = (
            ("Document storage", settings.FTBI_S3_ENABLED, object_storage.configuration),
            ("External audit storage", settings.FTBI_AUDIT_EXPORT_ENABLED, external_audit.config),
            ("SMS", settings.FTBI_SMS_ENABLED, sms.configured),
            ("Transcript delivery", settings.FTBI_TRANSCRIPT_DELIVERY_ENABLED, transcript_delivery.delivery_enabled),
            ("xAPI", settings.FTBI_XAPI_ENABLED, xapi.configuration),
            ("LTI", settings.FTBI_LTI_ENABLED, lti_ready),
            ("Passkeys", settings.FTBI_PASSKEYS_ENABLED, lambda: not passkey_configuration_check(None)),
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
                hint = " Check the issuer, key ID, and readable RSA signing key." if name == "LTI" else ""
                self.stdout.write(f"{name}: configuration incomplete or invalid.{hint}")
        if incomplete:
            raise CommandError("Review configuration for: " + ", ".join(incomplete))
