"""개발용 공개 과제의 공식 검사 코드를 네트워크가 없는 일회용 컨테이너에서 실행한다."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from public_data import CLAR, TB, SWE, check_sources, gates, matched, require, dump


def run(mounts, script, cwd='/workspace'):
    cmd = ['docker','run','--rm','--network=none','--memory=1g','--cpus=2','--pids-limit=128',
           '-e','PYTHONDONTWRITEBYTECODE=1','-w',cwd]
    for src,dst in mounts:
        cmd += ['-v',f'{src}:{dst}:ro']
    proc = subprocess.run(cmd+['sc-public:controls','bash','-ec',script],
                          text=True,capture_output=True,timeout=260)
    if proc.returncode:
        raise ValueError((proc.stdout+proc.stderr)[-700:])
    return proc.stdout


def clarify(src, key):
    task = src/'clar/SWE-Clar/tasks'/key
    tests = task/'evaluation/tests'
    expected = json.loads((tests/'expected_gates.json').read_text())['expected_gate_ids']
    controls = json.loads((src/'clar/validation/implementations.json').read_text())
    results = {}
    for control in controls:
        if control['task'] != key:
            continue
        variant = control['variant']
        workspace = src/'clar/validation/implementations'/key/variant/'workspace'
        result = run([(workspace,'/input'),(task/'public_tests','/public_tests'),(tests,'/tests')],
                     'cp -R /input/. /workspace/; chmod -R a+rX /workspace; export SWECLAR_PROJECT_DIR=/workspace CANDIDATE_ROOT=/workspace; bash /tests/test.sh')
        payload = json.loads(result.strip().splitlines()[-1])
        try:
            gates(payload,expected,control["target_ru"])
        except ValueError as error:
            raise ValueError((variant, str(error), [r for r in payload["gates"] if not r["verdict"]])) from error
        results[variant] = dict(reward=payload['reward'],target=control['target_ru'],failed=[g['id'] for g in payload['gates'] if not g['verdict']])
    require(len(results)==3 and results['incorrect']['reward']==0,key)
    return dict(gate_count=len(expected),controls=results)


def terminal(src):
    task = src/'tb'/TB
    results = {}
    for variant in ['reference','incorrect']:
        action = 'bash /solution/solve.sh' if variant=='reference' else 'echo "async def run_tasks(*args, **kwargs): pass" > run.py'
        result = run([(task/'tests','/tests'),(task/'solution','/solution')],action+'''
cp /tests/test.py /app/test.py
rc=0
python -m pytest -q /tests/test_outputs.py --junitxml=/tmp/results.xml >/tmp/report || rc=$?
if [ "$rc" -gt 1 ]; then tail -12 /tmp/report; exit 2; fi
python -c 'import xml.etree.ElementTree as E,json; print(json.dumps(E.parse("/tmp/results.xml").find(".//testsuite").attrib))'
''','/app')
        data=json.loads(result.strip().splitlines()[-1])
        require(int(data['tests'])>0 and data['errors']==data['skipped']=='0'
                and (data['failures']=='0')==(variant=='reference'),data)
        results[variant]={k:int(data[k]) for k in ['tests','failures']}
    return results


def verified(src):
    import duckdb
    commit,patch,tests,fail,keep = duckdb.connect().execute(
        'select base_commit,patch,test_patch,FAIL_TO_PASS,PASS_TO_PASS from read_parquet(?) where instance_id=?',
        [str(src/'verified.parquet'),SWE]).fetchone()
    keep = [k for k in keep if '::test_invalid_url[' in k]
    results = {}
    for positive in [False,True]:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()/'repo'
            shutil.copytree(src/'requests',root,ignore=shutil.ignore_patterns('.git'))
            for diff in [tests]+([patch] if positive else []):
                subprocess.run(['git','apply','--whitespace=nowarn','-'],cwd=root,input=diff,text=True,check=True)
            dump(root/'nodes.json',fail+keep)
            output=run([(root,'/repo')],"""cp -R /repo/. .
python - <<'CHECK'
import json,pytest
class Report:
    def __init__(self):
        self.results={}
    def pytest_runtest_logreport(self,report):
        if report.when=='call':
            self.results[report.nodeid]=report.outcome
        elif report.failed:
            self.results[report.nodeid]='error'
r=Report()
status=pytest.main(['-q','--tb=short']+json.load(open('nodes.json')),plugins=[r])
if status not in (0,1): raise SystemExit(2)
print(json.dumps(r.results))
CHECK""")
            observed=json.loads(output.strip().splitlines()[-1])
            require(matched(fail,keep,observed,positive),str(observed)[:450])
            results['patched' if positive else 'base'] = dict(fixed=positive,regression_pass=len(keep))
    return results


def ccb(src):
    result=run([(src/'ccb','/bench')], 'PYTHONPATH=/bench python /bench/scripts/compute_metrics.py /bench/examples/sample_results.jsonl --json')
    metrics=json.loads(result)
    require(metrics['num_tasks']==5 and 0 <= metrics['TKQR'] <= 1 and 0 <= metrics['ORA'] <= 1,'question sample')
    return dict(kind='upstream_sample',metrics=metrics)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path)
    parser.add_argument('destination',type=Path)
    parser.add_argument('--only',choices=CLAR+[SWE,TB,"ccb"],nargs='+',default=CLAR+[SWE,TB,"ccb"])
    args=parser.parse_args()
    src=args.source.resolve()
    check_sources(src)
    args.destination.mkdir(exist_ok=False,parents=True)
    def calibrate(key):
        try:
            row = ccb(src) if key=="ccb" else terminal(src) if key==TB else verified(src) if key==SWE else clarify(src,key)
            dump(args.destination/(key+'.json'),row)
            print(key,'ok',flush=True)
            return True
        except Exception as err:
            print(key,'failed',str(err)[:750],flush=True)
            return False
    with ThreadPoolExecutor(max_workers=3) as pool:
        ok=list(pool.map(calibrate,args.only))
    require(all(ok),'invalid public controls')


if __name__=='__main__':
    main()
