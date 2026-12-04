import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlencode
from django import forms
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404,HttpResponse,JsonResponse
from django.shortcuts import get_object_or_404,render,redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET
from django.views.decorators.cache import never_cache
from academics.lti import LTITool,LTIResource,LTILoginRequest,secure_url,launch_config,origin
from academics.models import Course
from academics.learning import LearningModule,module_open
from academics.views import visible_courses
from academics.operations import AuditEvent

CLAIM="https://purl.imsglobal.org/spec/lti/claim/"


def configured():
    return bool(settings.FTBI_LTI_ENABLED and secure_url(settings.FTBI_LTI_ISSUER,origin_only=True)
        and settings.FTBI_LTI_KEY_PATH and re.fullmatch(r"[A-Za-z0-9._-]{1,100}",settings.FTBI_LTI_KEY_ID) and len(settings.FTBI_LTI_SUBJECT_KEY)>=32)


def signing_key():
    from cryptography.hazmat.primitives.serialization import load_pem_private_key
    from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
    with Path(settings.FTBI_LTI_KEY_PATH).open("rb") as stream: pem=stream.read(16385)
    if len(pem)>16384: raise ValueError("Oversized signing key")
    password=settings.FTBI_LTI_KEY_PASSWORD.encode() if settings.FTBI_LTI_KEY_PASSWORD else None
    key=load_pem_private_key(pem,password=password)
    if not isinstance(key,RSAPrivateKey) or not 2048<=key.key_size<=8192: raise ValueError("An RSA signing key is required")
    return key


def b64number(value): return base64.urlsafe_b64encode(value.to_bytes((value.bit_length()+7)//8,"big")).decode().rstrip("=")


def pairwise(kind,identifier,tool):
    return hmac.new(settings.FTBI_LTI_SUBJECT_KEY.encode(),f"{kind}:{tool.client_id}:{identifier}".encode(),hashlib.sha256).hexdigest()


def resource_access(user,resource):
    if not user.is_authenticated or not visible_courses(user).filter(pk=resource.course_id).exists(): return False
    if resource.course.instructor_id==user.pk: return True
    return resource.published and (not resource.module_id or module_open(resource.module,user))


@login_required
@never_cache
def launch(request,pk):
    if not configured(): raise Http404()
    if not request.is_secure(): return HttpResponse("Learning tools require HTTPS.",status=403)
    resource=get_object_or_404(LTIResource.objects.select_related("course","tool","module"),pk=pk,tool__enabled=True)
    if not resource_access(request.user,resource): raise Http404()
    try: resource.full_clean();resource.tool.full_clean()
    except ValidationError: return HttpResponse("The registered tool needs configuration review.",status=503)
    if request.method=="POST":
        key=f"lti-launch:{request.user.pk}";cache.add(key,0,300)
        try: attempts=cache.incr(key)
        except ValueError: attempts=31
        if attempts>30: return HttpResponse("Too many launch requests. Try again later.",status=429)
        if not request.session.session_key: request.session.save()
        hint=secrets.token_urlsafe(32)
        LTILoginRequest.objects.create(user=request.user,resource=resource,hint_digest=hashlib.sha256(hint.encode()).hexdigest(),
            session_digest=hashlib.sha256(request.session.session_key.encode()).hexdigest(),configuration_digest=launch_config(resource),expires=timezone.now()+timedelta(minutes=5))
        parameters={"iss":settings.FTBI_LTI_ISSUER,"login_hint":hint,"target_link_uri":resource.target_url,
            "client_id":resource.tool.client_id,"lti_deployment_id":str(resource.tool.deployment_id)}
        response=redirect(resource.tool.login_url+"?"+urlencode(parameters));response["Referrer-Policy"]="no-referrer"
        return response
    return render(request,"lti_launch.html",{"resource":resource})


@require_GET
@never_cache
def authorize(request):
    if not configured(): raise Http404()
    if not request.is_secure(): return HttpResponse("Learning tools require HTTPS.",status=403)
    if not request.user.is_authenticated: return HttpResponse("Return to FTBI, sign in and launch the resource again.",status=401)
    names=["scope","response_type","response_mode","prompt","client_id","redirect_uri","login_hint","nonce","state"]
    if any(len(request.GET.getlist(name))!=1 for name in names): return HttpResponse("Invalid tool authentication request.",status=400)
    data={name:request.GET[name] for name in names}
    if data["scope"]!="openid" or data["response_type"]!="id_token" or data["response_mode"]!="form_post" or data["prompt"]!="none" or not 16<=len(data["nonce"])<=256 or not 1<=len(data["state"])<=1024 or len(data["login_hint"])!=43:
        return HttpResponse("Unsupported tool authentication request.",status=400)
    with transaction.atomic():
        context=LTILoginRequest.objects.select_for_update().filter(hint_digest=hashlib.sha256(data["login_hint"].encode()).hexdigest(),user=request.user).first()
        if not context or context.consumed or context.expires<=timezone.now() or not request.session.session_key or not secrets.compare_digest(context.session_digest,hashlib.sha256(request.session.session_key.encode()).hexdigest()):
            return HttpResponse("This launch is unavailable. Return to the course and launch it again.",status=400)
        resource=LTIResource.objects.select_related("course","tool","module").get(pk=context.resource_id);tool=resource.tool
        if not tool.enabled or not resource_access(request.user,resource) or context.configuration_digest!=launch_config(resource) or data["client_id"]!=tool.client_id or data["redirect_uri"]!=tool.redirect_uri:
            return HttpResponse("The resource or tool authorization changed.",status=403)
        try: resource.full_clean();tool.full_clean()
        except ValidationError: return HttpResponse("The tool configuration is invalid.",status=503)
        now=int(time.time());role="Instructor" if resource.course.instructor_id==request.user.pk else "Learner"
        claims={"iss":settings.FTBI_LTI_ISSUER,"aud":tool.client_id,"sub":pairwise("user",request.user.pk,tool),"iat":now,"exp":now+300,"nonce":data["nonce"],"jti":secrets.token_urlsafe(24),
            CLAIM+"message_type":"LtiResourceLinkRequest",CLAIM+"version":"1.3.0",CLAIM+"deployment_id":str(tool.deployment_id),
            CLAIM+"target_link_uri":resource.target_url,CLAIM+"resource_link":{"id":str(resource.identifier),"title":resource.title},
            CLAIM+"roles":["http://purl.imsglobal.org/vocab/lis/v2/membership#"+role],
            CLAIM+"context":{"id":pairwise("course",resource.course_id,tool),"type":["http://purl.imsglobal.org/vocab/lis/v2/course#CourseSection"]},
            CLAIM+"launch_presentation":{"document_target":"window","return_url":settings.FTBI_LTI_ISSUER+reverse("course",args=[resource.course_id])}}
        if tool.share_name: claims["name"]=request.user.get_full_name() or request.user.username
        if tool.share_email and request.user.email: claims["email"]=request.user.email
        try:
            import jwt
            token=jwt.encode(claims,signing_key(),algorithm="RS256",headers={"kid":settings.FTBI_LTI_KEY_ID,"typ":"JWT"})
        except Exception: return HttpResponse("Tool signing is unavailable. No launch was issued.",status=503)
        context.consumed=True;context.save(update_fields=["consumed"])
        AuditEvent.objects.create(actor=request.user,action="lti_resource_launched",target=str(resource.identifier))
    response=render(request,"lti_post.html",{"redirect_uri":tool.redirect_uri,"id_token":token,"state":data["state"]})
    response["Referrer-Policy"]="no-referrer"
    response["Content-Security-Policy"]="default-src 'none'; script-src 'self'; form-action "+tool.redirect_uri+"; frame-ancestors 'none'; base-uri 'none'"
    return response


@require_GET
def jwks(request):
    if not configured(): raise Http404()
    try:
        numbers=signing_key().public_key().public_numbers()
        keys=[{"kty":"RSA","use":"sig","alg":"RS256","kid":settings.FTBI_LTI_KEY_ID,"n":b64number(numbers.n),"e":b64number(numbers.e)}]
        if settings.FTBI_LTI_PREVIOUS_JWKS_PATH:
            with Path(settings.FTBI_LTI_PREVIOUS_JWKS_PATH).open("rb") as stream: raw=stream.read(65537)
            if len(raw)>65536: raise ValueError()
            old=json.loads(raw)["keys"]
            if not isinstance(old,list) or len(old)>4: raise ValueError()
            for key in old:
                if set(key)-{"kty","use","alg","kid","n","e"} or key.get("kty")!="RSA" or key.get("alg")!="RS256" or key.get("use")!="sig" or not key.get("kid") or key["kid"] in {item["kid"] for item in keys}: raise ValueError()
                from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicNumbers
                n=int.from_bytes(base64.urlsafe_b64decode(key["n"]+"="*((-len(key["n"]))%4)),"big")
                e=int.from_bytes(base64.urlsafe_b64decode(key["e"]+"="*((-len(key["e"]))%4)),"big")
                if not 2048<=RSAPublicNumbers(e,n).public_key().key_size<=8192: raise ValueError()
                keys.append(key)
    except Exception: return HttpResponse("Public signing keys are unavailable.",status=503)
    response=JsonResponse({"keys":keys});response["Cache-Control"]="public, max-age=300";response["Access-Control-Allow-Origin"]="*"
    return response


@login_required
def manage(request,course_pk):
    course=get_object_or_404(Course,pk=course_pk,instructor=request.user)
    class ResourceForm(forms.ModelForm):
        class Meta:
            model=LTIResource
            fields=["tool","title","target_url","module","published"]
        def __init__(self,*args,**kwargs):
            super().__init__(*args,**kwargs)
            self.fields["tool"].queryset=LTITool.objects.filter(enabled=True)
            self.fields["module"].queryset=LearningModule.objects.filter(course=course)
    form=ResourceForm(request.POST if request.method=="POST" and request.POST.get("action")=="create" else None,instance=LTIResource(course=course))
    if request.method=="POST":
        if request.POST.get("action")=="create" and form.is_valid():
            with transaction.atomic():
                resource=form.save();AuditEvent.objects.create(actor=request.user,action="lti_resource_created",target=str(resource.identifier))
            return redirect("manage_lti_resources",course_pk=course.pk)
        if request.POST.get("action") in {"publish","hide"}:
            try: resource_pk=int(request.POST.get("resource",""))
            except (ValueError,TypeError): return HttpResponse("Invalid resource.",status=400)
            with transaction.atomic():
                resource=get_object_or_404(LTIResource.objects.select_for_update(),pk=resource_pk,course=course)
                resource.published=request.POST["action"]=="publish"
                try: resource.full_clean()
                except ValidationError: return HttpResponse("Correct the resource configuration before publishing.",status=409)
                resource.save(update_fields=["published"])
                AuditEvent.objects.create(actor=request.user,action="lti_resource_visibility",target=str(resource.identifier))
            return redirect("manage_lti_resources",course_pk=course.pk)
    return render(request,"lti_resources.html",{"course":course,"form":form,"resources":course.lti_resources.select_related("tool").order_by("pk")})
