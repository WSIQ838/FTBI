# Registration and waitlist rules

The current registrar workflow is documented in [REGISTRAR.md](REGISTRAR.md). Prior-completion rules require released earned credit; approved equivalent transfer credit can satisfy a rule without a minimum-points requirement. Rules in a named group are alternatives, while every group must pass. Corequisites also accept active same-term enrollment. The catalog links to a simultaneous registration form for up to ten courses in one term. Selected courses can satisfy each other’s corequisites, but never prior-completion requirements. Every selected course must pass capacity, queue priority, window and student eligibility checks; otherwise the whole selection is rejected. The cart does not create waitlist entries or skip an earlier student.

Eligible students encountering full capacity join the ordered waitlist. Add/drop, leaving the waitlist and approved withdrawal can trigger promotion while the course is published and registration remains open. Promotion rechecks active account/student status, manual and financial holds, previous approved withdrawal and prerequisites. An ineligible first entry stops promotion instead of silently skipping it. Successful promotion records an audit event and queues a private notice. This is event-driven promotion, not a continuously running scheduler.

Direct administrative enrollment edits bypass these checks and must be restricted. Institutional prerequisite, withdrawal, hold and queue-resolution policies remain subject to acceptance.

## Prerequisite exceptions — build pending validation

A registrar may propose a dated exception for one active student and published course, with an approval reference and reason. Another registrar must approve it. The exception captures every prerequisite/corequisite rule; later changes invalidate its use. Dates cannot extend beyond the course term and are limited to 366 days. Revocation stops future use without deleting existing enrollment. Student records show status and dates without private review reasons. The student cannot propose, approve or revoke their own exception.

The shared eligibility check applies valid exceptions to direct registration, simultaneous registration and waitlist promotion. It does not override capacity, queue priority, financial/manual holds, withdrawn enrollment or closed registration windows. Generic exception administration is read-only. Repeat-attempt policy and institutional acceptance remain separate unfinished items.

## Repeat-course rules — build pending validation

Academic administrators can configure disabled-by-default rules by program and course code, with an approved maximum of 1–20 total attempts and an optional block after earned credit. Prior distinct sections count once when they have active enrollment, a recorded final grade or submitted assignment/assessment work. Empty dropped enrollments do not count. The target section itself is excluded so reactivation does not create a second counted attempt. Approved transfer credit can trigger the earned-credit block, but does not add an enrollment attempt. Course-code matching is exact.

The shared eligibility gate applies to single registration, the cart and waitlist promotion. A separate repeat-policy exception uses the same independent review and date controls, capturing that exact enabled policy. Prerequisite exceptions do not waive repeat rules; repeat exceptions do not waive prerequisites. Policy changes invalidate old exception snapshots. Institutional definitions of attempts, repeated credits, GPA replacement and effective policy dates still need acceptance; this rule does not recalculate historical grades or GPA.
