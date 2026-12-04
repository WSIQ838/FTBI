# Release status and external acceptance blockers

Status: **development; not v1.0.0 and not an accepted release candidate**.

The complete supplied scope is preserved in `MASTER_CHECKLIST.md`. Its inherited checkmarks describe previously reported implementation, not blanket verification or production acceptance. Newly verified work and exact CI evidence are recorded in pull requests. No optional enterprise requirement has been silently removed from scope.

Baseline confirmed: PR #21 merged into `55918912938420613bacaf5203a2e0aade0c381d`; main workflow run `45501305662` succeeded. Only 37 test methods existed at that point. Passing them is not comprehensive coverage of the full checklist.

## Current deployment candidate

[PR #58](https://github.com/WSIQ838/FTBI/pull/58) merged the deployment candidate into main at `bc6d6f30d2fca64eac18f7fa4233be0f48679bc1` after all twelve push and pull request workflows passed on the candidate head. The merge tree matches the tested tree. Migrations through 0042 and a synthetic student sign-in and course view also passed locally. [BUILD_PROGRESS.md](BUILD_PROGRESS.md) tracks the feature scope and remaining acceptance. A staging environment, approved service accounts, institutional security and privacy review, and production acceptance remain open.

## December 3, 2026 verification

[PR #67](https://github.com/WSIQ838/FTBI/pull/67) merged at `e1c7a363eafbf709d8d42a160113b972c3baf1cf`. The merged build passed the [SQLite and PostgreSQL regression and migration checks](https://github.com/WSIQ838/FTBI/actions/runs/47269321844), [browser, mobile and sampled accessibility checks](https://github.com/WSIQ838/FTBI/actions/runs/47269321920), [production-stack smoke test](https://github.com/WSIQ838/FTBI/actions/runs/47269321849), [security analysis](https://github.com/WSIQ838/FTBI/actions/runs/47269321800), [synthetic load check](https://github.com/WSIQ838/FTBI/actions/runs/47269321976), and [encrypted recovery drill](https://github.com/WSIQ838/FTBI/actions/runs/47269321975).

A Windows loopback deployment of the merged build used SQLite and synthetic data. All migrations applied through `0043_tuition_checkout_expiry`. Liveness and readiness returned HTTP 200. An enrolled student signed in and opened the seeded lesson. A signed-in student without enrollment received HTTP 404 for the same course. Public HTTPS staging still depends on an approved deployment domain, infrastructure and an identified operator. The external gates below remain open.

## Earlier verified milestones

The following changes were verified on their respective pull request heads.

| Changes | Verified scope | Remaining limitation |
| --- | --- | --- |
| #38–#39 | Operational health/backup controls and course package v2 | External monitoring, offsite recovery, media and interoperability acceptance |
| #40–#41 | Approved exam accommodations and scheduled academic-risk checks, including PostgreSQL concurrency | Institutional accommodation policy and deployed scheduler acceptance |
| #42–#43 | Operational manuals, interface inventory and role-based training workbook | Institutional review and user training acceptance |
| #44 | Independent withdrawal appeals with atomic grant/waitlist handling | Other academic-record exception/correction workflows and institutional policy acceptance |
| #45–#46 | Bounded portal query growth and atomic concurrent-corequisite registration | Representative database tuning and production load objectives |
| #47 | Ownership-checked bounded personal file archives | Full portability scope and external data/privacy acceptance |
| #48 | Disabled-by-default obsolete file-version retention, independent review and preservation holds | Full student-record deletion/anonymization, backup erasure and institutional retention approval |
| #49 | Synthetic authenticated HTTP load probe on disposable PostgreSQL/Redis/Gunicorn | Representative multi-user writes, sustained load, failover and production capacity acceptance |

PR #48 passed all ten push/PR checks for `f5b679d854c731746bd15a376a62bf2443ad3053`. PR runs: [regression/migrations](https://github.com/WSIQ838/FTBI/actions/runs/45964100849), [browsers/accessibility](https://github.com/WSIQ838/FTBI/actions/runs/45964100924), [security analysis](https://github.com/WSIQ838/FTBI/actions/runs/45964100922), [encrypted recovery](https://github.com/WSIQ838/FTBI/actions/runs/45964100919), [production stack](https://github.com/WSIQ838/FTBI/actions/runs/45964100906). Migration 0024 adds the reviewed retention records; no institutional documents were erased.

PR #49 passed all twelve push/PR checks for `c99f2e6a37aaef235aa49623f823571d40b94fb4`, adding a sixth workflow. PR runs: [regression/migrations](https://github.com/WSIQ838/FTBI/actions/runs/45964758058), [browsers/accessibility](https://github.com/WSIQ838/FTBI/actions/runs/45964757956), [security analysis](https://github.com/WSIQ838/FTBI/actions/runs/45964757933), [encrypted recovery](https://github.com/WSIQ838/FTBI/actions/runs/45964757996), [production stack](https://github.com/WSIQ838/FTBI/actions/runs/45964757928), [synthetic load](https://github.com/WSIQ838/FTBI/actions/runs/45964758002). The load run completed 120 requests at each of 1, 4 and 12 workers without failures; p95 was 27.08, 52.64 and 148.63 milliseconds respectively. These are observed CI results for one small synthetic course and one authenticated session, not a service-level commitment.

PR #50 passed all twelve push/PR checks for `f9b8d73e1418f9b4eec7bd457cde40f51a304a4f`. The [PostgreSQL regression run](https://github.com/WSIQ838/FTBI/actions/runs/45965713895) passed all 201 tests, including 14 database-specific concurrency checks skipped on SQLite. The [browser run](https://github.com/WSIQ838/FTBI/actions/runs/45965713875) passed ten scenarios across five configurations, covering both the learning flow and student appeal, independent review, private outcome and outsider denial. Sampled accessibility checks passed; comprehensive assistive-technology and institutional acceptance remain open.

These checks use synthetic data and disposable infrastructure. They do not establish institutional deployment, external-provider acceptance, complete checklist coverage or independent security/privacy approval.

## Subsequent verified work

PR #52 adds locked browser dependency auditing; #53 and #54 preserve approved enrollment/admissions letter wording and private access. PR #55 adds optional passkey MFA with cryptographic proof, single-use challenges, revocation and recovery checks, plus a real browser virtual-authenticator scenario. All twelve final push/PR workflow runs passed for each of these changes. Passkey final head: `ed34d2775df26bdefc3e39fae827c2eb7804df3c`; [regression](https://github.com/WSIQ838/FTBI/actions/runs/46105410680), [browser](https://github.com/WSIQ838/FTBI/actions/runs/46105410732), [security](https://github.com/WSIQ838/FTBI/actions/runs/46105410725), [recovery](https://github.com/WSIQ838/FTBI/actions/runs/46105410642), [stack](https://github.com/WSIQ838/FTBI/actions/runs/46105410641), [load](https://github.com/WSIQ838/FTBI/actions/runs/46105410686). Physical authenticators, institutional domain and independent security acceptance remain open.

PR #56's initial head `04d44b22bd725c667c7c157a115adb7888971329` passed the [isolated SMTP job](https://github.com/WSIQ838/FTBI/actions/runs/46106215999/job/140859446625): four captured messages, eleven transport/privacy/failure checks, fresh migrations through 0027. This is a real authenticated STARTTLS connection to disposable Mailpit, with no forwarding or real recipients. It does not close the approved outbound-provider gate. Subsequent changes require their own final-head workflow verification before merge.

The user has not selected a staging host/domain or approved service providers. These choices remain unresolved; no provider purchase, credential creation or institutional acceptance is inferred.

## External gates

| Gate | Missing evidence or dependency | Required acceptance |
| --- | --- | --- |
| Scope completion | Many unchecked implementation items | Implement and verify each item, or obtain explicit scope changes |
| Stripe | No test account credentials or test webhook endpoint supplied; refund/dispute provider integration still unfinished | Test charge, replay, mismatch, refund, dispute and reconciliation evidence |
| Credential signing | No institutional certificate, protected secret mount or key-custody/trust acceptance supplied | Ephemeral-certificate PDF signature and tamper tests pass; institutional trust, rotation and recipient validation remain. HSM, trusted timestamps and long-term validation evidence are not implemented |
| SMTP | No approved outbound service or test recipients supplied | Deliver activation, reset and operational notifications; validate failure handling |
| OIDC | No institutional identity-provider test tenant supplied | Provisioned login, wrong issuer/audience, revoked user and logout tests |
| AI | No approved provider credentials/budget or institutional privacy approval supplied | Live provider tests and approved data handling, usage and budget controls |
| Infrastructure | Local Docker is unavailable; hosted production-mode PostgreSQL/Redis/Gunicorn smoke and encrypted synthetic-data restore passed (45551038947); real ClamAV checks passed (45551038958); no institutional staging host/domain supplied | Fresh production Compose start, HTTPS certificate, Redis, scanner, monitoring and resource checks |
| Recovery | No offsite storage, recovery keys or recovery objectives supplied | Scheduled encrypted backup, verified disposable restore and timed recovery drill |
| Security/privacy | No independent review or institutional policy acceptance supplied | Authorization review, vulnerability remediation, authorized penetration testing and privacy acceptance |
| Interoperability | No selected LTI, SCORM/xAPI, proctoring, plagiarism, accounting or SMS test providers supplied | Standards implementation plus provider-specific interoperability validation |
| Usability | No institutional UAT or assistive-technology acceptance evidence | Five browser configurations and sampled automated accessibility passed (45551039013); comprehensive assessment, screen-reader and role-based user acceptance remain |

These missing dependencies do not excuse unfinished local implementation. Mocked tests must be identified as mocked and cannot close live integration gates. No production database migrations have been run; local and CI migrations use disposable test/development databases.
