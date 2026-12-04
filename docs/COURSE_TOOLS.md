# Faculty course tools

From an assigned course, open **Manage course content**. Bulk grading supports at most 100 submissions and uses the same grading validation as individual grading. Changes are audited.

**Rubric** defines criteria and point maxima. The grade is earned criterion points divided by possible points, expressed as a percentage. All criteria require valid scores. Rubrics lock after the first submission; copy the course to revise them for a new class.

**Submission policy** sets a total submission limit, late window in hours, and whether graded work may be resubmitted. Without a policy, the original deadline applies and graded work is closed. A permitted resubmission archives previous text, grade, feedback, criterion scores and attachment, then clears the current grade and attachment for fresh review. Each successful text replacement counts as a submission. Attaching a file does not consume an attempt; files cannot change after grading. Students can see the policy and rubric in their course.

**Version history** is available to the owner while actively enrolled in a published course and to its instructor. Previous attachments remain downloadable under the same access controls. History is not editable through the portal.

**Copy course content** requires an empty unpublished target assigned to the same instructor. It copies syllabus, learning modules, prerequisites, lessons/video links, assignments, rubrics, assignment policies, category weights, questions, quiz timing policies, course announcements/calendar events and instructor-authored discussion prompts. Assignment/quiz deadlines and calendar dates shift by the requested days. Copied quizzes, announcements and events remain unpublished; discussion prompts start closed. Copy and import now share package validation and atomic rollback. Enrollments, submissions, attempts, accommodations and other student records are excluded. Versioned JSON import/export is available for authored learning content; see LEARNING.md for coverage and exclusions.

Students can view submission/grade counts and export visible published calendar events as ICS. Calendar export is a snapshot, not a public feed.

Local unverified build: teaching-file upload/publication, private downloads and bounded ZIP course exchange are described in [COURSE_MEDIA.md](COURSE_MEDIA.md). Validation is deferred to the consolidated pass.
