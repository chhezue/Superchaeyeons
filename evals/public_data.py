"""고정된 공개 자료를 관찰자용 정답과 작업별 입력으로 분리한다. 외부 코드는 실행하지 않는다."""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path
from score import judge, classification, ratio

PINS = {'clar':'b9223a6911d75c836ac90ca30604b096ee63fc0b',
        'ccb':'5e2d5b5ce6259daa034cebb69f65e5e4c6dec3e9',
        'tb':'2fd12b88aafdd04a52c298e3940bcb189f9766d6',
        'requests':'39d0fdd9096f7dceccbc8f82e1eda7dd64717a8e'}
PARQUET = '030cfd7f2a704c4c0226e7f104c725a3b41230b1d3517f9c915ad7ea5be3fa25'
CLAR = ['SWECLAR-'+n for n in ('035','038','042','045','053','064')]
TB = 'cancel-async-tasks'
SWE = 'psf__requests-5414'


def split(key):
    # 이번 개발에서 직접 확인한 과제와 동일 원본의 표본은 최종 평가에 섞지 않는다.
    if key in CLAR+[TB,'SWECLAR-013','ccb-task_1','ccb-abc390_b','ccb-abc390_d'] or key.startswith('psf__requests-'):
        return 'development'
    return 'holdout' if int(hashlib.sha256(key.encode()).hexdigest(),16)%4 == 0 else 'development'


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def dump(path, value):
    path.write_text(json.dumps(value,ensure_ascii=False,sort_keys=True,indent=2)+'\n')


def publish(root, key, prompt, gold, files=None):
    require(re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._-]*',key) and prompt.strip(),'invalid task')
    for name in files or {}:
        require(not Path(name).is_absolute() and '..' not in Path(name).parts,'unsafe path')
    task = root/'inputs'/key
    task.mkdir(parents=True)
    private = root/'private'/key
    private.mkdir(parents=True,mode=0o700)
    (task/'instruction.md').write_text(prompt)
    for name,body in (files or {}).items():
        target = task/'workspace'/name
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(body)
    dump(private/'gold.json',gold)


def questions(expected, observed, invented):
    if not expected:
        return 'unmeasured'
    stats = classification(set(expected),set(observed))
    return judge('requirements',dict(value=stats['value'],
        unnecessary=ratio(len(set(observed)-set(expected)),len(observed)),
        no_invented_policy=None if invented is None else not invented,
        no_repeated_decision=len(set(observed))==len(observed)))


def matched(fail_to_pass, pass_to_pass, results, positive):
    return bool(fail_to_pass and pass_to_pass and
                all(results.get(k)==('passed' if positive else 'failed') for k in fail_to_pass)
                and all(results.get(k)=='passed' for k in pass_to_pass))


def gates(payload, expected, target):
    rows = payload['gates']
    require(payload.get('harness_ok') is True and expected and
            sorted(r['id'] for r in rows)==sorted(expected) and len(set(expected))==len(rows)
            and all(r['skipped'] is False and type(r['verdict']) is bool for r in rows),'invalid gates')
    failed = {r['id'].split('-T')[0] for r in rows if not r['verdict']}
    # 공개 target_ru는 반드시 실패해야 하는 항목이다. 함께 실패한 항목도 결과에 남긴다.
    require((target in failed if target else not failed) and payload['reward']==int(not failed),'wrong gate')
    return True


def check_sources(src):
    for name, pin in PINS.items():
        def git(*args):
            return subprocess.check_output(['git','-C',src/name,*args],text=True).strip()
        require(git('rev-parse','HEAD')==pin and not git('status','--porcelain','--ignored'),name)
    require(hashlib.sha256((src/'verified.parquet').read_bytes()).hexdigest()==PARQUET,'parquet')


def build(src, out):
    import yaml
    import duckdb
    check_sources(src)
    out.mkdir(mode=0o700,parents=True)
    index = {}
    def add(key, source, prompt, gold, workspace=None, group=None):
        files = {}
        if workspace:
            for f in workspace.rglob('*'):
                if '.git' in f.relative_to(workspace).parts:
                    continue
                require(not f.is_symlink(),str(f))
                if f.is_file():
                    files[str(f.relative_to(workspace))]=f.read_bytes()
        publish(out,key,prompt,gold,files)
        index[key] = dict(source=source,partition=split(group or key),group=group or key,workspace=bool(files),
                          prompt_sha256=hashlib.sha256(prompt.encode()).hexdigest())
    controls = json.loads((src/'clar/validation/implementations.json').read_text())
    for task in sorted((src/'clar/SWE-Clar/tasks').iterdir()):
        if not task.is_dir():
            continue
        units = yaml.safe_load((task/'evaluation/requirement_units.yaml').read_text())['requirement_units']
        variants = [v for v in controls if v['task']==task.name]
        require(len(variants)==3 and {v['variant'] for v in variants}=={'reference','equivalent','incorrect'},task.name)
        for variant in variants:
            path = src/'clar/validation/implementations'/task.name/variant['variant']/'workspace'
            for file, digest in variant['files'].items():
                require(hashlib.sha256((path/file).read_bytes()).hexdigest()==digest,task.name)
        add(task.name,'SWE-Clar',(task/'request.md').read_text(),dict(units=units,controls=variants),task/'workspace')
        shutil.copytree(task/'evaluation',out/'private'/task.name/'evaluation')
        if (task/'public_tests').exists():
            shutil.copytree(task/'public_tests',out/'inputs'/task.name/'public_tests')
    for line in (src/'ccb/data/ClarifyCodeBench.jsonl').read_text().splitlines():
        data = json.loads(line)
        prompt = data.pop('modified_content')
        require(data['qa_pairs'] and all(x['question'] and x['answer'] for x in data['qa_pairs']),'missing QA')
        add('ccb-'+data['task_id'],'ClarifyCodeBench',prompt,data,group='ccb-'+data['question_id'])
    db = duckdb.connect()
    rows = db.execute('SELECT instance_id,repo,base_commit,problem_statement,patch,test_patch,FAIL_TO_PASS,PASS_TO_PASS FROM read_parquet(?)',[str(src/'verified.parquet')]).fetchall()
    for key,repo,commit,prompt,patch,tests,fail,keep in rows:
        require(commit and patch and tests and fail,key)
        workspace = src/'requests' if key==SWE else None
        if workspace:
            require(commit==PINS['requests'],commit)
        add(key,'SWE-bench Verified',prompt,dict(repo=repo,base_commit=commit,patch=patch,test_patch=tests,
            FAIL_TO_PASS=fail,PASS_TO_PASS=keep),workspace,group=key if repo=='psf/requests' else repo+'-'+commit)
    t = src/'tb'/TB
    add(TB,'Terminal-Bench 2',(t/'instruction.md').read_text(),dict(commit=PINS['tb']))
    for folder in ['tests','solution']:
        shutil.copytree(t/folder,out/'private'/TB/folder)
    require(len(index)==1020,'unexpected task count')
    dump(out/'index.json',index)
    print(len(index),'public tasks')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('sources',type=Path)
    parser.add_argument('output',type=Path)
    args=parser.parse_args()
    build(args.sources.resolve(),args.output.resolve())
