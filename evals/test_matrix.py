"""외부 설치나 모델 없이 비교기의 판정 오류를 검출한다."""
import unittest
import json
from collect import collect
from matrix import schedule, scenarios, grade, simulate, export_task, respond, stage, ARMS
from pathlib import Path
import tempfile


class Delegation(unittest.TestCase):
    def test_order_and_inputs(self):
        from delegation import trials, CASES
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rows = list(trials(root, 3))
            self.assertEqual(len(rows), 54)
            for key in CASES:
                group = [r for r in rows if r['case'] == key]
                self.assertEqual(len({r['input'] for r in group}), 1)
                self.assertEqual({r['arm'] for r in group[::3]}, {'current', 'B', 'C'})
                for start in range(0, 9, 3):
                    self.assertEqual({r['arm'] for r in group[start:start+3]}, {'current', 'B', 'C'})
                for r in group:
                    self.assertTrue((root/r['work']).is_dir())
                    self.assertNotIn('rubric', r)
            with self.assertRaises(FileExistsError):
                list(trials(root, 1))

    def test_parallel_and_review(self):
        from delegation import evidence
        workers = [('a', 0, 3), ('b', 2, 5)]
        review = ('r', 6, 7)
        self.assertEqual(evidence('C', 'T19', workers, 6, review, 8), [])
        self.assertEqual(evidence('B', 'T19', [], 6, review, 8), [])
        self.assertTrue(evidence('C', 'T19', workers, 6, review, 6.5))
        self.assertTrue(evidence('C', 'T19', workers, 6, (' a ',6,7), 8))
        self.assertTrue(evidence('C', 'T19', [('a',0,3), (' a ',1,4)], 6, review, 8))
        for arm, tasks, merged, check in [
            ('C', [], 6, review), ('C', [('a',0,2), ('b',2,4)], 6, review),
            ('C', [('a',0,3), ('a',1,5)], 6, review), ('C', workers, 4, review),
            ('C', workers, 6, ('a',6,8)), ('C', workers, 6, ('main',6,8)),
            ('C', workers, 6, ('r',5,9)), ('C', workers, 6, None),
            ('B', [], 6, None), ('B', workers, 6, review),
        ]:
            with self.subTest(arm=arm, tasks=tasks, check=check):
                self.assertTrue(evidence(arm, 'T19', tasks, merged, check, 10))
        self.assertTrue(evidence('C', 'T01', workers, 6, review, 8))
        self.assertEqual(evidence('C', 'T01', [], 6, None, 8), [])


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
