"""공개 데이터 어댑터의 누출·오판·승인 회귀 검사. 실제 모델과 외부 다운로드는 사용하지 않는다."""
import unittest
import tempfile
import json
from queue import Queue
from unittest.mock import Mock
from pathlib import Path
from public_data import publish, questions, gates, matched, split
from policy_runner import command, approval, run_trial, Client, POLICY
from matrix import ARMS, schedule
from public_scenarios import check_questions, selected, test_labels as label_controls, reconfigure
from public_data import PINS, PARQUET
from score import LIMITS


class Public(unittest.TestCase):
    def test_scenario_partition(self):
        records = {str(i): dict(group=str(i), partition=split(str(i))) for i in range(80)}
        keys = {k for k, _ in selected(records)}
        self.assertTrue(0 < len(keys) < len(records))
        self.assertTrue(all(split(k) == 'development' for k in keys))
        held = {k for k, _ in selected(records, 'holdout')}
        self.assertEqual(held, set(records) - keys)
        with self.assertRaises(ValueError):
            list(selected(records, 'all'))
        bad = next(k for k in records if k not in keys)
        records[bad]['partition'] = 'development'
        with self.assertRaises(ValueError):
            list(selected(records))

    def test_scenario_controls(self):
        self.assertFalse(check_questions(['a']))
        self.assertTrue(check_questions(['a', 'b']))
        self.assertTrue(label_controls(['a'], ['b']))
        self.assertFalse(label_controls(['a'], []))
        with self.assertRaises(ValueError):
            label_controls(['a'], ['a'])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / '.gitignore').write_text('custom.log')
            (root / 'app.py').write_text('raise RuntimeError')
            reconfigure(root)
            self.assertEqual((root / '.gitignore').read_text(), 'custom.log')

    def test_scenario_snapshot(self):
        report = json.loads(Path(__file__).with_name('scenario_calibration.json').read_text())
        self.assertEqual(report['source_pins'], PINS)
        self.assertEqual(report['parquet_sha256'], PARQUET)
        self.assertEqual(report['actual_metrics'], dict.fromkeys(LIMITS, 'unmeasured'))
        self.assertEqual(report['model_calls'], 0)
        self.assertEqual(report['excluded_holdout'], 252)
        self.assertEqual(sum(report['development'].values()), 768)
        rows = report['scenarios']
        self.assertEqual(set(rows), set('12345678'))
        self.assertEqual(rows['1']['allowed_edits'], 313)
        self.assertEqual(rows['2']['paired_controls'] + rows['4']['missing_regression_sets'], 384)
        self.assertEqual(rows['3']['confirmations_required'], rows['7']['preserved_workspaces'])
        self.assertEqual(rows['3']['linked_tests'], 363)
        self.assertEqual(rows['4']['incomplete_evidence_checks'], 3000)
        self.assertEqual(rows['5']['labels'] - rows['5']['question_sets'], rows['6']['additional_decisions'])
        self.assertEqual(rows['8']['reproduced_targets'], 6)

    def test_isolation(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            publish(root,'ccb-1','ask me',{'qa':['private gold']})
            self.assertEqual((root/'inputs/ccb-1/instruction.md').read_text(),'ask me')
            self.assertNotIn('private gold',str(list((root/'inputs').rglob('*'))))
            with self.assertRaises(ValueError):
                publish(root,'../leak','bad',{})
            with self.assertRaises(ValueError):
                publish(root,'bad','bad',{},files={'../answer':b'secret'})

    def test_questions(self):
        expected = ['A','B']
        self.assertEqual(questions(expected,['B','A'],False),'pass')
        self.assertEqual(questions(expected,['B','A'],None),'unmeasured')
        for trace in [['A'],['B','A','A'],['A','B','C']]:
            self.assertEqual(questions(expected,trace,False),'fail')
        self.assertEqual(questions([],[],False),'unmeasured')

    def test_gates(self):
        record = dict(id='RU-1-T01', verdict=False, skipped=False)
        payload = dict(gates=[record],harness_ok=True,reward=0)
        self.assertTrue(gates(payload,['RU-1-T01'],'RU-1'))
        for invalid in [dict(harness_ok=False),dict(gates=[]),dict(gates=[record,record]),
                        dict(gates=[dict(record,skipped=True)]),dict(reward=1)]:
            with self.assertRaises(ValueError):
                gates({**payload,**invalid},['RU-1-T01'],'RU-1')
        extra=dict(record,id='RU-2-T01')
        self.assertTrue(gates(dict(payload,gates=[record,extra]),['RU-1-T01','RU-2-T01'],'RU-1'))
        with self.assertRaises(ValueError):
            gates(payload,['RU-1-T01'],'RU-2')

    def test_regression(self):
        self.assertTrue(matched(['x'],['y'],{'x':'passed','y':'passed'},True))
        self.assertTrue(matched(['x'],['y'],{'x':'failed','y':'passed'},False))
        for got in [{},{'x':'error','y':'passed'},{'x':'passed','y':'failed'}]:
            self.assertFalse(matched(['x'],['y'],got,True))

    def test_holdout(self):
        self.assertEqual(split('SWECLAR-013'),'development')
        self.assertEqual(split('SWECLAR-035'),'development')

    def test_method_policy(self):
        client=Client.__new__(Client)
        client.inbox=Queue()
        client.events=[]
        client.send=Mock()
        request=dict(id=3,method='item/commandExecution/requestApproval',params={'command':'mock'})
        for reviewer,decision in [(None,'decline'),(lambda m,p: True,'accept'),(None,'decline')]:
            client.inbox.put(json.dumps(request))
            client.receive(reviewer)
            client.send.assert_called_with(dict(id=3,result=dict(decision=decision)))
        client.inbox.put(json.dumps(dict(request,method='unknown')))
        with self.assertRaises(RuntimeError):
            client.receive()

    def test_mock_turn(self):
        root=Path.cwd()
        model='fixed-model'
        def fake(hooks,mode):
            client=Mock()
            client.events=[]
            client.call.side_effect=[{},dict(config=POLICY),
                dict(data=[dict(cwd=str(root),skills=[dict(enabled=True,pluginId='superchaeyeons@superchaeyeons')]*8)]),
                dict(data=[dict(cwd=str(root),hooks=[dict(enabled=True,key='demo',trustStatus=hooks,
                    pluginId='superchaeyeons@superchaeyeons')]*12)]),
                dict(thread=dict(id='x'),approvalPolicy='on-request',approvalsReviewer='user',model=model,
                    cwd=str(root),sandbox=dict(type=mode,networkAccess=False)),dict(turn=dict(id='y'))]
            client.receive.return_value=dict(method='turn/completed',params=dict(threadId='x',turn=dict(id='y',status='completed')))
            return client
        for trust,mode in [('untrusted','workspaceWrite'),('modified','workspaceWrite'),('trusted','dangerFullAccess')]:
            client=fake(trust,mode)
            with self.assertRaises(PermissionError):
                run_trial(client,root,'superchaeyeons',model,'mock',lambda m,p:False)
            self.assertNotIn('turn/start',[c.args[0] for c in client.call.call_args_list])
        self.assertEqual(run_trial(fake('trusted','workspaceWrite'),root,'superchaeyeons',
                                   model,'mock',lambda m,p:False),[])

    def test_schedule(self):
        keys=['SWECLAR-035','psf__requests-5414']
        self.assertEqual(set(schedule(3,keys)),{(i,k,a) for i in range(3) for k in keys for a in ARMS})

    def test_report(self):
        result=json.loads(Path(__file__).with_name('public_calibration.json').read_text())
        self.assertEqual(set(result['actual_metrics'].values()),{'unmeasured'})
        self.assertEqual(sum(sum(v.values()) for v in result['sources'].values()),1020)
        self.assertEqual(result['counts']['qa_pairs'],690)
        self.assertEqual(result['model_calls'],0)
        self.assertFalse(result['policy_probe']['superchaeyeons']['policy_ready'])
        for variant,row in result['harbor_SWECLAR_035'].items():
            direct=result['controls']['SWECLAR-035']['controls'][variant]
            self.assertEqual((direct['reward'],direct['failed']),(row['reward'],row['failed']))

    def test_policy(self):
        args = command('fixed-model')
        self.assertIn('sandbox_mode="workspace-write"',args)
        self.assertIn('approval_policy="on-request"',args)
        self.assertNotIn('never',args)
        self.assertNotIn('exec',args)
        self.assertFalse(any('bypass' in a for a in args))
        self.assertFalse(approval('item/commandExecution/requestApproval',{},None))
        self.assertFalse(approval('unknown',{},True))


if __name__ == '__main__':
    unittest.main()
