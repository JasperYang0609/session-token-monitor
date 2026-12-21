# session-token-monitor

## 客戶直接安裝 · v0.2.2

請在暫存下載目錄執行。以下適用 macOS／Linux 預設工作區；自訂工作區請先向管理員確認位置。保留 v0.2.2 原版，使用專案安裝器一併裝好技能和頁尾規則，不必手改 AGENTS.md。

```sh
git clone --depth 1 --branch v0.2.2 https://github.com/JasperYang0609/session-token-monitor.git session-token-monitor-0.2.2 &&
  cd session-token-monitor-0.2.2 &&
  python3 install.py --workspace "$HOME/.openclaw/workspace" &&
  python3 install.py --workspace "$HOME/.openclaw/workspace" --check
```

若同名下載目錄已存在或出現 `INSTALL_FAILED`，請先停止，勿直接複製覆蓋。非預設工作區需在兩處 `--workspace` 指定同一位置。

先確認目前使用的工作區。安裝器會備份既有版本、保留其他規則並加入頁尾指引，看到 `INSTALL_OK`、`VERIFY_OK` 及 `CHECK_OK` 才算完成。請用新對話確認頁尾。真實統計另需相容的本機 Gateway；無法驗證時保留未知值，不推算容量。

OpenClaw skill for cumulative session-context monitoring, transcript-size footers, and source diagnostics.

## Version 0.2.2 — keep context usage when capacity is unknown

See [CHANGELOG.md](CHANGELOG.md) for fixes and the detailed [數值來源與客戶安裝驗收](skills/session-token-monitor/references/metrics-and-install-verification.md) guide. It maps every footer value to its authoritative fields, formulas, reset/compaction rules and acceptance commands. Native statistics require a local compatible OpenClaw Gateway, Python 3.9+, Node 24.22.3+ and the public `openclaw/plugin-sdk/sqlite-runtime` read-only accessor. Verified with OpenClaw 2026.12.3; older/unsupported SDKs report unavailable rather than guessed values. This release does not enlarge any model context window.

## Recommended install

The installer makes the decisions for you: it finds the workspace, preserves
existing agent rules, backs up an older install, installs the skill and hook,
then verifies both before reporting success.

```bash
python3 install.py
```

If OpenClaw uses a non-default workspace:

```bash
python3 install.py --workspace /path/to/openclaw-workspace
```

Only treat the install as successful when the command prints both `INSTALL_OK`
and `VERIFY_OK`. Then start a new session or reload OpenClaw so the skill catalog
refreshes.

For AI agents, use the installer instead of copying files or editing `AGENTS.md`
manually. If installation fails, report the single `INSTALL_FAILED` line; do not
improvise a different install path.

Verify an existing installation without changing it:

```bash
python3 install.py --check
```

## Manual install fallback

If the automatic workspace detection cannot support a non-standard layout,
copy `skills/session-token-monitor` into the workspace `skills/` directory,
then run its hook installer:

```bash
cd /path/to/openclaw-workspace
python3 skills/session-token-monitor/scripts/install_agent_hook.py AGENTS.md
```

## Install from packaged skill

The packaged artifact is:

```text
dist/session-token-monitor.skill
```

A `.skill` file is a zip archive. If your OpenClaw setup does not provide a direct local `.skill` installer, unzip it and place the contained `session-token-monitor/` folder under your workspace `skills/` directory. Then run the hook installer above.

## What it does

- Adds mandatory reply footer rules: transcript size + cumulative Context high-water + current-session compaction count
- Keeps normal replies quiet at every context size while preserving data-integrity diagnostics
- Provides a Python standard-library helper plus installed OpenClaw/Node adapter: `scripts/session_footer.py` that requires an exact session selector by default and avoids single-call token totals
- Provides an idempotent hook installer: `scripts/install_agent_hook.py`
- Avoids storing or printing API keys, tokens, cookies, or recovery codes


## Diagnostics and anomaly warnings

The helper refuses to guess cumulative context from per-call usage fields. It parses a fresh runtime Context sample via `--status-text` / `--status-file`, then keeps the highest trusted sample for the current Session and compaction segment. Lower samples do not make the footer go backward. Reset/new Session or a changed compaction count starts a new segment. History and audit files are owner-only, and history updates use atomic replacement. Use `--audit-log <path>` for customer troubleshooting.

Pass the fresh card for the **same session** every time. When no private status file is available, use `--status-text` with only the Session, Model, Runtime, Context and Compactions lines present, never authentication or account information. The helper still prefers verified native precision. With valid boundaries but no native count, `76k/?` is a usable observation; without verified capacity a new segment displays `76K / unknown`. A missing usage value is not a zero. The hook instructs the agent; it is not a background collector. Re-run the installer when updating so both the helper and the hook change.

## Agent hook

The installer adds this marker block to `AGENTS.md` or another always-loaded instruction file:

```md
<!-- session-token-monitor:start -->
Before every final reply, use `session-token-monitor`. Fetch fresh session_status and pass it to the helper with the exact --session-key. Use a private --status-file or, when no file is provided, --status-text with only the fresh Session, Model, Runtime, Context and Compactions lines present. Preserve ? on either side, omit absent fields, never pass credentials or reuse an old card. Append the helper's transcript/cumulative-context/compaction lines and diagnostics unchanged. Prefer verified native values. Zero is valid; never guess. Context is the observed segment maximum, never summed usage. Reset/new session and completed compaction start a new segment. Intermediate status cards need no footer.
<!-- session-token-monitor:end -->
```

The full monitoring logic remains in the skill. The hook is intentionally thin so updates stay centralized.

## Publish safety

Before publishing, scan for secrets. This repository should not contain API keys, OAuth tokens, cookies, recovery codes, `.env`, local config, transcripts, or customer memory files.

## Maintainer use of Codex

This project is maintained as part of the OpenClaw ecosystem. We plan to use Codex to review pull requests, improve compatibility with OpenClaw session/runtime changes, expand safety checks for transcript and token footers, and keep installation documentation current.

API-assisted maintenance should focus on issue triage, regression tests, documentation updates, and release notes. Codex should not be used to collect, store, or reveal private transcripts, API keys, OAuth tokens, cookies, or recovery codes.

## Token source rules

Use fresh runtime/session status `📚 Context: <used>/<limit>` or verified version-2 native current-context metadata for each observed sample. Native owner, freshness, capacity provenance and complete transcript identities are checked. JSON status envelopes are decoded before parsing, with session identity checks. Verified capacity updates are audited without a warning banner; real conflicts still warn. The footer displays the trusted high-water mark since the current Session or compaction segment began; it is not a sum of repeated API usage. Do not display message API `usage.totalTokens` as cumulative context. The compaction footer prefers the verified native `compactionCount`, or the verified event-index fallback when native count is absent. Only without native statistics does it use a fresh supplied status or explicit legacy entry. Missing counts remain unknown.

For automation, pass fresh status with `--status-file`, or verified runtime values into the helper:

```bash
python3 skills/session-token-monitor/scripts/session_footer.py \
  --session-key 'agent:main:discord:channel:123' \
  --context-tokens 101000 \
  --context-limit 272000
```

Default native mode requires `--session-key`. Other selectors apply only with an explicit `--sessions-json` legacy index. Legacy mode measures regular JSONL files only and needs a fresh status/compaction count; missing counts stay unknown. Native SDK/integrity failures are never silently retried using legacy state.

## Maintainer verification

```bash
python3 -m unittest discover -s tests -p 'test_*.py' -v
python3 -m py_compile skills/session-token-monitor/scripts/*.py scripts/*.py tests/*.py
node --test tests/session_transcript_stats.test.mjs
python3 scripts/build_skill_archive.py --check
```

Rebuild the packaged skill after source changes with `python3 scripts/build_skill_archive.py`.

Before pushing, accumulate a reviewable change and run `bash scripts/check_push.sh`. Non-main branches run Branch Check; pull requests and `main` run full CI. An open PR suppresses duplicate branch tests, superseded runs are cancelled, and genuine failure notifications remain enabled.
