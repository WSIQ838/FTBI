import uuid
from django.conf import settings
from django.db import models


class TrustedBrowser(models.Model):
    identifier=models.UUIDField(default=uuid.uuid4,unique=True,editable=False)
    user=models.ForeignKey(settings.AUTH_USER_MODEL,on_delete=models.CASCADE)
    label=models.CharField(max_length=100)
    token_digest=models.CharField(max_length=64)
    device_id=models.CharField(max_length=200)
    auth_hash=models.CharField(max_length=128)
    session_epoch=models.PositiveIntegerField()
    policy_reference=models.CharField(max_length=200)
    created=models.DateTimeField(auto_now_add=True)
    expires=models.DateTimeField()
    last_used=models.DateTimeField(null=True)
    revoked_at=models.DateTimeField(null=True)
