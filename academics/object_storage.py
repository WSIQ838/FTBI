"""Private document storage with durable staging and exact-object cleanup."""
import hashlib
import json
import re
import uuid
from datetime import timedelta
from urllib.parse import urlsplit
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

MAX_BYTES=5*1024*1024


def configuration():
    if not settings.FTBI_S3_ENABLED: raise ValidationError("Object storage is disabled.")
    endpoint=settings.FTBI_S3_ENDPOINT
    try: parsed=urlsplit(endpoint)
    except ValueError: raise ValidationError("Invalid object storage endpoint.") from None
    local=(settings.DEBUG and settings.FTBI_S3_TESTING and parsed.hostname in {"localhost","127.0.0.1","::1"})
    if endpoint and (parsed.scheme!="https" and not (local and parsed.scheme=="http") or not parsed.hostname or parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment):
        raise ValidationError("Object storage requires a fixed HTTPS origin.")
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]",settings.FTBI_S3_BUCKET): raise ValidationError("Invalid private bucket name.")
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}",settings.FTBI_S3_PREFIX): raise ValidationError("Invalid storage prefix.")
    if not settings.FTBI_S3_APPROVAL_REFERENCE.strip(): raise ValidationError("Object storage needs an institutional approval reference.")
    return {"endpoint":endpoint,"bucket":settings.FTBI_S3_BUCKET,"prefix":settings.FTBI_S3_PREFIX,"region":settings.FTBI_S3_REGION}


def location_digest(config): return hashlib.sha256(json.dumps(config,sort_keys=True).encode()).hexdigest()


def staged_fields():
    if not settings.FTBI_S3_ENABLED: return {}
    config=configuration()
    return {"storage_state":"pending","storage_key":config["prefix"]+"/"+uuid.uuid4().hex,"storage_location":location_digest(config)}


def client(config):
    import boto3
    from botocore.config import Config
    return boto3.client("s3",endpoint_url=config["endpoint"] or None,region_name=config["region"],
        config=Config(signature_version="s3v4",connect_timeout=5,read_timeout=15,retries={"max_attempts":2,"mode":"standard"},s3={"addressing_style":"path"}))


def object_args(row,config):
    if row.storage_location!=location_digest(config) or not re.fullmatch(re.escape(config["prefix"])+r"/[a-f0-9]{32}",row.storage_key):
        raise ValidationError("The document belongs to a different storage location. Contact IT.")
    args={"Bucket":config["bucket"],"Key":row.storage_key}
    if row.storage_version: args["VersionId"]=row.storage_version
    return args


def read_remote(row,connection,config):
    response=connection.get_object(**object_args(row,config))
    body=response["Body"]
    try:
        if response.get("ContentLength")!=row.size or row.size>MAX_BYTES: raise ValidationError("Stored document size mismatch.")
        payload=body.read(MAX_BYTES+1)
    finally: body.close()
    if len(payload)!=row.size or hashlib.sha256(payload).hexdigest()!=row.sha256:
        raise ValidationError("Stored document integrity mismatch.")
    return payload,response.get("VersionId","")


def read_document(row):
    if row.purged_at: raise ValidationError("This document version is no longer available.")
    if row.storage_state=="stored":
        try:
            config=configuration();payload,_=read_remote(row,client(config),config)
            return payload
        except Exception as error:
            if isinstance(error,ValidationError): raise
            raise ValidationError("Private object storage is unavailable. No file was released.") from None
    payload=bytes(row.data)
    if len(payload)!=row.size or hashlib.sha256(payload).hexdigest()!=row.sha256:
        raise ValidationError("Stored document integrity mismatch.")
    return payload


def missing(error):
    return getattr(error,"response",{}).get("Error",{}).get("Code") in {"NoSuchKey","NoSuchVersion","404","NotFound"}


@transaction.atomic
def process_document(pk,retry_failed=False):
    from .documents import DocumentVersion
    from .operations import AuditEvent
    row=DocumentVersion.objects.select_for_update().get(pk=pk)
    if row.storage_state=="failed" and retry_failed and not row.purged_at:
        row.storage_state="pending";row.storage_attempts=0
    if row.storage_state not in {"pending","delete_pending"} or row.storage_next_attempt>timezone.now(): return "skipped"
    row.storage_attempts+=1
    try:
        config=configuration();connection=client(config);args=object_args(row,config)
        if row.storage_state=="delete_pending":
            if not row.purged_at: raise ValidationError("Remote erasure requires a reviewed retention decision.")
            try:
                _,version=read_remote(row,connection,config)
                if version: args["VersionId"]=version
                connection.delete_object(**args)
                try: connection.head_object(**args)
                except Exception as error:
                    if not missing(error): raise
                else: raise ValidationError("The object is still present after deletion.")
            except Exception as error:
                if not missing(error): raise
            outcome="deleted";version=row.storage_version
        else:
            if row.purged_at: raise ValidationError("Purged documents cannot be uploaded.")
            payload=bytes(row.data)
            if len(payload)!=row.size or row.size>MAX_BYTES or hashlib.sha256(payload).hexdigest()!=row.sha256:
                raise ValidationError("Staged document integrity mismatch.")
            try:
                connection.put_object(Bucket=config["bucket"],Key=row.storage_key,Body=payload,ContentType="application/octet-stream",
                    ServerSideEncryption="AES256",IfNoneMatch="*",Metadata={"sha256":row.sha256})
            except Exception as error:
                # A retry can find the immutable object written before an interrupted database commit.
                if getattr(error,"response",{}).get("Error",{}).get("Code") not in {"PreconditionFailed","412"}: raise
            _,version=read_remote(row,connection,config)
            outcome="stored"
    except Exception as error:
        row.storage_error=type(error).__name__[:80]
        if row.storage_state=="pending" and row.storage_attempts>=5: row.storage_state="failed"
        row.storage_next_attempt=timezone.now()+timedelta(minutes=min(2**min(row.storage_attempts,10),1440))
        row.save(update_fields=["storage_state","storage_attempts","storage_error","storage_next_attempt"])
        return "failed"
    row.storage_version=version;row.storage_state=outcome;row.data=b"";row.storage_error=""
    AuditEvent.objects.create(action="document_object_"+outcome,target=str(row.pk))
    row.save(update_fields=["storage_state","storage_version","storage_attempts","storage_error","storage_next_attempt","data"])
    return row.storage_state
