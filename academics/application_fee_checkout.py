from datetime import timedelta
import uuid
import stripe
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import Http404,HttpResponse
from django.shortcuts import get_object_or_404,redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST
from .registrar import Application
from .application_fees import ApplicationFee,ApplicationFeeCheckout,ApplicationFeeResolution
from .operations import AuditEvent
from .notification_models import notify


def session_matches(session,item,fee):
    return (session.get("metadata",{}).get("ftbi_application_checkout")==str(item.identifier)
            and session.get("currency")=="usd" and session.get("amount_total")==int(fee.amount*100)
            and session.get("mode")=="payment" and isinstance(session.get("id"),str)
            and session["id"].startswith("cs_") and len(session["id"])<=193
            and isinstance(session.get("payment_intent") or "",str))


@login_required
@require_POST
def start(request,pk):
    if not settings.FTBI_STRIPE_ENABLED: raise Http404()
    with transaction.atomic():
        application=get_object_or_404(Application.objects.select_for_update(),pk=pk,applicant=request.user,status="pending")
        fee=get_object_or_404(ApplicationFee.objects.select_for_update(),application=application)
        if fee.status!="due" or not fee.online_enabled or fee.amount<1: return HttpResponse("Online payment is not available for this fee.",status=409)
        if fee.claims.filter(status="pending").exists(): return HttpResponse("Resolve the manual payment claim before starting online payment.",status=409)
        item=fee.checkouts.filter(status="pending").first()
        if not item:
            if fee.checkouts.count()>=20: return HttpResponse("Contact finance to review the checkout history.",status=409)
            item=ApplicationFeeCheckout.objects.create(fee=fee)
    stripe.api_key=settings.STRIPE_SECRET_KEY
    try:
        if item.session_id:
            session=stripe.checkout.Session.retrieve(item.session_id)
        else:
            if item.created<timezone.now()-timedelta(hours=23):
                return HttpResponse("This checkout requires provider reconciliation by finance before another payment can start.",status=409)
            return_url=settings.FTBI_PUBLIC_ORIGIN+reverse("application_fee",args=[pk])
            session=stripe.checkout.Session.create(mode="payment",payment_method_types=["card"],
                line_items=[{"quantity":1,"price_data":{"currency":"usd","unit_amount":int(fee.amount*100),"product_data":{"name":"Application fee"}}}],
                metadata={"ftbi_application_checkout":str(item.identifier)},success_url=return_url,cancel_url=return_url,
                idempotency_key="ftbi-application-fee-"+str(item.identifier))
    except stripe.StripeError: return HttpResponse("Payment service unavailable. The checkout is retained for safe retry.",status=503)
    with transaction.atomic():
        Application.objects.select_for_update().get(pk=pk)
        fee=ApplicationFee.objects.select_for_update().get(pk=fee.pk)
        item=ApplicationFeeCheckout.objects.select_for_update().get(pk=item.pk)
        if not session_matches(session,item,fee) or (item.session_id and item.session_id!=session["id"]):
            return HttpResponse("The provider checkout did not match this fee. Contact finance.",status=409)
        if not item.session_id: item.session_id=session["id"];item.save(update_fields=["session_id"])
        if session.get("status")=="expired" and session.get("payment_status")!="paid" and item.status=="pending":
            item.status="expired";item.save(update_fields=["status"])
            AuditEvent.objects.create(actor=request.user,action="application_checkout_expired",target=str(item.identifier))
            return HttpResponse("Checkout expired. You may start a new payment.",status=409)
        if item.status!="pending" or session.get("status")!="open" or not session.get("url"):
            return HttpResponse("Payment is being reconciled. Check the fee status before trying again.",status=409)
    return redirect(session["url"])


@login_required
@require_POST
def expire(request,pk):
    if not settings.FTBI_STRIPE_ENABLED: raise Http404()
    application=get_object_or_404(Application,pk=pk,applicant=request.user)
    item=get_object_or_404(ApplicationFeeCheckout,fee__application=application,status="pending")
    if not item.session_id: return HttpResponse("Resume the pending checkout first so its provider state can be verified.",status=409)
    stripe.api_key=settings.STRIPE_SECRET_KEY
    try:
        session=stripe.checkout.Session.retrieve(item.session_id)
        if session.get("status")=="open": session=stripe.checkout.Session.expire(item.session_id)
    except stripe.StripeError: return HttpResponse("The provider could not confirm cancellation. No local payment status changed.",status=503)
    return finish_session(session,"checkout.session.expired",actor=request.user,redirect_pk=pk)


def finish_session(session,event_type,actor=None,redirect_pk=None):
    try: identifier=uuid.UUID(session.get("metadata",{}).get("ftbi_application_checkout",""))
    except (ValueError,TypeError,AttributeError): return HttpResponse("Invalid application checkout reference.",status=400)
    row=ApplicationFeeCheckout.objects.filter(identifier=identifier).values("pk","fee_id","fee__application_id").first()
    if not row: return HttpResponse("Unknown application checkout.",status=400)
    with transaction.atomic():
        application=Application.objects.select_for_update().get(pk=row["fee__application_id"])
        fee=ApplicationFee.objects.select_for_update().get(pk=row["fee_id"])
        item=ApplicationFeeCheckout.objects.select_for_update().get(pk=row["pk"])
        if not item.session_id: return HttpResponse(status=503)
        if item.session_id!=session.get("id") or not session_matches(session,item,fee): return HttpResponse("Application payment mismatch.",status=400)
        if event_type=="checkout.session.expired":
            if session.get("status")!="expired" or session.get("payment_status")=="paid": return HttpResponse("Checkout is not confirmed expired.",status=409)
            if item.status=="paid": return HttpResponse(status=409)
            if item.status=="pending":
                item.status="expired";item.save(update_fields=["status"])
                AuditEvent.objects.create(actor=actor,action="application_checkout_expired",target=str(item.identifier))
        else:
            if session.get("payment_status")!="paid": return HttpResponse(status=200)
            if item.status=="paid": return HttpResponse(status=200)
            if item.status!="pending" or fee.status!="due": return HttpResponse("Payment requires reconciliation.",status=409)
            ApplicationFeeResolution.objects.create(fee=fee,kind="payment",receipt_reference="stripe:"+item.session_id,
                reason="Verified provider checkout payment; no tuition ledger credit.",actor=None)
            item.status="paid";item.completed_at=timezone.now();item.payment_intent=session.get("payment_intent") or ""
            item.save(update_fields=["status","completed_at","payment_intent"])
            fee.status="paid";fee.save(update_fields=["status"])
            AuditEvent.objects.create(action="application_fee_online_paid",target=str(item.identifier))
            notify(application.applicant,"payment","Application fee payment confirmed","Your application fee payment is confirmed. Review your private application fee record.",f"application-fee-online:{item.identifier}")
    return redirect("application_fee",pk=redirect_pk) if redirect_pk else HttpResponse(status=200)
