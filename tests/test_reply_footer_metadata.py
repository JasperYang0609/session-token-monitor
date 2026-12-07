import argparse
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('footer', ROOT / 'scripts/reply_footer.py')
f = importlib.util.module_from_spec(spec)
spec.loader.exec_module(f)
KEY = 'agent:main:discord:channel:test'
ENTRY = {'sessionId': 'session-test', 'agentId': 'main', 'updatedAt': 1,
         '_metadataSource': 'gateway-sessions.describe'}
STATUS = chr(10).join(['🧠 Model: openai/model-test', '📚 Context: 120k/500k (24%)',
    '🧹 Compactions: 0', '🧵 Session: ' + KEY + ' • updated now', '🤖 Runtime: OpenClaw Default'])
STATS = dict(sizeBytes=100, eventCount=1, maxSeq=0, storage='hot',
    source='openclaw-public-sdk-readonly', semantics='reset-window-jsonl-bytes',
    resetSeq=-1, lastCompactionSeq=-1, compactionCount=0,
    compactionSource='native-session-entry', currentContextTokens=123456,
    contextFresh=True, contextKnownEmpty=False, contextLimit=500000,
    contextLimitSource='resolved-v1', contextModel='model-test',
    contextProvider='openai', contextHarness='openclaw')

def args(**kw):
    result = dict(status_text=None, status_file=None, context_tokens=None,
        context_limit=None, token_source=None, sessions_json=None, session_key=KEY,
        to=None, channel_id=None, allow_latest=False, strict=True, model=None,
        runtime=None, compactions=None, no_history=True, audit_log=None,
        history_json=None, drop_ratio=.5, drop_min_previous=20000)
    result.update(kw)
    return argparse.Namespace(**result)

def payload(status=None, **stats):
    with patch.object(f, 'load_footer_sessions', return_value={KEY: dict(ENTRY)}),          patch.object(f, 'native_transcript_stats', return_value=STATS | stats):
        return f.build_payload(args(status_text=status))

class FooterMetadataTests(unittest.TestCase):
    def test_plain_status(self):
        s = f.parse_status_text(STATUS)
        self.assertEqual(s['contextTokens'], 120000)
        self.assertEqual(s['compactions'], 0)
        self.assertEqual(s['model'], 'openai/model-test')
        self.assertEqual(s['runtime'], 'OpenClaw Default')

    def test_json_status_labels_not_contaminated(self):
        s = f.parse_status_text(json.dumps({'ok': True, 'sessionKey': KEY, 'statusText': STATUS}))
        self.assertEqual(s, f.parse_status_text(STATUS))
        self.assertNotIn(chr(92), s['model'])

    def test_json_wrong_identity(self):
        with self.assertRaisesRegex(ValueError, 'identity mismatch'):
            f.parse_status_text(json.dumps({'ok': True, 'sessionKey': KEY + 'x', 'statusText': STATUS}))

    def test_invalid_envelopes_fail_closed(self):
        for obj in [[], {'statusText': STATUS}, {'ok': False, 'sessionKey': KEY, 'statusText': STATUS},
                    {'ok': True, 'sessionKey': KEY, 'statusText': 5}]:
            with self.subTest(obj=obj), self.assertRaises(ValueError):
                f.parse_status_text(json.dumps(obj))
        with self.assertRaises(ValueError):
            f.parse_status_text('{invalid JSON')

    def test_other_session_rejected(self):
        with self.assertRaisesRegex(ValueError, 'different session'):
            payload(STATUS.replace(KEY, KEY + 'x'))

    def test_native_only_exact_context(self):
        p = payload()
        self.assertEqual(p['observedContextTokens'], 123456)
        self.assertEqual(p['contextLimit'], 500000)
        self.assertEqual(p['tokenSource'], 'native-current-context')
        self.assertEqual(p['compactions'], 0)

    def test_runtime_display_alias_keeps_native_precision(self):
        p = payload(json.dumps({'ok': True, 'sessionKey': KEY, 'statusText': STATUS}))
        self.assertEqual(p['observedContextTokens'], 123456)
        self.assertEqual(p['tokenSource'], 'native-current-context')
        self.assertEqual(p['statusMeta']['verifiedContextLimit'], 500000)

    def test_stale_context_uses_status_without_guessing(self):
        self.assertEqual(payload(STATUS, contextFresh=False, currentContextTokens=None)['observedContextTokens'], 120000)
        self.assertIsNone(payload(contextFresh=False, currentContextTokens=None)['observedContextTokens'])

    def test_wrong_runtime_does_not_adopt_native(self):
        p = payload(STATUS.replace('OpenClaw Default', 'Other Runtime'))
        self.assertEqual(p['tokenSource'], 'runtime-status')
        self.assertNotIn('verifiedContextLimit', p['statusMeta'])

    def test_wrong_model_does_not_adopt_native(self):
        p = payload(STATUS.replace('openai/model-test', 'openai/other'))
        self.assertEqual(p['tokenSource'], 'runtime-status')

    def test_conflicting_capacity_still_warns(self):
        p = payload(STATUS.replace('500k', '272k'))
        self.assertEqual(p['contextLimit'], 272000)
        self.assertTrue(any('limit conflict' in w for w in p['warnings']))
        self.assertNotIn('verifiedContextLimit', p['statusMeta'])

    def test_unknown_limit_provenance_is_not_verified(self):
        p = payload(STATUS, contextLimitSource='untrusted')
        self.assertNotIn('verifiedContextLimit', p['statusMeta'])

    def test_counter_never_uses_legacy_billing_value(self):
        a = args()
        used, limit, source, _ = f.resolve_context_tokens(a, ENTRY | {'totalTokens': 999999})
        self.assertIsNone(used)
        self.assertEqual(source, 'unknown')

    def test_history_max_and_boundaries(self):
        with tempfile.TemporaryDirectory() as d:
            a = args(no_history=False, history_json=str(Path(d) / 'history.json'))
            entry = ENTRY | {'resetSeq': -1, 'lastCompactionSeq': -1}
            def sample(value, compactions=0, **changes):
                meta = {'compactions': compactions, 'model': 'openai/model-test'}
                return f.anomaly_warnings(KEY, value, 500000, 'native-current-context', meta, a, entry | changes)[-1]
            self.assertEqual(sample(100000), 100000)
            self.assertEqual(sample(90000), 100000)
            self.assertEqual(sample(90000), 100000)
            self.assertEqual(sample(20000, compactions=1), 20000)
            self.assertEqual(sample(0, compactions=1, resetSeq=20), 0)

    def test_verified_capacity_transition_is_audited_not_alerted(self):
        with tempfile.TemporaryDirectory() as d:
            a = args(no_history=False, history_json=str(Path(d) / 'history.json'))
            entry = ENTRY | {'resetSeq': -1, 'lastCompactionSeq': -1}
            f.anomaly_warnings(KEY, 100000, 272000, 'runtime-status', {'compactions': 0}, a, entry)
            meta = {'compactions': 0, 'verifiedContextLimit': 500000}
            warnings, _, record, _ = f.anomaly_warnings(KEY, 100001, 500000, 'native-current-context', meta, a, entry)
            self.assertFalse(warnings)
            self.assertTrue(record['contextLimitChange']['verified'])

    def test_unverified_capacity_transition_still_warns(self):
        with tempfile.TemporaryDirectory() as d:
            a = args(no_history=False, history_json=str(Path(d) / 'history.json'))
            entry = ENTRY | {'resetSeq': -1, 'lastCompactionSeq': -1}
            f.anomaly_warnings(KEY, 100000, 272000, 'runtime-status', {'compactions': 0}, a, entry)
            warnings, _, _, _ = f.anomaly_warnings(KEY, 100001, 500000, 'runtime-status', {'compactions': 0}, a, entry)
            self.assertTrue(any('limit changed' in w for w in warnings))

    def test_script_copies_identical(self):
        self.assertEqual((ROOT/'scripts/reply_footer.py').read_bytes(),
                         (ROOT/'skills/session-token-monitor/scripts/session_footer.py').read_bytes())
        self.assertEqual((ROOT/'scripts/session_transcript_stats.mjs').read_bytes(),
                         (ROOT/'skills/session-token-monitor/scripts/session_transcript_stats.mjs').read_bytes())

if __name__ == '__main__':
    unittest.main()
