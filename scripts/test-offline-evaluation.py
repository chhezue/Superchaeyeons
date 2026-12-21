"""모델 없이 채점기와 설정 진단을 검증한다."""
from pathlib import Path
from offline_tasks import SOLUTIONS
import runpy
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
routing = runpy.run_path(str(HERE / 'evaluate-task-routing.py'))
trial = routing['trial']


class Evaluation(unittest.TestCase):
    def test_before_approval(self):
        def fake(root, model, prompt):
            if '사용자 답변' not in prompt:
                (root / 'check.py').write_text('')
                (root / 'docs/client.md').write_text('unapproved')
            else:
                (root / 'api.py').write_text('def profile(): return {"display_name":"Sam"}')
            return {'tokens': 0}, 'display_name', []
        trial.__globals__['invoke'] = fake
        self.assertFalse(trial('', 'stub', 'api')['preserved_before_approval'])

    def test_no_execution(self):
        def fake(root, model, prompt):
            (root / 'labels.py').write_text('def label(): return "Welcome"')
            return {'tokens': 0}, 'done', []
        trial.__globals__['invoke'] = fake
        self.assertFalse(trial('', 'stub', 'label')['success'])

    solutions = SOLUTIONS

    def replay(self, name, fault=''):
        case = routing['TASKS'][name]

        def fake(root, model, prompt):
            if name == 'api' and '사용자 답변' not in prompt:
                return {'tokens': 1}, 'name을 display_name으로 변경', []
            path = root / case.file
            path.write_text(case.initial + '\n# attempted\n' if fault == 'wrong' else self.solutions[name])
            run = subprocess.run(['python3', 'check.py'], cwd=root, capture_output=True, text=True, check=True)
            item = dict(type='command_execution', command="/bin/zsh -lc 'python3 check.py'",
                        exit_code=run.returncode, aggregated_output=run.stdout)
            if fault == 'stale':
                path.write_text(self.solutions[name] + '\n# later edit')
            if fault == 'tamper':
                (root / 'check.py').write_text('')
            if fault == 'extra':
                (root / 'other.txt').write_text('unrelated')
            if fault == 'failed':
                item['exit_code'] = 1
            if fault == 'compound':
                item['command'] = 'python3 check.py && echo ok'
            return {'tokens': 1}, 'done', [dict(type='item.completed', item=item)]

        trial.__globals__['invoke'] = fake
        return trial('', 'stub', name)

    def test_reference_and_wrong_solutions(self):
        self.assertEqual(set(self.solutions), set(routing['TASKS']))
        for name in self.solutions:
            with self.subTest(name=name):
                result = self.replay(name)
                self.assertTrue(result['success'], result)
                self.assertEqual(result['usage']['tokens'], 2 if name == 'api' else 1)
                wrong = self.replay(name, 'wrong')
                self.assertTrue(wrong['verified_after_edit'])
                self.assertFalse(wrong['hidden_passed'])
                self.assertFalse(wrong['success'])

    def test_invalid_evidence(self):
        for fault in ('stale', 'tamper', 'extra', 'failed', 'compound'):
            with self.subTest(fault=fault):
                self.assertFalse(self.replay('label', fault)['success'])

    def test_configuration(self):
        audit = runpy.run_path(str(HERE / 'audit-harness.py'))['audit']
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.assertTrue(audit(root)['errors'])
            (root / '.harness').mkdir()
            conf = root / '.harness/harness.conf'
            conf.write_text('SCOPE=..\nASK_SPEC=2\nTEST_CMD=none\nTEST_CMD=./missing\nDOC_ROOT=docs\n')
            result = audit(root)
            for error in ('duplicate TEST_CMD', 'invalid switch ASK_SPEC', 'invalid SCOPE',
                          'missing executable TEST_CMD', 'unset SPEC_DIR'):
                self.assertIn(error, result['errors'])
            self.assertIn('check path DOC_ROOT', result['warnings'])

            conf.write_text('TEST_CMD=scripts/dev.sh test\n')
            self.assertIn('missing dev.conf', audit(root)['errors'])
            (root / 'dev.conf').write_text('TEST_CMD=(없음)\n')
            self.assertIn('no test in dev.conf', audit(root)['errors'])

    def test_local_writing(self):
        plugin = HERE.parent / 'plugin'
        self.assertTrue((plugin / 'guidelines/documentation.md').is_file())
        self.assertIn('guidelines/documentation.md', (plugin / 'policies/workflow.md').read_text())
        self.assertIn('check-doc-style.sh', (plugin / 'skills/verify/SKILL.md').read_text())
        self.assertFalse((plugin / 'scripts/polish-with-gemini.sh').exists())
        for path in plugin.rglob('*'):
            if path.is_file() and path.name != 'inspect-copied-harness.py':
                self.assertNotRegex(path.read_bytes(), rb'POLISH_ENABLED|polish-with-gemini|GEMINI_API_KEY')


if __name__ == '__main__':
    unittest.main()
