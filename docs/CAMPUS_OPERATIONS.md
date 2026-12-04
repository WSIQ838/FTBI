# Campus operations

Build status: implemented locally; consolidated validation pending.

Published campus events appear for an active/leave student's current campus and for campuses of their accessible teaching/enrolled sections. Explicit campus-event viewers can see all active campuses. Unpublished events and inactive campuses are excluded from the portal and calendar export. Campus calendars supplement institution-wide and course events. They do not automatically alter term dates or registration windows.

Registrars propose transfers for active or leave-status students, recording the original campus, destination and reason. Another authorized registrar must approve or reject; the student cannot propose or review their own transfer. Approval rechecks current campus, status and destination under locks. Stale requests must be rejected and recreated. Existing profile campus fields are read-only in generic administration; its save path preserves the latest campus against stale forms. Students see transfer status/history but not internal reasons. A transfer changes classification, not existing course enrollment, fees, grades or financial balances.

Campus Budget Administration maintains named USD budgets with dates and an approval reference. Requests reserve funds under a budget lock; pending plus approved commitments cannot exceed the budget. Separate reviewers approve or reject with reasons. Rejection releases reserved capacity. Approval records a commitment, not a payment. Period/campus/name become fixed once requests exist; budgets cannot be reduced below commitments. New requests require an open budget period. Existing commitments can be reviewed after that period for closeout while the budget is enabled.

Campus is not a separate security tenant. These institutional permissions grant broad operational access and require institutional role review. Budgets are internal commitments, not general-ledger accounting, procurement settlement, invoices or bank reconciliation. Approved-budget corrections, cross-campus billing and institution-specific accounting acceptance remain outstanding.
