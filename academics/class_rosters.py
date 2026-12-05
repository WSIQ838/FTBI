from django.db import models


class ClassRosterTag(models.Model):
    name = models.CharField(max_length=60, unique=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class ClassRoster(models.Model):
    class Kind(models.TextChoices):
        SINGLE = "single", "Single Course Class"
        MULTI = "multi", "Multi Course Class"

    class Attendance(models.TextChoices):
        DAILY = "daily", "Per day"
        SESSION = "session", "Per session/lesson"
        DISABLED = "disabled", "No attendance"

    name = models.CharField(max_length=150)
    term = models.ForeignKey("academics.Term", on_delete=models.PROTECT)
    kind = models.CharField(max_length=6, choices=Kind.choices)
    attendance = models.CharField(max_length=8, choices=Attendance.choices, default=Attendance.DAILY)
    programs = models.ManyToManyField("academics.Program", blank=True)
    courses = models.ManyToManyField("academics.Course", related_name="class_rosters")
    students = models.ManyToManyField("academics.StudentProfile", blank=True, related_name="class_rosters")
    tags = models.ManyToManyField(ClassRosterTag, blank=True)
    archived = models.BooleanField(default=False)

    class Meta:
        ordering = ["name", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["term", "name"], name="unique_class_roster_name_per_term"),
        ]

    def __str__(self):
        return self.name
