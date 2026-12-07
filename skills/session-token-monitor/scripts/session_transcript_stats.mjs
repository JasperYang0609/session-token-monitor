#!/usr/bin/env node
// Canonical transcript statistics through the public, integrity-checked read-only SDK.
import { createRequire } from 'node:module';
import { pathToFileURL, fileURLToPath } from 'node:url';
import { readFileSync } from 'node:fs';
import path from 'node:path';

export const SOURCE = 'openclaw-public-sdk-readonly';
export const SEMANTICS = 'reset-window-jsonl-bytes';
function fail(code) { throw new Error(code); }
export function validateScope(x) {
  if (!x || typeof x !== 'object' || Array.isArray(x)) fail('INVALID_SCOPE');
  if (typeof x.agentId !== 'string' || !/^[a-z0-9][a-z0-9_-]{0,63}$/.test(x.agentId)) fail('INVALID_AGENT');
  if (typeof x.sessionKey !== 'string' || !x.sessionKey.startsWith('agent:' + x.agentId + ':') || x.sessionKey.length > 2048 || /[\x00-\x1f\x7f]/.test(x.sessionKey)) fail('INVALID_SESSION_KEY');
  if (typeof x.sessionId !== 'string' || !x.sessionId || x.sessionId.length > 256 || /[\x00-\x1f\x7f]/.test(x.sessionId)) fail('INVALID_SESSION_ID');
  if (!Number.isSafeInteger(x.updatedAt) || x.updatedAt < 0) fail('INVALID_METADATA_TIME');
}
export function readScopedStats(db, x) {
  validateScope(x);
  const current = db.prepare("SELECT current_session_id, updated_at, entry_valid, json_extract(entry_json, '$.compactionCount') AS compaction_count, json_type(entry_json, '$.compactionCount') AS compaction_type, json_extract(entry_json, '$.totalTokens') AS context_used, json_type(entry_json, '$.totalTokens') AS context_type, json_type(entry_json, '$.totalTokensFresh') AS freshness_type, json_extract(entry_json, '$.totalTokensVersion') AS token_version, json_extract(entry_json, '$.contextTokens') AS context_limit, json_extract(entry_json, '$.model') AS model, json_extract(entry_json, '$.modelProvider') AS provider, json_extract(entry_json, '$.agentHarnessId') AS harness, json_extract(entry_json, '$.contextTokensSource') AS limit_source, json_extract(entry_json, '$.providerOverride') AS provider_override, json_extract(entry_json, '$.modelOverride') AS model_override, json_extract(entry_json, '$.agentRuntimeOverride') AS harness_override, json_extract(entry_json, '$.liveModelSwitchPending') AS switch_pending FROM session_nodes WHERE session_key = ?").get(x.sessionKey);
  if (current?.current_session_id !== x.sessionId) fail('SESSION_REBOUND');
  if (current.entry_valid !== 1) fail('SESSION_ENTRY_UNVERIFIED');
  if (!Number.isSafeInteger(current.updated_at) || current.updated_at < x.updatedAt) fail('STALE_LOCAL_SESSION');
  if (!db.prepare('SELECT session_id FROM session_windows WHERE session_id = ?').get(x.sessionId)) fail('TRANSCRIPT_MISSING');
  const cold = db.prepare('SELECT event_count, raw_bytes, last_seq FROM session_transcript_cold_archives WHERE session_id = ?').get(x.sessionId);
  const all = cold ?? db.prepare('SELECT COUNT(*) AS event_count FROM transcript_events WHERE session_id = ?').get(x.sessionId);
  const nav = db.prepare("SELECT COUNT(*) AS identity_count, COUNT(DISTINCT seq) AS indexed_count, MAX(CASE WHEN event_type = 'reset' THEN seq END) AS reset_seq FROM transcript_event_identities WHERE session_id = ?").get(x.sessionId);
  // Reset may preserve the session ID. Never treat lifetime bytes as this reset window.
  if (nav.indexed_count !== all.event_count || nav.identity_count !== all.event_count) fail('INCOMPLETE_EVENT_IDENTITIES');
  const resetSeq = nav.reset_seq ?? -1;
  if (!Number.isSafeInteger(resetSeq) || resetSeq < -1) fail('INVALID_RESET_SEQUENCE');
  if (cold && resetSeq >= 0) fail('COLD_RESET_WINDOW_UNAVAILABLE');
  const boundary = db.prepare("SELECT COUNT(*) AS count, MAX(seq) AS last_seq FROM transcript_event_identities WHERE session_id = ? AND seq > ? AND event_type = 'compaction'").get(x.sessionId, resetSeq);
  const row = cold ? {event_count:cold.event_count,size_bytes:cold.raw_bytes,max_seq:cold.last_seq} : db.prepare('SELECT COUNT(*) AS event_count, MAX(seq) AS max_seq, COUNT(COALESCE(event_utf8_bytes, octet_length(event_json))) AS sized_count, COALESCE(SUM(COALESCE(event_utf8_bytes, octet_length(event_json))), 0) + CASE WHEN COUNT(*) > 0 THEN COUNT(*) - 1 ELSE 0 END AS size_bytes FROM transcript_events WHERE session_id = ? AND seq >= ?').get(x.sessionId, Math.max(0, resetSeq));
  if (!cold && row.sized_count !== row.event_count) fail('INCOMPLETE_SIZE_METADATA');
  for (const key of ['event_count','size_bytes']) if (!Number.isSafeInteger(row[key]) || row[key] < 0) fail('INVALID_SIZE_METADATA');
  if (row.event_count > 0 && (!Number.isSafeInteger(row.max_seq) || row.max_seq < 0)) fail('INVALID_SEQUENCE');
  const entryCount = current.compaction_type === 'integer' && Number.isSafeInteger(current.compaction_count) && current.compaction_count >= 0 ? current.compaction_count : null;
  const count = entryCount ?? boundary.count;
  if (!Number.isSafeInteger(count) || count < 0) fail('INVALID_COMPACTION_COUNT');
  // Current-session counter is the native authority; event boundary independently
  // invalidates high-water even if the runtime counter is temporarily unchanged.
  const ownerMatches = [current.provider,current.model,current.harness].every(value => typeof value === 'string' && value.trim()) &&
    !current.switch_pending && (current.provider_override ?? current.provider) === current.provider &&
    (current.model_override ?? current.model) === current.model && (current.harness_override ?? current.harness) === current.harness;
  // OpenClaw 2026.12.3 resolveFreshSessionTotalTokens requires version 2.
  // Reject legacy v1 and unknown future versions; usage alone is not context.
  const validCounter = current.freshness_type === 'true' && current.token_version === 2 && current.context_type === 'integer' && Number.isSafeInteger(current.context_used) && current.context_used >= 0;
  // Native new/reset initialization clears last-run identity and capacity but
  // deliberately publishes a versioned fresh zero, independent of selection.
  const contextKnownEmpty = validCounter && current.context_used === 0 && current.provider === null && current.model === null &&
    current.context_limit === null && current.limit_source === null && !current.switch_pending;
  const contextFresh = validCounter && (ownerMatches || contextKnownEmpty);
  // Count freshness does not establish who resolved the capacity.
  const contextLimit = ownerMatches && ['runtime','resolved-v1'].includes(current.limit_source) && Number.isSafeInteger(current.context_limit) && current.context_limit > 0 ? current.context_limit : null;
  return {ok:true,agentId:x.agentId,sessionKey:x.sessionKey,sessionId:x.sessionId,sizeBytes:row.size_bytes,eventCount:row.event_count,maxSeq:row.max_seq??0,storage:cold?'cold':'hot',source:SOURCE,semantics:SEMANTICS,resetSeq,lastCompactionSeq:boundary.last_seq??-1,compactionCount:count,compactionSource:entryCount === null?'verified-transcript-events':'native-session-entry',compactionEventCount:boundary.count,currentContextTokens:contextFresh?current.context_used:null,contextFresh,contextKnownEmpty,contextLimit,contextLimitSource:contextLimit===null?null:current.limit_source,contextModel:typeof current.model==='string'?current.model:null,contextProvider:typeof current.provider==='string'?current.provider:null,contextHarness:typeof current.harness==='string'?current.harness:null,metadataUpdatedAt:current.updated_at};
}
export async function collectStats(scope, packageRoot) {
  validateScope(scope);
  if (!path.isAbsolute(packageRoot)) fail('INVALID_PACKAGE_ROOT');
  const pkg = JSON.parse(readFileSync(path.join(packageRoot, 'package.json'), 'utf8'));
  if (pkg.name !== 'openclaw' || !pkg.exports?.['./plugin-sdk/sqlite-runtime']) fail('UNSUPPORTED_PUBLIC_SDK');
  const require = createRequire(path.join(packageRoot, 'package.json'));
  const sdk = await import(pathToFileURL(require.resolve('openclaw/plugin-sdk/sqlite-runtime')).href);
  if (typeof sdk.withFreshOpenClawAgentDatabaseReadOnly !== 'function') fail('UNSUPPORTED_PUBLIC_SDK');
  // A fresh snapshot preserves schema/owner/quarantine checks, opens read-only,
  // and never creates, registers, migrates, adopts, or restores a live store.
  const result = sdk.withFreshOpenClawAgentDatabaseReadOnly(({db}) => readScopedStats(db, scope), {agentId:scope.agentId}, {snapshot:true});
  if (!result.found) fail('STORE_UNAVAILABLE');
  return result.value;
}
if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    const input = readFileSync(0, 'utf8');
    if (Buffer.byteLength(input) > 8192) fail('INPUT_TOO_LARGE');
    console.log(JSON.stringify(await collectStats(JSON.parse(input), process.argv[2] ?? '')));
  } catch (error) {
    const message = String(error?.message ?? '');
    const code = /^[A-Z][A-Z0-9_]{0,63}$/.test(message) ? message : 'READ_ONLY_STATS_FAILED';
    console.log(JSON.stringify({ok:false,errorCode:code}));
    process.exitCode = 1;
  }
}
