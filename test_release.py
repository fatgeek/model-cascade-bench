"""Regression checks. Provider calls are mocked or replayed locally."""
from collections import Counter
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

import confirmation
import deadline_live as live
import release_audit as audit
import release_format as fmt
import release_matrix as acq
import release_replay as replay
import release_rc4 as rc


class RoutingTests(unittest.TestCase):
    def test_inconsistent_calibration_baseline_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            package = Path(tmp)/'rc4'
            shutil.copytree(rc.source,package)
            path = package/'metrics.json'
            data = json.loads(path.read_text())
            data['calibration_baseline'] = 'or-haiku'
            path.write_text(json.dumps(data))
            result = subprocess.run([sys.executable, str(package/'verify.py')],
                                    capture_output=True, text=True)
            self.assertNotEqual(result.returncode,0)
            self.assertIn('Calibration baseline mismatch',result.stderr)

    def test_primary_timeout_cannot_score_late_answer(self):
        def delayed(*args):
            time.sleep(.06)
            return dict(http_status=200, correct=True, confidence=.99, chosen_index=0, error=None)

        with tempfile.TemporaryDirectory() as tmp:
            key = Path(tmp)/'dummy'
            key.write_text('offline-test-marker')
            run = Path(tmp)/'test'
            with (patch.dict(os.environ,JEV_KEY_FILE=str(key)), patch.object(live.bench,'key',return_value='test-token'),
                  patch.object(live,'heldout_plan',return_value=([],[dict(id='or-gptoss')],[])),
                  patch.object(live.jev,'attempt',side_effect=delayed), patch.object(live,'DEADLINE',.01),
                  patch.object(live.http.client,'HTTPSConnection'), patch.object(live.pilot,'attempt') as backup):
                live.run([dict(id='unit',category='math',family='unit')],dataset=key,output=run,opener=Mock())
                backup.assert_not_called()
            events = replay.read(run/'events.jsonl')
            published, late, finish = events[-3:]
            self.assertEqual(published['selected'],'timeout')
            self.assertFalse(published['correct'])
            self.assertTrue(late['jev']['correct'])
            self.assertEqual(finish['primary_timeouts'],1)

    def test_optimized_python_fails_before_spend(self):
        proc = subprocess.run([sys.executable,'-O','-c',
            'import release_audit as a; a.confirmation.verify=lambda:exit(7); a.run()'],
            capture_output=True,text=True,cwd=rc.root)
        self.assertEqual(proc.returncode,1)
        self.assertIn('without optimization',proc.stderr)

    def test_threshold_and_invalid_backup(self):
        primary = dict(choice=0,confidence=.7,correct=True,cost_usd=.10,latency_s=.1,retry_inclusive_s=4)
        invalid = dict(primary,choice=None,correct=False,cost_usd=.20)
        matrix = replay.final_attempts({'a':{'x':primary},'b':{'x':invalid}})
        for confidence,flag in ((.699,True),(.70,False),(.701,False),(None,True)):
            matrix['a']['x']['confidence'] = confidence
            result = replay.replay(replay.Policy('a','b',.70),matrix,['x'])['x']
            self.assertEqual(result['backup'],flag)
            self.assertTrue(result['correct'])
            self.assertAlmostEqual(result['cost'],.30 if flag else .10)
            self.assertAlmostEqual(result['time'],.2 if flag else .1)

    def test_options_only_balance(self):
        rows = []
        for prompt,options,answer in confirmation.logic_blocks(confirmation.random.Random(5)):
            rows.append(dict(category='logic',choices=options,correct_index=options.index(answer)))
        confirmation.check_logic(rows)
        self.assertEqual(sum(row['correct_index']==0 for row in rows),4)
        rows[0]['correct_index'] = rows[1]['correct_index']
        with self.assertRaises(ValueError):
            confirmation.check_logic(rows)

    def test_ambiguous_json(self):
        self.assertIsNone(fmt.embedded_response('{"answer":"A"} {"answer":"D"}'))

    def test_policy_hash(self):
        for folder in ('release-candidate','release-candidate-four-model'):
            root = rc.root/folder
            digest = json.loads((root/'metrics.json').read_text())['audit']['frozen_policy_sha256']
            self.assertEqual(replay.digest(root/'frozen-policies.json'),digest)


@unittest.skipUnless((audit.CONFIRM_RUN/'summary.json').exists(),'requires private acquisition journals')
class JournalTests(unittest.TestCase):
    def test_confirmation_prices_match_reported_costs(self):
        totals = {'or-gptoss':(30054,12799), 'or-haiku':(30201,14301)}
        for name,expected in totals.items():
            events = replay.read(audit.CONFIRM_RUN/f'{name}.jsonl')
            calls = [e for e in events if e['event']=='attempt_result' and e['status']==200]
            self.assertEqual(len(calls),128)
            counts = [(e['usage']['prompt_tokens'], e['usage']['completion_tokens']) for e in calls]
            self.assertEqual(tuple(map(sum,zip(*counts))),expected)
            input_rate,output_rate = (.077,.385) if name=='or-gptoss' else (.10,.50)
            for (inp,out),call in zip(counts,calls):
                self.assertAlmostEqual((inp*input_rate+out*output_rate)/1e6,
                                       call['reported_cost_usd'],places=12)

    def test_reused_completions_and_parser(self):
        rows = replay.read(acq.REVISED)
        models = replay.corrected_matrix(rows,replay.load_matrix(rows)[0])
        ids = [q['id'] for q in rows if q['split']=='test']
        old = models['or-gptoss']
        self.assertEqual(Counter(old[i]['source'] for i in ids)['v02-serial-recovery'],61)
        self.assertEqual(sum(old[i]['correct'] for i in ids),780)
        fixed,_ = fmt.recover(acq.RUN,models,rows)
        for qid in ('v02-math-086','v02-error_detection-051'):
            self.assertIsNone(fixed['or-gptoss'][qid]['choice'])
            self.assertGreater(old[qid]['cost_usd'], .001)
        self.assertEqual(sum(fixed['or-haiku'][i]['correct'] for i in ids),798)

    def test_locked_confirmation(self):
        scores = rc.confirmation()
        self.assertEqual(scores['scores']['cheapest']['correct'],127)
        self.assertEqual(scores['scores']['alternative']['backup_calls'],50)
        self.assertEqual(scores['by_category']['logic']['choices_only']['correct'],4)

    def test_historical_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)/'r3'
            replay.analyze(directory,historical=True)
            for name in ('summary.json','frozen-policies.json'):
                self.assertEqual((directory/name).read_bytes(),(audit.LOCKED.parent/name).read_bytes())


if __name__=='__main__':
    unittest.main()
