import hashlib
import json
import uuid
from urllib.parse import urlsplit
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


def client_id(): return str(uuid.uuid4())


def secure_url(value,origin_only=False):
    try: parsed=urlsplit(value)
    except ValueError: return False
    return bool(parsed.scheme=="https" and parsed.hostname and not (parsed.username or parsed.password or parsed.fragment)
        and not any(ord(char)<33 or ord(char)==127 for char in value)
        and (not origin_only or not (parsed.path or parsed.query)))


def origin(value):
    parsed=urlsplit(value)
    return parsed.scheme+"://"+parsed.netloc


class LTITool(models.Model):
    name=models.CharField(max_length=150)
    client_id=models.CharField(max_length=100,unique=True,default=client_id,editable=False)
    deployment_id=models.UUIDField(default=uuid.uuid4,unique=True,editable=False)
    login_url=models.URLField(max_length=1000)
    redirect_uri=models.URLField(max_length=1000)
    launch_origin=models.URLField(max_length=500)
    enabled=models.BooleanField(default=False)
    approval_reference=models.CharField(max_length=200,blank=True)
    share_name=models.BooleanField(default=False)
    share_email=models.BooleanField(default=False)
    def clean(self):
        if not secure_url(self.login_url) or urlsplit(self.login_url).query or not secure_url(self.redirect_uri) or not secure_url(self.launch_origin,origin_only=True):
            raise ValidationError("LTI tools require fixed HTTPS login, redirect and launch addresses; login URLs cannot contain a query.")
        if self.enabled and not self.approval_reference.strip(): raise ValidationError("Enabled tools require institutional approval.")
    def __str__(self): return self.name


class LTIResource(models.Model):
    identifier=models.UUIDField(default=uuid.uuid4,unique=True,editable=False)
    course=models.ForeignKey("academics.Course",on_delete=models.PROTECT,related_name="lti_resources")
    module=models.ForeignKey("academics.LearningModule",on_delete=models.PROTECT,null=True,blank=True)
    tool=models.ForeignKey(LTITool,on_delete=models.PROTECT)
    title=models.CharField(max_length=200)
    target_url=models.URLField(max_length=1000)
    published=models.BooleanField(default=False)
    def clean(self):
        if not secure_url(self.target_url) or (self.tool_id and origin(self.target_url)!=self.tool.launch_origin):
            raise ValidationError("The resource must use the tool's approved HTTPS launch origin.")
        if self.module_id and self.module.course_id!=self.course_id: raise ValidationError("The module must belong to this course.")


class LTILoginRequest(models.Model):
    user=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.CASCADE)
    resource=models.ForeignKey(LTIResource,on_delete=models.PROTECT)
    hint_digest=models.CharField(max_length=64,unique=True)
    session_digest=models.CharField(max_length=64)
    configuration_digest=models.CharField(max_length=64)
    created=models.DateTimeField(default=timezone.now)
    expires=models.DateTimeField()
    consumed=models.BooleanField(default=False)


def launch_config(resource):
    tool=resource.tool
    value={"issuer":settings.FTBI_LTI_ISSUER,"tool":tool.pk,"client":tool.client_id,"deployment":str(tool.deployment_id),
        "login":tool.login_url,"redirect":tool.redirect_uri,"origin":tool.launch_origin,"approval":tool.approval_reference,
        "name":tool.share_name,"email":tool.share_email,"resource":str(resource.identifier),"course":resource.course_id,
        "module":resource.module_id,"target":resource.target_url,"title":resource.title}
    return hashlib.sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()
