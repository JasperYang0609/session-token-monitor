# Publish checklist

- Declare the version in SKILL.md and CHANGELOG.md; document native SDK/Node requirements and explicit legacy mode. Do not claim installation success is runtime compatibility.
- Required package: SKILL.md, scripts/session_footer.py, scripts/session_transcript_stats.mjs, scripts/install_agent_hook.py, and portable references. No backup files or caches.
- Python helpers and JS adapters must be byte-identical across repository and skill copies.
- Run Python synthetic suite, node --test tests/session_transcript_stats.test.mjs, compile Python, git diff --check, and deterministic archive build/check.
- Installer tests must verify missing required adapter rejection, idempotence, backup/update, rollback and unrelated AGENTS.md preservation in temporary workspaces only.
- Verify JSON status identity/label parsing, fresh v2 metadata and refusal of stale/unknown versions, valid zeros, unverified capacity rejection, reset/compaction boundaries, complete event identities and native refusal without retries/fallback.
- A verified capacity change must be audited, not warned; unverified changes/source conflicts remain visible. Missing context and compactions stay unknown.
- Run a fresh exact-session native and JSON-status readback on a compatible host. Do not include the real status/history/audit output in Git or the skill archive.
- Scan tracked files and archive contents for actual credentials, private keys, cookies, local config, real session IDs/channel IDs, local home paths, logs and customer data. Synthetic examples and credential variable names alone are not secrets.
- Rebuild dist/session-token-monitor.skill; check byte-for-byte reproducibility and extracted installation in an isolated temporary workspace.
- Require passing exact-head GitHub checks before merge. Tag the merged source, attach the matching archive plus SHA256SUMS, and re-download publicly to verify hashes. Retain previous Git history/backups for rollback.
