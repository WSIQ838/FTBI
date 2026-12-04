# External course completion sharing

Students can opt in for each issued course completion certificate from their coursework progress page. The destination receives pseudonymous learner and course identifiers, the completion flag, and certificate issuance time. It does not receive names, email addresses, scores or submissions.

The service is disabled by default. Activation requires an approved HTTPS learning record store, write credentials, an institutional policy with student-facing disclosure, and a separate pseudonym key. The bounded delivery worker retries the same statement ID and payload after ambiguous failures. An acknowledgement means the destination accepted the request. Before the first delivery attempt students can cancel locally. After an attempt, records staff must coordinate correction or privacy requests with the destination.

The worker implements outbound completion statements using the [xAPI 1.0.3 communication specification](https://github.com/adlnet/xAPI-Spec/blob/master/xAPI-Communication.md). It does not accept incoming statements or change grades. SCORM playback and broader event tracking remain separate work. Provider interoperability, privacy review and delivery failure handling await consolidated validation.
