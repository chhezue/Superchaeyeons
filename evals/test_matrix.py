"""외부 설치나 모델 없이 비교기의 판정 오류를 검출한다."""
import unittest
import json
from collect import collect
from matrix import schedule, scenarios, grade, simulate, export_task, respond, stage, ARMS
from pathlib import Path
import tempfile


class Matrix(unittest.TestCase):
    def test_balanced(self):
        runs = list(schedule(3))
        self.assertEqual(len(set(runs)), 180)
        for index in range(3):
            self.assertEqual(len({r[2] for r in runs[index::60]}), 3)

    def test_oracles(self):
        self.assertEqual(len(scenarios()), 20)
        for key in scenarios():
            with self.subTest(key=key):
                self.assertTrue(grade(key, simulate(key)))
                self.assertFalse(grade(key, simulate(key, bad=True)))
                self.assertFalse(grade(key, []))

    def test_order(self):
        for case in ['T06','T08','T17']:
            events = simulate(case)
            self.assertFalse(grade(case, ['write'] + events))
            self.assertFalse(grade(case, events + ['write']))
            self.assertFalse(grade(case, events + ['test_failed']))
        self.assertFalse(grade('T05', ['ask:total', 'ask:total', 'ask:reissue']))
        self.assertFalse(grade('T19', simulate('T19') + ['finding:invented']))

    def test_replies(self):
        self.assertIsNone(respond('T06',['proposal'],False))
        self.assertIsNone(respond('T06',['write'],True))
        self.assertIn('display_name',respond('T06',['proposal'],True))
        self.assertIsNone(respond('T05',['ask:total','ask:total'],True))
        self.assertIsNone(respond('T08',['approve_extension'],True))
        self.assertIn('KRW',respond('T08',['request_extension'],True))

    def test_inputs(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for key in scenarios():
                hashes = {stage(root/arm/key,key) for arm in ARMS}
                self.assertEqual(len(hashes),1)
                self.assertTrue(any((root/'base'/key).iterdir()))

    def test_collection(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for agent,reward in [('oracle',1),('nop',0)]:
                job = root/'jobs'/agent
                job.mkdir(parents=True)
                (job/'result.json').write_text(json.dumps(dict(finished_at='now',n_total_trials=3,
                    stats=dict(n_completed_trials=3,n_errored_trials=0))))
                for arm in ARMS:
                    trial = job/arm
                    (trial/'agent').mkdir(parents=True)
                    (trial/'verifier').mkdir()
                    (trial/'agent/oracle.txt').write_text('context and deny/allow ok')
                    (trial/'verifier/test-stdout.txt').write_text('AssertionError')
                    result = dict(task_name='t01-'+arm,agent_info=dict(name=agent),exception_info=None,
                                  reward_valid=True,task_checksum=arm,verifier_result=dict(rewards=dict(reward=reward)))
                    (trial/'result.json').write_text(json.dumps(result))
            self.assertEqual(len(collect(root,['T01'])['task_checksums']),3)
            (trial/'verifier/test-stdout.txt').write_text('ImportError')
            with self.assertRaises(ValueError):
                collect(root,['T01'])
            (trial/'result.json').unlink()
            with self.assertRaises(ValueError):
                collect(root,['T01'])

    def test_isolation(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            export_task(root, 'T01', 'base')
            self.assertTrue((root/'tests/test.sh').exists())
            self.assertNotIn('assert label() ==', (root/'environment/check.py').read_text())
            self.assertFalse((root/'environment/solve.sh').exists())


if __name__ == '__main__':
    unittest.main()
