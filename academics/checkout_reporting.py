from .application_fees import ApplicationFeeCheckout
from .payments import PaymentRequest


CHECKOUT_REPORT_COLUMNS = ["payment_type", "local_id", "created_at", "amount_usd", "session_recorded"]


def unresolved_checkout_rows(cutoff, limit):
    tuition = PaymentRequest.objects.filter(
        created__lte=cutoff, status="pending", reference__startswith="stripe:",
    ).order_by("created", "pk").values_list("pk", "created", "amount", "reference")
    applications = ApplicationFeeCheckout.objects.filter(
        created__lte=cutoff, status="pending",
    ).order_by("created", "pk").values_list("identifier", "created", "fee__amount", "session_id")
    for pk, created, amount, reference in tuition[:limit]:
        yield ("tuition", pk, created.isoformat(), amount, reference.startswith("stripe:cs_"))
    for identifier, created, amount, session in applications[:limit]:
        yield ("application", identifier, created.isoformat(), amount, bool(session))
