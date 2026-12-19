---
name: session-token-monitor
description: "Mandatory OpenClaw reply-footer workflow: track transcript bytes, cumulative context high-water and completed compactions without exposing secrets or guessing usage."
---

# Session Token Monitor

Version: 0.2.2

## Every-reply workflow

Fetch fresh session_status, then run this skill's scripts/session_footer.py with the exact --session-key **and pass that fresh sample**. Use a private --status-file or, if no file is provided, --status-text containing only the Session, Model, Runtime, Context and Compactions lines present in this reply's status. Pass these as data, not shell code. Never include auth, credentials or routing details. Keep partial readings such as `76k/?`; omit absent fields, including an omitted zero compaction count. Do not carry forward previous cards or guess missing values. The helper prioritizes exact native metadata via the official sessions.describe CLI and the installed public read-only SDK. Never query or export raw transcript bodies for a footer.

Normal footer (three lines, helper output unchanged):

    📝 Transcript: <size> MB｜<level>
    📊 累積 Context：<rounded K> / <rounded limit K>
    🧹 對話壓縮：<count> 次

## Data contract

- Current context is a versioned native snapshot, not a live tokenizer or billing total. For OpenClaw 2026.12.3 require totalTokensFresh=true, totalTokensVersion=2, a valid nonnegative integer and matching provider/model/harness. Reject v1 and unknown future versions; use a fresh supplied runtime status if native context is unavailable.
- --status-file accepts plain status text or a JSON envelope with ok=true, sessionKey and statusText. Embedded and envelope identities must agree with the selected session. Decode JSON before extracting labels.
- The exact official label OpenClaw Default maps to native harness openclaw. Do not fuzzy-match model/runtime identities.
- Capacity must come from current runtime status or verified native runtime/resolved-v1 provenance. Never pin a prior model's window or infer capacity from usage. Legitimate verified capacity changes are audited without a warning banner; unverified changes and source conflicts still warn.
- Cumulative Context is the segment's observed max, not summed request usage. New session, reset sequence, compaction count or completed compaction sequence starts a new segment. Never silently reuse stale history as a fresh sample. Exact occupancy remains in JSON diagnostics.
- Parse usage and capacity independently. `76k/?` still provides usage; display `76K / unknown` if no compatible verified capacity exists and this is the segment maximum. A status from a different completed-compaction count cannot seed the current segment. Missing context or compaction count stays unknown. Zero tokens and zero compactions are valid. Routine capacity warnings are disabled; preserve source/identity/integrity diagnostics.
- Transcript is JSONL-equivalent UTF-8 bytes since the latest persisted reset marker, not DB size or tokens. Reset may keep the same session ID. Compaction does not erase transcript bytes. Require complete verified event identities. Cold reset windows fail closed if exact bytes are unavailable; never hydrate archives or use lifetime bytes as reset bytes.
- Transcript levels use unrounded bytes/1024²: <2 MB 輕微; 2–<6 MB 中度; 6–<12 MB 擁擠; >=12 MB 極限. Display two decimal MB.

## Runtime requirements and refusal behavior

Run on the local Gateway host with Python 3.9+, a working OpenClaw CLI, Node 24.22.3+ and the public openclaw/plugin-sdk/sqlite-runtime export with withFreshOpenClawAgentDatabaseReadOnly. Native mode is verified with OpenClaw 2026.12.3; version alone is not proof of SDK availability. Remote-only CLI installs, unsupported launchers/SDKs, stale metadata, schema/owner/integrity/quarantine refusals are not bypassed. No DB writes, migrations, adoption, private hashed imports or automatic retries.

The default requires exact --session-key. --channel-id, --to and --allow-latest are legacy selectors only when --sessions-json explicitly selects a legacy index. Legacy mode measures only regular .jsonl files (no symlinks or database-size fallback); supply fresh status or --compactions. Missing counts are unknown, never default zero. Unsupported native statistics produce an unavailable diagnostic; --strict exits nonzero. Explain that blocker rather than silently switching data sources.

## Usage

From the target workspace:

    python3 skills/session-token-monitor/scripts/session_footer.py --session-key 'agent:main:discord:channel:123' --status-file /path/to/fresh-status.json

Options:
- --json: exact current sample, cumulative high-water, source, boundaries and warnings.
- --status-text / --status-file: fresh runtime Context/model/runtime/compaction sample.
- --context-tokens / --context-limit / --compactions: explicit verified runtime values, not guesses. Native verified metadata has priority when compatible.
- --history-json: override owner-only atomic history (default ~/.openclaw/session-token-monitor/history.json).
- --audit-log: opt-in local diagnostics; never publish real audit/history files.
- --no-history: no history read/write; displays 本輪 Context rather than cumulative.
- --strict: refuse when exact transcript statistics cannot be inspected.
- --sessions-json: explicit legacy index, never an automatic workaround for a native safety refusal.

When asked about token/session/quota health, fetch current runtime facts and report only available information. Do not invent plan quotas or propose reset/compaction unless asked. Keep final replies concise; intermediate status cards need no footer.

## Agent hook and installation

Use the repository installer python3 install.py (or --workspace /path/to/workspace). It installs this skill and the minimal always-loaded AGENTS.md hook, backs up prior installs, preserves unrelated rules and verifies both. Require INSTALL_OK plus VERIFY_OK. --check is read-only. A fresh session may be needed for catalog refresh; do not restart the Gateway automatically.

Manual fallback: run python3 skills/session-token-monitor/scripts/install_agent_hook.py AGENTS.md. Re-running updates only its marker block. The hook makes models remember the workflow; it is not runtime middleware and does not itself execute the helper. For uninstall remove the marker block and skill directory, preserving other rules.

## Safety and verification

No keys, tokens, cookies, private config, customer memory, transcript bodies or real session snapshots belong in the package. Never echo stderr containing private paths/provider logs in a chat footer. Keep both Python entrypoints and both JS adapters byte-identical in the source repository.

Read references/metrics-and-install-verification.md for exact data sources, formulas, cumulative semantics and customer acceptance. See references/current-context-contract.md for compatibility and references/publish-checklist.md for packaging. Native boundary data missing during SDK failure makes cumulative Context unknown and does not update history; recovery retains the previous segment peak unless a verified boundary changed. Run the repository Python suite, Node synthetic SQLite suite and deterministic archive check; perform a fresh exact-session live readback before claiming native compatibility. All public test fixtures are synthetic.
