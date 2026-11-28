# Application fees

Build status: implemented locally; consolidated validation pending. Program fee policies are disabled by default. Enabling a USD fee requires an amount of at least 1.00, institutional approval reference and payment instructions. The applicant sees enabled fees before submission. New applications capture amount, instructions and approval reference atomically; policy edits do not rewrite existing charges. Applications predating the feature are not back-charged.

Applicants report a full payment reference in their own fee page. A claim never establishes payment. Finance checks the actual institutional receipt, then confirms using a unique receipt reference and reason, or rejects with a retained review reason. A rejected claim can be resubmitted. At most one claim is pending at a time. Applicants cannot resolve their own fee even when they hold finance permissions.

An authorized finance reviewer can waive a fee with an institutional approval reason. Resolution is final in this workflow, preserves the charge snapshot and closes outstanding claims. Approved payment or waiver is required before acceptance and conversion; rejecting an unpaid application remains possible. Receipt confirmation is separate from the student tuition ledger and never creates a tuition credit.

Application identity and program are fixed after creation through administration to preserve fee and decision linkage. Fee records and resolutions are read-only in generic administration. Application Fee Administration controls policies; Finance handles claims and resolutions. All actions preserve audit records; notices contain generic portal text.

The optional online-fee flag is captured with the policy. With institutional Stripe integration enabled, applicants may start or resume a fixed-amount checkout. A durable UUID identifies provider retries. Manual claims, confirmation and waivers cannot bypass an unresolved checkout; admissions decisions also wait for resolution. Only verified webhook events with matching session, currency, amount, mode and reference mark payment confirmed. Return URLs never confirm payment. Confirmed provider expiration releases the pending checkout for another attempt. Old uninitialized checkouts require finance reconciliation rather than risking a repeated charge.

Provider settlement, application-fee refunds, tax and institutional accounting acceptance remain unfinished. Actual Stripe test-mode validation is deferred and needs an approved account. No payment instructions or fee policy has been approved on behalf of the institution.
