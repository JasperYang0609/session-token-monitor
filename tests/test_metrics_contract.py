"""Synthetic metric/installation contract: no production state or network."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from test_reply_footer_metadata import f, args, KEY, ENTRY, STATS, ROOT

class MetricContractTests(unittest.TestCase):
    def sample(self, directory, used, **changes):
        with patch.object(f, 'load_footer_sessions', return_value={KEY: dict(ENTRY)}),              patch.object(f, 'native_transcript_stats', return_value=STATS | {'currentContextTokens': used} | changes):
            return f.build_payload(args(no_history=False, history_json=str(directory/'history.json')))

    def test_repeat_and_lower_samples_are_max_never_sum(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            actual=[self.sample(p,n)['cumulativeContextTokens'] for n in [81000,95000,90000,95000]]
            self.assertEqual(actual,[81000,95000,95000,95000])
            self.assertNotEqual(actual[-1],sum([81000,95000,90000,95000]))

    def test_unknown_does_not_present_history_as_current(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);self.sample(p,95000)
            before=(p/'history.json').read_bytes()
            unknown=self.sample(p,None,contextFresh=False)
            self.assertIsNone(unknown['cumulativeContextTokens'])
            self.assertIn('unknown',unknown['contextLine'])
            self.assertEqual((p/'history.json').read_bytes(),before)

    def test_completed_compaction_starts_new_segment(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);self.sample(p,95000)
            result=self.sample(p,40000,compactionCount=1,lastCompactionSeq=20)
            self.assertEqual(result['cumulativeContextTokens'],40000)
            self.assertEqual(result['compactions'],1)

    def test_event_boundary_resets_even_if_counter_not_yet_changed(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);self.sample(p,95000)
            result=self.sample(p,40000,lastCompactionSeq=20)
            self.assertEqual(result['cumulativeContextTokens'],40000)

    def test_reset_same_session_id_starts_new_segment(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);self.sample(p,95000)
            result=self.sample(p,0,resetSeq=21)
            self.assertEqual(result['cumulativeContextTokens'],0)

    def failed_native_sample(self, directory):
        entry=dict(ENTRY,compactionCount=0)
        status='📚 Context: 90k/500k'+chr(10)+'🧹 Compactions: 0'
        with patch.object(f, 'load_footer_sessions', return_value={KEY:entry}),              patch.object(f, 'native_transcript_stats', side_effect=ValueError('STATS_UNAVAILABLE')):
            return f.build_payload(args(no_history=False,strict=False,status_text=status,
                history_json=str(directory/'history.json')))

    def test_sdk_failure_then_recovery_never_lowers_saved_peak(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);self.sample(p,100000)
            before=(p/'history.json').read_bytes()
            unknown=self.failed_native_sample(p)
            self.assertEqual(unknown['observedContextTokens'],90000)
            self.assertIsNone(unknown['cumulativeContextTokens'])
            self.assertTrue(any('segment unavailable' in w for w in unknown['warnings']))
            self.assertEqual((p/'history.json').read_bytes(),before)
            recovered=self.sample(p,90000)
            self.assertEqual(recovered['cumulativeContextTokens'],100000)

    def test_unknown_boundary_does_not_hide_same_id_reset(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);self.sample(p,100000)
            unknown=self.failed_native_sample(p)
            self.assertIsNone(unknown['cumulativeContextTokens'])
            recovered=self.sample(p,0,resetSeq=21,compactionCount=0)
            self.assertEqual(recovered['cumulativeContextTokens'],0)

    def test_levels_use_exact_unrounded_mib(self):
        for byte_count,level in [(0,'輕微'),(2*1048576-1,'輕微'),(2*1048576,'中度'),
                (6*1048576-1,'中度'),(6*1048576,'擁擠'),(12*1048576-1,'擁擠'),(12*1048576,'極限')]:
            with self.subTest(bytes=byte_count):
                self.assertEqual(f.classify_transcript(byte_count/1048576),level)

    def test_exact_bytes_and_rounded_k_are_separate(self):
        with tempfile.TemporaryDirectory() as d:
            result=self.sample(Path(d),81456,sizeBytes=3*1048576+1000)
            self.assertEqual(result['sizeBytes'],3*1048576+1000)
            self.assertEqual(result['sizeMb'],3.0)
            self.assertEqual(result['level'],'中度')
            self.assertEqual(result['observedContextTokens'],81456)
            self.assertEqual(result['contextLine'],'📊 累積 Context：81K / 500K')

    def test_installed_helper_preserves_cumulative_across_processes(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);workspace=root/'workspace';workspace.mkdir()
            (workspace/'AGENTS.md').write_text('# Keep existing rules\n')
            subprocess.run(['python3',str(ROOT/'install.py'),'--workspace',str(workspace)],
                check=True,capture_output=True,text=True)
            transcript=root/'synthetic.jsonl';transcript.write_text('{}\n')
            sessions=root/'sessions.json'
            sessions.write_text(json.dumps({KEY:{'sessionId':'synthetic-s1','sessionFile':str(transcript),
                'compactionCount':0,'contextTokens':500000,'totalTokens':999999}}))
            helper=workspace/'skills/session-token-monitor/scripts/session_footer.py'
            values=[]
            for n in [81000,95000,90000,95000]:
                output=subprocess.check_output(['python3',str(helper),'--session-key',KEY,
                    '--sessions-json',str(sessions),'--context-tokens',str(n),'--context-limit','500000',
                    '--history-json',str(root/'history.json'),'--json','--strict'],text=True)
                result=json.loads(output)
                self.assertEqual(result['observedContextTokens'],n)
                values.append(result['cumulativeContextTokens'])
            self.assertEqual(values,[81000,95000,95000,95000])
            self.assertIn('# Keep existing rules',(workspace/'AGENTS.md').read_text())
            self.assertTrue((workspace/'skills/session-token-monitor/scripts/session_transcript_stats.mjs').is_file())

if __name__ == '__main__':
    unittest.main()
