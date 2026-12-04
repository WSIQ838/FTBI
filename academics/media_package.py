"""ZIP exchange without extraction, paths, remote fetches or learner records."""
import hashlib
import json
import zlib
from datetime import datetime
from io import BytesIO
from urllib.parse import urlsplit
from uuid import UUID
from zipfile import ZipFile, ZIP_STORED, BadZipFile
from django.core.exceptions import ValidationError
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from .course_media import CourseMedia, COURSE_LIMIT, FILE_LIMIT, validate_file
from .course_package import export_course, import_course, record, indexed
from .lti import LTIResource, LTITool, secure_url

PACKAGE_LIMIT = COURSE_LIMIT + 3 * 1024 * 1024


class UnavailableLearningTool(ValidationError):
    pass


class ArchiveJSONEncoder(DjangoJSONEncoder):
    def default(self, value):
        if isinstance(value, datetime):
            return value.isoformat()
        return super().default(value)


def unique_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value: raise ValidationError("Duplicate manifest field.")
        value[key] = item
    return value


def bounded_read(archive, name, limit):
    with archive.open(name) as stream:
        data = stream.read(limit + 1)
    if len(data) > limit: raise ValidationError("Expanded archive entry is too large.")
    return data


def export_media_package(course):
    lessons = list(course.lessons.all())
    indices = {lesson.pk: i for i, lesson in enumerate(lessons)}
    rows = list(course.teaching_files.order_by("pk")[:101])
    if len(rows) > 100 or sum(row.size for row in rows) > COURSE_LIMIT:
        raise ValidationError("Course teaching files exceed the exchange limit.")
    modules = list(course.modules.all())
    manifest = {"format": "ftbi-course-media", "version": 1, "course": export_course(course, modules=modules), "files": []}
    module_indices = {module.pk: i for i, module in enumerate(modules)}
    links = []
    resources = list(course.lti_resources.filter(tool__enabled=True).select_related("tool").order_by("pk")[:101])
    if len(resources) > 100:
        raise ValidationError("Course learning tools exceed the exchange limit.")
    for resource in resources:
        if not exchangeable_target(resource.target_url):
            continue
        resource.full_clean()
        resource.tool.full_clean()
        links.append({"tool": str(resource.tool.deployment_id), "title": resource.title,
                      "target": resource.target_url, "module": module_indices.get(resource.module_id)})
    if links:
        manifest.update(version=2, learning_tools=links)
    output = BytesIO()
    with ZipFile(output, "w", compression=ZIP_STORED) as archive:
        for i, row in enumerate(rows):
            row.full_clean()
            name = f"files/{i:03d}"
            archive.writestr(name, bytes(row.data))
            manifest["files"].append({"entry": name, "title": row.title, "name": row.original_name,
                "lesson": indices.get(row.lesson_id), "size": row.size, "sha256": row.sha256})
        encoded = json.dumps(manifest, cls=ArchiveJSONEncoder).encode("utf-8")
        if len(encoded) > 2 * 1024 * 1024:
            raise ValidationError("Course manifest exceeds 2 MB.")
        archive.writestr("manifest.json", encoded)
    return output.getvalue()


def read_media_package(payload):
    if len(payload) > PACKAGE_LIMIT:
        raise ValidationError("Course archive is too large.")
    try:
        with ZipFile(BytesIO(payload)) as archive:
            entries = archive.infolist()
            names = [entry.filename for entry in entries]
            if len(entries) > 101 or len(names) != len(set(names)) or "manifest.json" not in names:
                raise ValidationError("Invalid archive entries.")
            if any(e.flag_bits & 1 or e.file_size > (2 * 1024 * 1024 if e.filename == "manifest.json" else FILE_LIMIT) for e in entries):
                raise ValidationError("Encrypted or oversized archive entry.")
            if sum(e.file_size for e in entries) > COURSE_LIMIT + 2 * 1024 * 1024:
                raise ValidationError("Expanded archive is too large.")
            manifest = json.loads(bounded_read(archive, "manifest.json", 2 * 1024 * 1024), object_pairs_hook=unique_object)
            record(manifest, ["format", "version", "course", "files", "learning_tools"], ["format", "version", "course", "files"])
            version = manifest["version"]
            if manifest["format"] != "ftbi-course-media" or type(version) is not int or version not in {1, 2} or not isinstance(manifest["files"], list) or len(manifest["files"]) > 100:
                raise ValidationError("Unsupported media package.")
            if (version == 2) != ("learning_tools" in manifest):
                raise ValidationError("Learning tool links require archive version 2.")
            links = manifest.get("learning_tools", [])
            if not isinstance(links, list) or len(links) > 100:
                raise ValidationError("Too many learning tool links.")
            expected = {"manifest.json"}
            files = []
            for i, row in enumerate(manifest["files"]):
                record(row, ["entry", "title", "name", "lesson", "size", "sha256"])
                name = f"files/{i:03d}"
                if row["entry"] != name or name not in names:
                    raise ValidationError("Invalid teaching file reference.")
                expected.add(name)
                data = bounded_read(archive, name, FILE_LIMIT)
                if type(row["size"]) is not int or len(data) != row["size"] or hashlib.sha256(data).hexdigest() != row["sha256"]:
                    raise ValidationError("Teaching file digest mismatch.")
                validate_file(row["name"], data)
                files.append((row, data))
            if set(names) != expected:
                raise ValidationError("Archive contains unexpected entries.")
            return manifest["course"], files, links
    except (BadZipFile, ValueError, UnicodeError, KeyError, RuntimeError, NotImplementedError, RecursionError, TypeError, OSError, zlib.error) as error:
        raise ValidationError("Invalid course archive.") from error


@transaction.atomic
def import_media_package(target, package, actor, shift_days=0):
    course_data, files, links = package
    import_course(target, course_data, actor, shift_days=shift_days)
    # import_course preserves manifest order when assigning new lesson primary keys.
    lessons = list(target.lessons.order_by("pk"))
    for row, data in files:
        media = CourseMedia(course=target, lesson=indexed(lessons, row["lesson"]) if row["lesson"] is not None else None,
            title=row["title"], original_name=row["name"], data=data, size=len(data), sha256=row["sha256"], published=False)
        media.full_clean()
        media.save()
    modules = list(target.modules.order_by("pk"))
    for link in links:
        record(link, ["tool", "title", "target", "module"])
        if not isinstance(link["tool"], str) or not isinstance(link["title"], str) or not exchangeable_target(link["target"]):
            raise ValidationError("Invalid learning tool link.")
        try:
            deployment = UUID(link["tool"])
        except ValueError as error:
            raise ValidationError("Invalid learning tool deployment.") from error
        tool = LTITool.objects.filter(deployment_id=deployment, enabled=True).first()
        if not tool:
            raise UnavailableLearningTool("The archive uses a learning tool deployment that is unavailable here. Nothing was imported.")
        tool.full_clean()
        resource = LTIResource(course=target, tool=tool, title=link["title"], target_url=link["target"],
            module=indexed(modules, link["module"]) if link["module"] is not None else None, published=False)
        resource.full_clean()
        resource.save()


def exchangeable_target(value):
    return isinstance(value, str) and secure_url(value) and not urlsplit(value).query
