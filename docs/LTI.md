# LTI learning-tool launches

Build status: LTI 1.3 resource-link launch implementation is local and unverified. No tool tenant or signing material has been configured. The global feature and each tool are disabled by default. Learning Tool Administration maintains approved HTTPS login, exact redirect and launch-origin addresses, a stable client/deployment identity and explicit name/email sharing flags.

Course instructors add resources from enabled tools, optionally attach a learning module and publish or hide them. Student launch requires current course access, publication and module prerequisites. A confirmation screen names the external service and discloses the shared fields. By default, tokens contain a tool-specific pseudonymous user ID, course-context ID, course role and resource information; names/email are omitted unless the approved tool configuration enables them.

The platform sends the tool a short-lived opaque login hint. The authentication response requires the same signed-in user and browser session, exact client/redirect match, supported OpenID request parameters, and an unchanged resource/tool configuration. Hints expire in five minutes and are consumed once. User access is rechecked before issuing a five-minute RS256 ID token with nonce, audience, issuer, deployment, context, roles and resource claims. POST responses use no-store/no-referrer and a restricted form-action policy. The private signing key never leaves the server; the public JWKS endpoint can retain up to four explicitly supplied prior public keys for controlled rotation.

Both the RSA signing key and the separate pseudonymous-subject key need institutional custody and rotation procedures. No sample private key is committed. The current authentication endpoint accepts GET requests with form_post responses. Popup/third-party-cookie behavior, tool nonce/state validation, provider interoperability, accessibility, cryptographic tests and independent security acceptance belong in the consolidated validation phase.

This implements core resource-link launches, not a certification claim. LTI Advantage deep linking, roster provisioning and assignment/grade services are not yet implemented. SCORM and xAPI execution/records remain separate integrations; an LTI link alone does not establish them.

Specifications: [LTI Core 1.3](https://www.imsglobal.org/spec/lti/v1p3/) and [1EdTech Security Framework](https://www.imsglobal.org/spec/security/v1p0/).
