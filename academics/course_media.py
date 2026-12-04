"""Private, bounded teaching files; no executable content served inline."""
import hashlib
from pathlib import PurePosixPath
from django.core.exceptions import ValidationError
from django.db import models

COURSE_LIMIT = 20 * 1024 * 1024
FILE_LIMIT = 5 * 1024 * 1024


class CourseMedia(models.Model):
    course = models.ForeignKey("academics.Course", on_delete=models.CASCADE, related_name="teaching_files")
    lesson = models.ForeignKey("academics.Lesson", on_delete=models.CASCADE, null=True, blank=True)
    title = models.CharField(max_length=200)
    original_name = models.CharField(max_length=200)
    data = models.BinaryField(editable=False)
    size = models.PositiveIntegerField()
    sha256 = models.CharField(max_length=64)
    published = models.BooleanField(default=False)

    def clean(self):
        if self.lesson_id and self.lesson.course_id != self.course_id:
            raise ValidationError("The lesson must belong to this course.")
        safe_name(self.original_name)
        payload = bytes(self.data)
        if not 0 < len(payload) <= FILE_LIMIT or self.size != len(payload) or self.sha256 != hashlib.sha256(payload).hexdigest():
            raise ValidationError("The teaching file failed its integrity check.")


def safe_name(name):
    if not isinstance(name, str) or not name or len(name) > 200 or name in {".", ".."} or PurePosixPath(name).name != name or "\\" in name or any(ord(c) < 32 or ord(c) == 127 for c in name):
        raise ValidationError("Use a plain filename without folders or control characters.")
    return name


def validate_file(name, payload):
    """Apply the same fail-closed scanner policy to uploads and imported files."""
    from django.core.files.uploadedfile import SimpleUploadedFile
    from .attachment_views import AttachmentForm
    safe_name(name)
    form = AttachmentForm(files={"file": SimpleUploadedFile(name, payload)})
    if not form.is_valid():
        raise ValidationError("Teaching file rejected: " + " ".join(form.errors.get("file", [])))
    return form.payload
