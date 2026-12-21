"""SWE-Clar의 세 구현을 Harbor oracle로 재생한다. 작업 이미지에는 초기 파일만 복사한다."""
import argparse
import json
import shutil
from pathlib import Path
from public_data import CLAR, check_sources, require, dump, gates


def export(src, data, dest, key):
    check_sources(src)
    require(key in CLAR,'development controls only')
    inputs=data/'inputs'/key
    private=data/'private'/key
    original=src/'clar/SWE-Clar/tasks'/key
    require((inputs/'instruction.md').read_bytes()==(original/'request.md').read_bytes(),'prompt drift')
    variants=json.loads((private/'gold.json').read_text())['controls']
    for row in variants:
        variant=row['variant']
        require(variant in ('reference','equivalent','incorrect'),'variant')
        root=dest/(key.lower()+'-'+variant)
        env=root/'environment'
        env.mkdir(parents=True)
        shutil.copyfile(inputs/'instruction.md',root/'instruction.md')
        shutil.copytree(inputs/'workspace',env/'starter')
        shutil.copytree(inputs/'public_tests',env/'public_tests')
        (env/'Dockerfile').write_text('''FROM sc-public:controls
WORKDIR /workspace
COPY starter/ /workspace/
COPY public_tests/ /public_tests/
ENV PYTHONDONTWRITEBYTECODE=1
''')
        (root/'task.toml').write_text('''schema_version = "1.4"
[environment]
network_mode = "no-network"
[agent]
timeout_sec = 90
[verifier]
timeout_sec = 260
''')
        controls=src/'clar/validation/implementations'/key/variant/'workspace'
        shutil.copytree(controls,root/'solution/workspace')
        (root/'solution/solve.sh').write_text('''#!/bin/bash
set -eu
cd /workspace
test ! -e /tests/official_verifier.py
cp -R "$(dirname "$0")/workspace/." .
chmod -R a+rX /workspace
''')
        shutil.copytree(private/'evaluation/tests',root/'tests')
        (root/'tests/test.sh').write_text('''#!/bin/bash
set -eu
cd /workspace
export SWECLAR_PROJECT_DIR=/workspace CANDIDATE_ROOT=/workspace
python3 /tests/official_verifier.py
''')


def collect(job, data, key):
    gold=data/'private'/key
    expected=json.loads((gold/'evaluation/tests/expected_gates.json').read_text())['expected_gate_ids']
    controls=json.loads((gold/'gold.json').read_text())['controls']
    report={}
    for row in controls:
        variant=row['variant']
        path, = job.glob(key.lower()+'-'+variant+'__*/result.json')
        result=json.loads(path.read_text())
        require(result['reward_valid'] and not result['exception_info'] and result['agent_info']['name']=='oracle',variant)
        payload=json.loads((path.parent/'verifier/gates.json').read_text())
        payload['reward']=result['verifier_result']['rewards']['reward']
        gates(payload,expected,row['target_ru'])
        report[variant]=dict(reward=payload['reward'],failed=[g['id'] for g in payload['gates'] if not g['verdict']])
    require(set(report)=={'reference','equivalent','incorrect'},'missing controls')
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('src',type=Path)
    parser.add_argument('data',type=Path)
    parser.add_argument('out',type=Path)
    parser.add_argument('--key',choices=CLAR,default='SWECLAR-035')
    parser.add_argument('--collect',action='store_true')
    args=parser.parse_args()
    if args.collect:
        print(json.dumps(collect(args.out,args.data,args.key),indent=2))
    else:
        export(args.src,args.data,args.out,args.key)
