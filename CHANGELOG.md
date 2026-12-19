# Changelog

## 0.2.2 — 2026-12-19

- Keep a fresh runtime usage reading when the capacity is `?` or `unknown`. Never fill that gap with a previous model's window. Zero usage remains valid, and missing usage still raises a diagnostic.
- Pass the current status through the installed hook instructions even without a status file. Ignore a card that predates a completed compaction; prefer verified native precision and boundaries.
- Refresh the packaged skill and add synthetic regressions for partial status, invalid units, model changes, compaction, and session identity.

Security delta (A02/A08/A10): maintain native provenance, session isolation and fail-closed history; no new dependencies, permissions, service or database writes. Restore the previous helper and hook or installer backup to roll back. Do not reset session data.

## 0.2.1 — 2026-12-08

- Fix a cumulative-context regression when native SDK statistics temporarily fail: unknown reset/compaction boundaries no longer masquerade as a new segment or overwrite a trusted high-water. Display cumulative unknown until verified boundaries recover; current runtime status remains diagnostic only.
- Add a detailed Traditional Chinese data-source and installation acceptance guide: exact fields/API/SDK, bytes/MiB/K formulas, observed segment max vs billing usage, boundary changes, estimates, unknown values and explicit legacy limitations.
- Add synthetic failure/recovery, same-ID reset, repeated/lower samples, rounding/threshold and installed cross-process accumulation regressions; no real session snapshots are distributed.
- Correct README compaction-source precedence. No model/window/configuration changes.

## 0.2.0 — 2026-12-08

- Fix native current-context compatibility with OpenClaw 2026.12.3 version-2 fresh snapshots; reject stale, ambiguous legacy and unknown future counters.
- Decode session_status JSON envelopes before parsing, validate session identity and map the exact official OpenClaw runtime display label.
- Audit native-verified capacity changes without a misleading warning; preserve real source conflicts and unverified-change warnings. No context limit is hard-coded.
- Synchronize previously local-only read-only native transcript statistics into the public package. Measure reset-window bytes with complete event identities, invalidate cumulative high-water at reset/compaction boundaries, and preserve valid zeros. Missing data stays unknown.
- Keep explicit legacy JSONL mode; do not bypass native integrity refusals or infer token counts from message usage.
- Include synthetic native SQLite regression tests and CI, updated agent hook, portable install requirements and rebuilt .skill artifact.

Compatibility: native mode was verified with OpenClaw 2026.12.3, its public SQLite read-only SDK and managed Node 24.22.3. The installer copies/verifies files; it does not install OpenClaw/Node, expand permissions or certify a remote Gateway. Older or unsupported SDKs must report unavailable rather than guess. Explicit legacy mode is available for supported JSONL layouts.

Security delta: A02/A08/A10 source validation/error handling; no new dependencies, service, credentials, production writes or configuration changes. Public fixtures contain no real session data. Restore the previous skill backup and hook to roll back an installation; do not reset/delete session data.
