# Opt-in SMS notifications

Build status: implemented locally; consolidated provider/security validation pending. The optional adapter supports Twilio Messaging Services; it does not select or approve Twilio for the institution. SMS remains disabled until approved credentials, a service, HTTPS callback origin, policy reference/text and daily sending limit are supplied. No real texts were sent during this build.

Users read the institutional policy, consent and verify an international-format number with a ten-minute code. Requests are rate-limited by account, network and number; code validation permits at most five attempts. Only a keyed code digest is retained. Verification captures the current policy and a fresh contact generation. New generic durable portal notices create SMS outbox rows for opted-in users. Email preferences remain separate.

Before sending, the worker rechecks active user, current consent/policy, number and contact generation. Texts contain only a generic portal notice, never the notification's subject/body, grades or balances. A UTC daily cap counts verification and notification send attempts conservatively, including ambiguous attempts. Sending is recorded before calling the provider. An interrupted or ambiguous result is marked for review and is never blindly retried. Known message IDs are polled; provider acceptance and provider-reported delivery remain distinct from proof that a person read a message.

Users can withdraw consent without waiting for a provider. A signature-validated, replay-deduplicated inbound STOP event also disables matching contacts, invalidates pending verification codes and cancels queued notices. START does not silently restore institutional consent; users must reverify and consent again. In-flight or already accepted messages cannot be recalled. Provider routing must actually deliver STOP callbacks to the configured endpoint; live provider behavior and consent requirements must be accepted before activation.

Phone numbers and delivery metadata are private application records and still need approved retention, provider agreements, country/sender registration, accessibility and privacy review. The feature does not claim legal messaging compliance. Ambiguous sends require provider investigation; current tooling intentionally provides no automatic resend button.

Provider contracts: [Twilio Message resource](https://www.twilio.com/docs/messaging/api/message-resource) and [request-signature validation](https://www.twilio.com/docs/usage/security).
