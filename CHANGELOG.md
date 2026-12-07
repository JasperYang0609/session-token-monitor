# Changelog

## 0.2.0 — 2026-12-08

- Fix native current-context compatibility with OpenClaw 2026.12.3 version-2 fresh snapshots; reject stale, ambiguous legacy and unknown future counters.
- Decode session_status JSON envelopes before parsing, validate session identity and map the exact official OpenClaw runtime display label.
- Audit native-verified capacity changes without a misleading warning; preserve real source conflicts and unverified-change warnings. No context limit is hard-coded.
- Synchronize previously local-only read-only native transcript statistics into the public package. Measure reset-window bytes with complete event identities, invalidate cumulative high-water at reset/compaction boundaries, and preserve valid zeros. Missing data stays unknown.
- Keep explicit legacy JSONL mode; do not bypass native integrity refusals or infer token counts from message usage.
- Include synthetic native SQLite regression tests and CI, updated agent hook, portable install requirements and rebuilt .skill artifact.

Compatibility: native mode was verified with OpenClaw 2026.12.3, its public SQLite read-only SDK and managed Node 24.22.3. The installer copies/verifies files; it does not install OpenClaw/Node, expand permissions or certify a remote Gateway. Older or unsupported SDKs must report unavailable rather than guess. Explicit legacy mode is available for supported JSONL layouts.

Security delta: A02/A08/A10 source validation/error handling; no new dependencies, service, credentials, production writes or configuration changes. Public fixtures contain no real session data. Restore the previous skill backup and hook to roll back an installation; do not reset/delete session data.
