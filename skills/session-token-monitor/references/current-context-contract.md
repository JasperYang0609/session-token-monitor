# Current-context compatibility — 2026-12-19

This note supersedes older version-1 instructions in this skill for OpenClaw 2026.12.3.

- The installed native reader resolveFreshSessionTotalTokens requires totalTokensFresh=true and totalTokensVersion=2. The counter must be a safe nonnegative integer and its provider/model/harness must match the current owner. Legacy v1, absent versions and unknown future versions fail closed. This is versioned current-context metadata, not raw request usage.
- Keep public read-only SDK integrity, owner, schema, session binding, metadata freshness and complete event-identity checks. No direct production DB writes, source adoption, private bundle imports or raw transcript export.
- --status-file accepts plain text or a session_status JSON envelope with ok=true, sessionKey and statusText. Decode JSON before parsing labels; envelope and embedded session identities must agree. Malformed or mismatched envelopes are refused.
- Map the exact official display name OpenClaw Default to native harness openclaw. Do not use fuzzy runtime/model matching.
- Pass the current sample explicitly with --status-file or filtered --status-text. Accept a complete value on either side of `used/limit` even when the other is `?` or `unknown`. An unknown limit never falls back to a previous model window. A completed-compaction mismatch discards the old card values.
- A fresh runtime status remains the fallback when native context is stale or unavailable. Unknown values stay unknown. Native limit provenance must be runtime or resolved-v1.
- A capacity change corroborated by native owner/provenance is recorded as contextLimitChange in JSON/history/audit without a warning banner. Unverified transitions, identity/source conflicts and missing data retain visible diagnostics. Never pin a previous limit to silence an alert.
- Cumulative context remains max(current, previous segment peak), never a sum. Reset/new session and completed compaction invalidate the prior segment. Valid zero tokens and zero compactions remain zero.
- Both Python helper copies and both JS adapter copies must remain byte-identical.

Verification: python3 tests/test_reply_footer_metadata.py (17 tests), node --test tests/session_transcript_stats.test.mjs (25 tests), and fresh exact-session native-only plus JSON-status readback. Tests include malformed JSON, wrong session/model/runtime, stale/native version rejection, zero, reset/compaction, capacity provenance, and identity coverage. Use the installed node 24 runtime for node:sqlite.

Live maintainer validation used exact-session native-only and JSON-status reads. No private snapshots are shipped. Context capacity is discovered at runtime, never pinned to a maintainer-specific value.

Security delta: A02/A08/A10 affected; keep data-source validation and failures closed, preserve real diagnostics. No new dependency, network service, permissions, paid API, schema migration or authentication changes. Test DB writes are isolated in-memory fixtures only. No secrets are included in fixtures.

Rollback: restore only the four script paths from the pre-fix revision, keeping the paired copies identical. Do not reset the worktree or delete session history. Preserve unrelated workspace rules and local edits.
