import { test } from 'node:test';
import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';
import { readScopedStats } from '../scripts/session_transcript_stats.mjs';

const scope = {agentId:'main', sessionKey:'agent:main:discord:channel:test', sessionId:'s1', updatedAt:10};
const baseline = {compactionCount:0, totalTokens:123456, totalTokensFresh:true, totalTokensVersion:2,
  contextTokens:500000, contextTokensSource:'resolved-v1', model:'model-test',
  modelProvider:'openai', agentHarnessId:'openclaw'};
function fixture(changes={}) {
  const db = new DatabaseSync(':memory:');
  db.exec(
    'CREATE TABLE session_nodes (session_key TEXT, current_session_id TEXT, updated_at INTEGER, entry_valid INTEGER, entry_json TEXT);' +
    'CREATE TABLE session_windows (session_id TEXT);' +
    'CREATE TABLE session_transcript_cold_archives (session_id TEXT, event_count INTEGER, raw_bytes INTEGER, last_seq INTEGER);' +
    'CREATE TABLE transcript_events (session_id TEXT, seq INTEGER, event_utf8_bytes INTEGER, event_json TEXT);' +
    'CREATE TABLE transcript_event_identities (session_id TEXT, seq INTEGER, event_type TEXT);');
  db.prepare('INSERT INTO session_nodes VALUES (?,?,?,?,?)').run(scope.sessionKey,'s1',10,1,JSON.stringify({...baseline,...changes}));
  db.prepare('INSERT INTO session_windows VALUES (?)').run('s1');
  db.prepare('INSERT INTO transcript_events VALUES (?,?,?,?)').run('s1',0,10,'{}');
  db.prepare('INSERT INTO transcript_event_identities VALUES (?,?,?)').run('s1',0,'message');
  return db;
}
function result(changes={}) {const db=fixture(changes);try{return readScopedStats(db,scope);}finally{db.close();}}

test('native v2 fresh snapshot and verified capacity are accepted',()=>{
  const r=result();assert.equal(r.currentContextTokens,123456);assert.equal(r.contextLimit,500000);
  assert.equal(r.compactionCount,0);assert.equal(r.sizeBytes,10);assert.equal(r.contextFresh,true);
});
for(const v of [1,3,null,'2',2.5]) test('legacy or unknown version rejected: '+v,()=>{
  const r=result({totalTokensVersion:v});assert.equal(r.contextFresh,false);assert.equal(r.currentContextTokens,null);
});
for(const value of [false,null,'true']) test('no inferred freshness: '+value,()=>{
  assert.equal(result({totalTokensFresh:value}).contextFresh,false);
});
for(const value of [-1,12.5,'123456',null]) test('invalid native token count rejected: '+value,()=>{
  assert.equal(result({totalTokens:value}).contextFresh,false);
});
test('zero context and compactions are valid',()=>{
  const r=result({totalTokens:0});assert.equal(r.currentContextTokens,0);assert.equal(r.compactionCount,0);
});
test('empty reset is valid without prior runtime owner',()=>{
  const r=result({totalTokens:0,model:null,modelProvider:null,agentHarnessId:null,contextTokens:null,contextTokensSource:null});
  assert.equal(r.contextFresh,true);assert.equal(r.contextKnownEmpty,true);assert.equal(r.contextLimit,null);
});
for(const changes of [{liveModelSwitchPending:true},{modelOverride:'other'},{providerOverride:'other'},
    {agentRuntimeOverride:'other'},{agentHarnessId:null}]) test('pending or mismatched owner fails closed '+JSON.stringify(changes),()=>{
  const r=result(changes);assert.equal(r.contextFresh,false);assert.equal(r.contextLimit,null);
});
test('unverified capacity does not become a verified limit',()=>{
  assert.equal(result({contextTokensSource:'catalog-unverified'}).contextLimit,null);
});
test('wrong session binding rejected',()=>{
  const db=fixture();try{assert.throws(()=>readScopedStats(db,{...scope,sessionId:'other'}),/SESSION_REBOUND/);}finally{db.close();}
});
test('invalid entry and stale metadata rejected',()=>{
  const db=fixture();try{
    db.exec('UPDATE session_nodes SET entry_valid=0');assert.throws(()=>readScopedStats(db,scope),/SESSION_ENTRY_UNVERIFIED/);
    db.exec('UPDATE session_nodes SET entry_valid=1,updated_at=1');assert.throws(()=>readScopedStats(db,scope),/STALE_LOCAL_SESSION/);
  }finally{db.close();}
});
test('missing identities never use whole-transcript bytes',()=>{
  const db=fixture();try{db.exec('DELETE FROM transcript_event_identities');assert.throws(()=>readScopedStats(db,scope),/INCOMPLETE_EVENT_IDENTITIES/);}finally{db.close();}
});
test('reset window bytes and completed compaction boundary',()=>{
  const db=fixture();try{
    db.prepare('INSERT INTO transcript_events VALUES (?,?,?,?)').run('s1',1,20,'{}');
    db.prepare('INSERT INTO transcript_event_identities VALUES (?,?,?)').run('s1',1,'reset');
    db.prepare('INSERT INTO transcript_events VALUES (?,?,?,?)').run('s1',2,30,'{}');
    db.prepare('INSERT INTO transcript_event_identities VALUES (?,?,?)').run('s1',2,'compaction');
    const r=readScopedStats(db,scope);assert.equal(r.sizeBytes,51);assert.equal(r.resetSeq,1);assert.equal(r.lastCompactionSeq,2);
  }finally{db.close();}
});
