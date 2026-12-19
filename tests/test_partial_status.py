"""Synthetic runtime cards only. No live sessions or provider calls."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_reply_footer_metadata import ENTRY, KEY, ROOT, STATS, args, f


def card(pair, count=3, key=KEY):
    return (f'🧠 Model: openai/model-test · pinned session\n📚 Context: {pair}\n'
            f'🧹 Compactions: {count}\n🧵 Session: {key} • updated now\n🤖 Runtime: OpenClaw Default')


class PartialStatusTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.history = Path(tmp.name) / 'history.json'
        self.options = args(no_history=False, history_json=str(self.history))

    def run_card(self, text, **changes):
        stats = STATS | dict(contextFresh=False, currentContextTokens=None,
                             contextLimit=None, contextLimitSource=None,
                             compactionCount=3, lastCompactionSeq=30) | changes
        self.options.status_text = text
        with patch.object(f, 'load_footer_sessions', return_value={KEY: dict(ENTRY)}), \
                patch.object(f, 'native_transcript_stats', return_value=stats):
            return f.build_payload(self.options)

    def test_used_survives_unknown_limit_and_keeps_verified_segment(self):
        result = self.run_card(card('76k/?'))
        self.assertEqual(result['contextLine'], '📊 累積 Context：76K / unknown')
        self.assertEqual(result['tokenSource'], 'runtime-status')
        self.assertEqual(result['observedContextTokens'], 76000)
        self.assertIsNone(result['contextLimit'])
        self.assertFalse(result['warnings'])
        self.assertEqual(self.run_card(card('62k/unknown'))['cumulativeContextTokens'], 76000)
        new = self.run_card(card('0/?', 4), compactionCount=4, lastCompactionSeq=40)
        self.assertEqual(new['cumulativeContextTokens'], 0)
        self.assertFalse(new['warnings'])

    def test_partial_json_status_file_and_verified_capacity(self):
        path = self.history.with_name('status.json')
        path.write_text(json.dumps(dict(ok=True, sessionKey=KEY, statusText=card('76.5K / UNKNOWN'))))
        self.options.status_file = str(path)
        result = self.run_card(None, contextLimit=272000, contextLimitSource='runtime')
        self.assertEqual(result['observedContextTokens'], 76500)
        self.assertEqual(result['statusMeta']['verifiedContextLimit'], 272000)
        self.assertEqual(result['tokenSource'], 'runtime-status')

    def test_native_precision_wins_without_a_limit(self):
        result = self.run_card(card('76K/?'), contextFresh=True, currentContextTokens=75980)
        self.assertEqual(result['tokenSource'], 'native-current-context')
        self.assertEqual(result['observedContextTokens'], 75980)
        self.assertIsNone(result['contextLimit'])

    def test_unknown_used_stays_unknown_without_overwriting_history(self):
        self.run_card(card('90k/272k'))
        before = self.history.read_bytes()
        for pair in ('?/272k', '?/?', 'unknown/unknown', '76K/?invalid', '76K/unknownX', '76K/5bogus'):
            with self.subTest(pair=pair):
                result = self.run_card(card(pair))
                self.assertIsNone(result['observedContextTokens'])
                self.assertIsNone(result['cumulativeContextTokens'])
                self.assertTrue(any('token unavailable' in w for w in result['warnings']))
                self.assertEqual(self.history.read_bytes(), before)

    def test_old_capacity_is_not_reused_after_a_model_switch(self):
        self.run_card(card('76k/500k'))
        switched = card('77k/?').replace('model-test', 'other-model')
        result = self.run_card(switched, contextLimit=500000, contextLimitSource='runtime')
        self.assertIsNone(result['contextLimit'])
        self.assertEqual(result['observedContextTokens'], 77000)
        old = {'contextTokens': 500000, 'totalTokens': 999999}
        used, limit, _, _ = f.resolve_context_tokens(args(status_text=switched), old)
        self.assertEqual((used, limit), (77000, None))

    def test_unrelated_card_is_rejected_before_history(self):
        with self.assertRaisesRegex(ValueError, 'different session'):
            self.run_card(card('76K/?', key=KEY+'-other'))
        self.assertFalse(self.history.exists())

    def test_do_not_seed_a_new_segment_from_a_pre_compaction_card(self):
        result = self.run_card(card('76k/?', 3), compactionCount=4, lastCompactionSeq=40)
        self.assertIsNone(result['observedContextTokens'])
        self.assertTrue(result['warnings'])
        self.assertFalse(self.history.exists())

    def test_hook_requires_fresh_status_even_without_a_status_file(self):
        script = ROOT / 'skills/session-token-monitor/scripts/install_agent_hook.py'
        hook = script.read_text().split('BLOCK = ', 1)[1].split('{END}', 1)[0]
        for flag in ('--session-key', '--status-file', '--status-text'):
            self.assertIn(flag, hook)


if __name__ == '__main__':
    unittest.main()
