# Remaining build in progress

Updated November 28, 2026 (America/Los_Angeles). Main remains verified through PR #57. The user requested implementation first, followed by a consolidated testing pass. The following work exists only on the local build branch and is **unverified**, not merged or released. Quick Django structural checks have passed; this does not establish behavior, concurrency, security, accessibility or integration acceptance.

## Implemented locally, awaiting consolidated validation

- Application fees: program policy, amount/instruction snapshots, private applicant claims, finance verification, unique receipt references, waivers, decision/conversion gates and preserved review history. Confirmed manual receipts and optional fixed-amount Stripe checkout; live provider acceptance, refunds and settlement remain separate work.
- Campus operations: published scoped calendars and calendar export; independently reviewed transfers with history; bounded USD budget commitments, reservations and independent review. No external money movement or accounting posting.
- Prerequisite exceptions: dated, course/student-specific independently reviewed exceptions; captured rules, stale-rule rejection, revocation and existing registration/queue integration. Repeat-course policies now add approved attempt limits and separate snapshot-bound exceptions.
- Cohort analytics: frozen membership, dated aggregate observations, explicit denominators, scoped independent review, approved exports and assumption-based planning scenarios.
- Third-party transcript delivery: student consent, named recipient, registrar approval, durable SMTP invitation worker, expiring hashed single-use codes, cancellation, digest/signature-status/revocation checks. Disabled pending institutional delivery policy, HTTPS domain, approved SMTP and actual acceptance.
- Remembered browsers: recent authenticator/passkey proof, password-confirmed opt-in, rotating hashed tokens, expiry/revocation and exclusion of privileged accounts; disabled pending independent security acceptance.
- External audit preservation: transactional signed pseudonymous outbox, conditional remote writes and verified version-specific compliance retention; disabled and never connected to a real bucket.
- Teaching-file exchange: bounded private course/lesson files, scanner-gated publication, prerequisite-aware downloads, ZIP export/import and copy with integrity checks and atomic rollback; pending validation. Large video remains linked, not hosted.
- xAPI completion sharing: student consent, pseudonymous statements, cancellation before the first attempt, and a durable delivery queue. Disabled pending approval and validation. SCORM and broader xAPI event coverage remain open.
- LTI: approved-tool resource links, module/course access checks, session-bound single-use login hints, minimal RS256 claims and public-key publication; provider and security validation pending.
- SMS: optional Twilio adapter, phone verification/consent, generic durable notices, send budgets, provider polling and signed STOP handling; disabled and no texts sent.
- Private document object storage: disabled S3-compatible adapter, durable database staging, conditional immutable writes, bounded verified reads, private proxy downloads and durable exact-object retention cleanup. Existing direct coursework attachments/revisions, credential PDFs and logos remain in the database. No cloud service was contacted and no institutional bucket was provisioned.

Migrations 0028–0042 were generated. Only 0028 has been applied to the local development database so far. No production migration has been run. Regression, browser, concurrency, real-service and security tests for these changes are deferred until the remaining build is ready for the consolidated pass. All original checklist items and external acceptance requirements remain in scope.

## Still to build or complete

SCORM/xAPI and remaining LTI Advantage/learning-tool integrations; plagiarism/proctoring; remaining large-media/provider course exchange; remaining processor refund/reconciliation workflows; whole-person records lifecycle; remaining analytics acceptance; localization; remaining account and operations integrations; and comprehensive manuals. This list does not replace or reduce MASTER_CHECKLIST.md.

## External decisions remain unresolved

The user has not selected a staging host/domain or approved service providers. Institutional credentials, certificate/key custody, scheduler and offsite infrastructure, provider agreements, academic/financial/retention policies, independent security/privacy review and user acceptance are still needed. Local implementation does not close these gates. No v1.0.0 tag or installation instructions will be delivered before release readiness.
