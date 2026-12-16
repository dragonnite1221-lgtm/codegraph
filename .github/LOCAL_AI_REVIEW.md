# Local reviewer policy

Current reviewer: the newest available model of the Gemini **fast tier** from
the live Windows Antigravity `agy models` catalog. No model version is pinned.
Family membership is a pattern in `.github/ai-review-policy.json`, because the
catalog renames that tier: it is `flash` in Gemini 3.x and `neon`/`nano` in
Gemini 4. A rename is one pattern edit there, not a validator change.

Fallback reviewer: the newest available Claude **Sonnet**, used only while the
read-only `agy usage` status shows the Gemini fast tier exhausted (weekly limit
remaining 0%) and Claude usable. The evidence keeps that snapshot under
`quota_recovery`: the raw `agy usage` table, the percentages the check reads
back out of it for both families, and a UTC observation time within six hours
of the reviewed head. A sha256 over the whole evidence record, the
`quota_recovery` digest field aside, seals those numbers to the reviewed head,
tree, model, catalog, findings and verdict. Never test a quota with a model
invocation. The window catches a stale or copied snapshot; it cannot stop an
author who backdates a commit, because the record is an attestation that author
writes.

A catalog id that no family pattern and no recorded `other_tiers` pattern names
fails the check instead of being skipped, so a renamed or newly added model
cannot be left out of the newest-model comparison unnoticed. A new tier or
suffix is therefore a policy edit, deliberately.

The review itself runs manually through the installed Windows Antigravity CLI,
using the user's existing session, an explicitly selected catalog model, and
only the fix diff plus necessary technical code. Do not copy credentials or
send private notes. Keep the CLI runtime `init.model` evidence and reviewer
output; reject substitution or missing confirmation.

GitHub Actions has no connection to this PC or its login. The `AI Review`
workflow only checks maintainer-recorded local evidence; it does not run a
hosted Gemini integration, invoke Claude, create credentials, or verify quota.
Evidence is an attestation, not a cryptographically authenticated AI report.
The exact snapshot commit/tree and file hashes bind the complete reviewed patch,
including the workflow, validator and policy. Only the evidence JSON may change
after that snapshot. The baseline must equal the PR base commit. A moving base
requires a fresh review. Evidence does not authenticate the reviewer: a malicious
author can fabricate this attestation or edit the PR-controlled validator. Normal
maintainer review and existing security/build checks remain necessary.
Absent evidence, unresolved findings, an unverified model, or extra source
changes fail the evidence check. Existing build/test workflows stay intact.

To change reviewer family later, add or edit its pattern under `families` in
`.github/ai-review-policy.json`, record the read-only quota status, and perform
a fresh local review. Never change the family just because a preferred model
version is unavailable: an absent version is a review finding, an exhausted
quota is what the recorded fallback exists for. Policy and workflow
changes are ordinary reversible commits; do not alter branch protection or
account/security settings. Parent performs the normal merge.
